import asyncio
import random
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.config import DEFAULT_TARIFF_PER_KWH, SIMULATION_INTERVAL_SECONDS
from app.database import Base, SessionLocal, engine, get_db
from app.models import (
    AppSetting,
    Feeder,
    MeterContact,
    MeterNode,
    MeterThreat,
    Pole,
    Reading,
    TheftEvent,
    Zone,
)
from app.schemas import (
    FeederOut,
    MeterCostOut,
    MeterCostsOut,
    MeterContactOut,
    MeterContactUpdate,
    MeterNodeCreate,
    MeterNodeOut,
    MeterThreatOut,
    ReadingOut,
    SettingsOut,
    SettingsUpdate,
    TheftEventOut,
    ZoneOut,
)
from app.notifications import send_threat_notification
from app.simulator import run_simulator


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.connections:
            self.connections.remove(websocket)

    async def broadcast(self, message: dict[str, object]) -> None:
        disconnected: list[WebSocket] = []
        for websocket in self.connections:
            try:
                await websocket.send_json(message)
            except WebSocketDisconnect:
                disconnected.append(websocket)
        for websocket in disconnected:
            self.disconnect(websocket)


manager = ConnectionManager()
INDIA_TIMEZONE = timezone(timedelta(hours=5, minutes=30), "IST")
WATT_SECONDS_PER_KWH = 3_600_000

DEMO_THREAT_SCENARIOS = (
    {
        "title": "Sustained 2A Current Draw",
        "description": "Sustained 2A abnormal current draw detected over repeated samples. This is not an instant threat and is reported only after continued draw.",
        "severity": "medium",
    },
    {
        "title": "Sustained 4A Current Draw",
        "description": "Sustained 4A abnormal current draw detected over repeated samples. This is not an instant threat and is reported only after continued draw.",
        "severity": "high",
    },
    {
        "title": "Sustained 6A Current Draw",
        "description": "Sustained 6A abnormal current draw detected over repeated samples. This is not an instant threat and is reported only after continued draw.",
        "severity": "critical",
    },
    {
        "title": "Tree or Branch Fall",
        "description": "A tree or large branch has fallen onto the overhead power line. Power supply interruption, conductor damage, and arcing are possible.",
        "severity": "critical",
    },
    {
        "title": "Bird on Power Line",
        "description": "A bird is sitting on the line or neutral conductor. Local current and power supply may drop because of conductor disturbance or a temporary fault.",
        "severity": "medium",
    },
    {
        "title": "Voltage Fluctuation",
        "description": "Abnormal voltage fluctuation detected. Investigate possible meter tampering or an unstable upstream supply.",
        "severity": "high",
    },
    {
        "title": "Natural Disaster",
        "description": "A hurricane, tornado, or other natural disaster may be damaging overhead distribution infrastructure. De-energize affected sections when unsafe.",
        "severity": "critical",
    },
    {
        "title": "Direct Hooking",
        "description": "Possible direct hooking detected: a metal hook or wire may be attached to bare LT lines, bypassing the meter and interrupting normal power supply.",
        "severity": "critical",
    },
    {
        "title": "Meter Tampering",
        "description": "Possible meter tampering detected: phase and neutral may be reversed or bypassed using a local earth rod, causing minimal or zero registered current.",
        "severity": "critical",
    },
    {
        "title": "Agricultural Load Abuse",
        "description": "An irrigation pump or submersible motor may exceed the sanctioned agricultural load capacity. Sustained overload is affecting the feeder.",
        "severity": "high",
    },
    {
        "title": "Distribution Transformer Tapping",
        "description": "Possible unauthorized tapping from LT transformer bushings or distribution boxes. The connection may bypass billing and disrupt supply.",
        "severity": "critical",
    },
)


def random_demo_meter(session: Session) -> MeterNode | None:
    meters = list(session.scalars(
        select(MeterNode).where(MeterNode.node_type == "consumer")
    ).all())
    active_meter_ids = set(session.scalars(
        select(MeterThreat.meter_id).where(MeterThreat.status == "active")
    ).all())
    available = [meter for meter in meters if meter.id not in active_meter_ids]
    return random.choice(available) if available else None


def seed_demo_data() -> None:
    with SessionLocal() as session:
        if session.scalar(select(Feeder.id).limit(1)) is not None:
            zones = list(session.scalars(select(Zone).order_by(Zone.id)).all())
            consumer_counts = (3, 2, 3, 2)
            consumer_index = 0
            for zone, consumer_count in zip(zones, consumer_counts):
                phases = ("A", "B", "C") if consumer_count == 3 else ("A", "B")
                target_pole = session.get(Pole, zone.to_pole_id)
                if target_pole is None:
                    continue
                for local_index in range(consumer_count):
                    consumer_index += 1
                    meter_id = f"C-{consumer_index:02d}"
                    if session.get(MeterNode, meter_id) is not None:
                        continue
                    session.add(MeterNode(
                        id=meter_id,
                        feeder_id=zone.feeder_id,
                        zone_id=zone.id,
                        pole_id=target_pole.id,
                        name=f"Consumer {consumer_index:02d}",
                        node_type="consumer",
                        voltage_level="230V",
                        phase=phases[local_index % len(phases)],
                        latitude=target_pole.latitude + (local_index + 1) * 0.00015,
                        longitude=target_pole.longitude + (local_index + 1) * 0.00015,
                    ))
            session.commit()
            return

        feeder_definitions = [
            ("F-01", "North Ridge Feeder"),
            ("F-02", "River Bend Feeder"),
        ]
        pole_definitions = [
            ("P-01", "F-01", "North Gate", 23.1537009, 77.1498159),
            ("P-02", "F-01", "Old Banyan", 23.1547009, 77.1518159),
            ("P-03", "F-01", "Canal Road", 23.1557009, 77.1538159),
            ("P-04", "F-02", "River Crossing", 23.1507009, 77.1468159),
            ("P-05", "F-02", "School Junction", 23.1517009, 77.1488159),
            ("P-06", "F-02", "East Hamlet", 23.1527009, 77.1508159),
        ]
        pole_by_id: dict[str, Pole] = {}
        poles_by_feeder: dict[str, list[Pole]] = {"F-01": [], "F-02": []}
        session.add_all(
            [Feeder(id=feeder_id, name=name, voltage_level="11kV") for feeder_id, name in feeder_definitions]
        )
        for pole_id, feeder_id, name, latitude, longitude in pole_definitions:
            pole = Pole(
                id=pole_id,
                feeder_id=feeder_id,
                name=name,
                latitude=latitude,
                longitude=longitude,
            )
            pole_by_id[pole_id] = pole
            poles_by_feeder[feeder_id].append(pole)
            session.add(pole)
        session.flush()

        zones: list[Zone] = []
        for feeder_id, _ in feeder_definitions:
            poles = poles_by_feeder[feeder_id]
            for segment_index, voltage_level in enumerate(("415V", "230V")):
                zone = Zone(
                    id=f"Z-{feeder_id}-{segment_index + 1:02d}",
                    feeder_id=feeder_id,
                    name=f"{feeder_id} Segment {segment_index + 1}",
                    from_pole_id=poles[segment_index].id,
                    to_pole_id=poles[segment_index + 1].id,
                    voltage_level=voltage_level,
                    expected_line_loss_pct=0.04,
                )
                zones.append(zone)
                session.add(zone)
        session.flush()

        consumers_per_zone = (3, 2, 3, 2)
        consumer_index = 0
        for zone, consumer_count in zip(zones, consumers_per_zone):
            feeder_poles = poles_by_feeder[zone.feeder_id]
            source_pole = pole_by_id[zone.from_pole_id]
            phases = ("A", "B", "C") if consumer_count == 3 else ("A", "B")
            for phase in phases:
                session.add(
                    MeterNode(
                        id=f"U-{zone.id}-{phase}",
                        feeder_id=zone.feeder_id,
                        zone_id=zone.id,
                        pole_id=source_pole.id,
                        name=f"{zone.name} upstream {phase}",
                        node_type="upstream",
                        voltage_level=zone.voltage_level,
                        phase=phase,
                        latitude=source_pole.latitude,
                        longitude=source_pole.longitude,
                    )
                )
            for local_index in range(consumer_count):
                consumer_index += 1
                phase = phases[local_index % len(phases)]
                target_pole = feeder_poles[min(local_index + 1, len(feeder_poles) - 1)]
                session.add(
                    MeterNode(
                        id=f"C-{consumer_index:02d}",
                        feeder_id=zone.feeder_id,
                        zone_id=zone.id,
                        pole_id=target_pole.id,
                        name=f"Consumer {consumer_index:02d}",
                        node_type="consumer",
                        voltage_level="230V",
                        phase=phase,
                        latitude=target_pole.latitude + (local_index + 1) * 0.00015,
                        longitude=target_pole.longitude + (local_index + 1) * 0.00015,
                    )
                )

        session.add(AppSetting(key="tariff_per_kwh", value=str(DEFAULT_TARIFF_PER_KWH)))
        session.commit()


def seed_demo_threat() -> None:
    with SessionLocal() as session:
        existing_demo_threat = session.scalar(
            select(MeterThreat.id).where(MeterThreat.is_demo.is_(True)).limit(1)
        )
        if existing_demo_threat is not None:
            return
        meter = random_demo_meter(session)
        if meter is None:
            return
        scenario = random.choice(DEMO_THREAT_SCENARIOS)
        session.add(
            MeterThreat(
                meter_id=meter.id,
                description=f"{scenario['title']}: {scenario['description']}",
                severity=scenario["severity"],
                status="active",
                is_demo=True,
                email_status="not_sent",
            )
        )
        session.commit()


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    seed_demo_data()
    seed_demo_threat()
    simulator_task = asyncio.create_task(run_simulator(SessionLocal, manager))
    try:
        yield
    finally:
        simulator_task.cancel()
        try:
            await simulator_task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="GridGuard API", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DatabaseSession = Annotated[Session, Depends(get_db)]


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/feeders", response_model=list[FeederOut])
def list_feeders(session: DatabaseSession) -> list[Feeder]:
    return list(
        session.scalars(
            select(Feeder).options(selectinload(Feeder.poles), selectinload(Feeder.zones)).order_by(Feeder.id)
        ).all()
    )


@app.get("/api/zones", response_model=list[ZoneOut])
def list_zones(session: DatabaseSession) -> list[Zone]:
    return list(session.scalars(select(Zone).order_by(Zone.id)).all())


@app.get("/api/nodes", response_model=list[MeterNodeOut])
def list_nodes(session: DatabaseSession) -> list[MeterNode]:
    return list(session.scalars(select(MeterNode).order_by(MeterNode.id)).all())


@app.post("/api/nodes", response_model=MeterNodeOut, status_code=201)
def create_meter(payload: MeterNodeCreate, session: DatabaseSession) -> MeterNode:
    zone = session.get(Zone, payload.zone_id)
    if zone is None:
        raise HTTPException(status_code=404, detail="Zone not found")

    upstream_exists = session.scalar(
        select(MeterNode.id).where(
            MeterNode.zone_id == zone.id,
            MeterNode.node_type == "upstream",
            MeterNode.phase == payload.phase,
        )
    )
    if upstream_exists is None:
        raise HTTPException(
            status_code=422,
            detail=f"Phase {payload.phase} is not available in zone {zone.id}",
        )

    pole = session.get(Pole, zone.to_pole_id)
    if pole is None:
        raise HTTPException(status_code=500, detail="Zone endpoint pole is missing")

    meter = MeterNode(
        id=f"C-{uuid4().hex[:8].upper()}",
        feeder_id=zone.feeder_id,
        zone_id=zone.id,
        pole_id=pole.id,
        name=payload.name,
        node_type="consumer",
        voltage_level="230V",
        phase=payload.phase,
        latitude=pole.latitude,
        longitude=pole.longitude,
    )
    session.add(meter)
    session.flush()
    session.add(MeterContact(meter_id=meter.id, email=payload.email))
    session.commit()
    session.refresh(meter)
    return meter


@app.delete("/api/meters/{meter_id}", status_code=204)
def delete_meter(meter_id: str, session: DatabaseSession) -> None:
    meter = session.get(MeterNode, meter_id)
    if meter is None:
        raise HTTPException(status_code=404, detail="Meter not found")
    if meter.node_type != "consumer":
        raise HTTPException(status_code=400, detail="Only consumer meters can be deleted")

    threats = session.scalars(select(MeterThreat).where(MeterThreat.meter_id == meter_id)).all()
    for threat in threats:
        session.delete(threat)
    contact = session.get(MeterContact, meter.id)
    if contact is not None:
        session.delete(contact)
    readings = session.scalars(select(Reading).where(Reading.node_id == meter_id)).all()
    for reading in readings:
        session.delete(reading)
    session.delete(meter)
    session.commit()


@app.get("/api/meters/contacts", response_model=list[MeterContactOut])
def list_meter_contacts(session: DatabaseSession) -> list[MeterContact]:
    return list(session.scalars(select(MeterContact).order_by(MeterContact.meter_id)).all())


@app.put("/api/meters/{meter_id}/contact", response_model=MeterContactOut)
def update_meter_contact(
    meter_id: str,
    payload: MeterContactUpdate,
    session: DatabaseSession,
) -> MeterContact:
    meter = session.get(MeterNode, meter_id)
    if meter is None or meter.node_type != "consumer":
        raise HTTPException(status_code=404, detail="Consumer meter not found")

    contact = session.get(MeterContact, meter_id)
    if contact is None:
        contact = MeterContact(meter_id=meter_id, email=payload.email)
        session.add(contact)
    else:
        contact.email = payload.email
        contact.updated_at = datetime.now(timezone.utc)
    session.commit()
    session.refresh(contact)
    return contact


@app.get("/api/threats", response_model=list[MeterThreatOut])
def list_meter_threats(
    session: DatabaseSession,
    status: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[MeterThreat]:
    statement = select(MeterThreat)
    if status is not None:
        statement = statement.where(MeterThreat.status == status)
    statement = statement.order_by(MeterThreat.created_at.desc(), MeterThreat.id.desc()).limit(limit)
    return list(session.scalars(statement).all())


async def create_random_demo_threat(session: Session) -> MeterThreat:
    meter = random_demo_meter(session)
    if meter is None:
        raise HTTPException(status_code=409, detail="No consumer meter is available for a demo threat")
    scenario = random.choice(DEMO_THREAT_SCENARIOS)
    threat = MeterThreat(
        meter_id=meter.id,
        description=f"{scenario['title']}: {scenario['description']}",
        severity=scenario["severity"],
        status="active",
        is_demo=True,
        email_status="no_recipient",
    )
    session.add(threat)
    session.commit()
    session.refresh(threat)

    contact = session.get(MeterContact, meter.id)
    if contact is not None:
        threat.email_status, threat.email_error = send_threat_notification(
            recipient=contact.email,
            meter_id=meter.id,
            meter_name=meter.name,
            description=threat.description,
            severity=threat.severity,
            is_demo=threat.is_demo,
        )
        session.commit()
        session.refresh(threat)
    await manager.broadcast({
        "type": "threat_created",
        "data": {
            "id": threat.id,
            "meter_id": threat.meter_id,
            "description": threat.description,
            "severity": threat.severity,
            "status": threat.status,
            "is_demo": threat.is_demo,
            "created_at": threat.created_at.isoformat(),
            "email_status": threat.email_status,
            "email_error": threat.email_error,
        },
    })
    return threat


@app.post("/api/threats/demo/random", response_model=MeterThreatOut, status_code=201)
async def create_random_demo_threat_endpoint(session: DatabaseSession) -> MeterThreat:
    return await create_random_demo_threat(session)


@app.post(
    "/api/meters/{meter_id}/threats/demo",
    response_model=MeterThreatOut,
    status_code=201,
)
async def create_demo_threat(meter_id: str, session: DatabaseSession) -> MeterThreat:
    del meter_id
    return await create_random_demo_threat(session)


@app.post("/api/threats/{threat_id}/resolve", response_model=MeterThreatOut)
async def resolve_demo_threat(threat_id: int, session: DatabaseSession) -> MeterThreat:
    threat = session.get(MeterThreat, threat_id)
    if threat is None:
        raise HTTPException(status_code=404, detail="Threat not found")
    if not threat.is_demo:
        raise HTTPException(status_code=409, detail="Only demo threats can be resolved from this dashboard")
    if threat.status != "active":
        raise HTTPException(status_code=409, detail="Threat is already resolved")
    threat.status = "resolved"
    session.commit()
    session.refresh(threat)
    await manager.broadcast({
        "type": "threat_resolved",
        "data": {
            "id": threat.id,
            "meter_id": threat.meter_id,
            "description": threat.description,
            "severity": threat.severity,
            "status": threat.status,
            "is_demo": threat.is_demo,
            "created_at": threat.created_at.isoformat(),
            "email_status": threat.email_status,
            "email_error": threat.email_error,
        },
    })
    return threat


@app.get("/api/readings/latest", response_model=list[ReadingOut])
def latest_readings(
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[Reading]:
    return list(
        session.scalars(select(Reading).order_by(Reading.timestamp.desc(), Reading.id.desc()).limit(limit)).all()
    )


@app.get("/api/costs/month-to-date", response_model=MeterCostsOut)
def month_to_date_meter_costs(session: DatabaseSession) -> MeterCostsOut:
    now = datetime.now(INDIA_TIMEZONE)
    period_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    setting = session.get(AppSetting, "tariff_per_kwh")
    if setting is None:
        raise HTTPException(status_code=500, detail="Tariff setting is missing")
    tariff = float(setting.value)

    consumers = list(
        session.scalars(
            select(MeterNode.id)
            .where(MeterNode.node_type == "consumer")
            .order_by(MeterNode.id)
        ).all()
    )
    sample_totals = session.execute(
        select(Reading.node_id, func.sum(Reading.real_power))
        .where(
            Reading.node_type == "consumer",
            Reading.timestamp >= period_start.astimezone(timezone.utc),
            Reading.timestamp <= now.astimezone(timezone.utc),
        )
        .group_by(Reading.node_id)
    ).all()
    energy_by_meter = {
        node_id: float(power_sample_sum or 0) * SIMULATION_INTERVAL_SECONDS / WATT_SECONDS_PER_KWH
        for node_id, power_sample_sum in sample_totals
    }

    return MeterCostsOut(
        period_start=period_start,
        tariff_per_kwh=tariff,
        meters=[
            MeterCostOut(
                node_id=node_id,
                energy_kwh=energy_by_meter.get(node_id, 0.0),
                cost_inr=energy_by_meter.get(node_id, 0.0) * tariff,
            )
            for node_id in consumers
        ],
    )


@app.get("/api/zones/{zone_id}/readings", response_model=list[ReadingOut])
def zone_readings(
    zone_id: str,
    session: DatabaseSession,
    limit: Annotated[int, Query(ge=1, le=500)] = 200,
) -> list[Reading]:
    if session.get(Zone, zone_id) is None:
        raise HTTPException(status_code=404, detail="Zone not found")
    return list(
        session.scalars(
            select(Reading)
            .where(Reading.zone_id == zone_id)
            .order_by(Reading.timestamp.desc(), Reading.id.desc())
            .limit(limit)
        ).all()
    )


@app.get("/api/events", response_model=list[TheftEventOut])
def list_events(
    session: DatabaseSession,
    status: str | None = None,
    zone_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[TheftEvent]:
    statement = select(TheftEvent)
    if status is not None:
        statement = statement.where(TheftEvent.status == status)
    if zone_id is not None:
        statement = statement.where(TheftEvent.zone_id == zone_id)
    statement = statement.order_by(TheftEvent.start_time.desc()).limit(limit)
    return list(session.scalars(statement).all())


@app.get("/api/settings", response_model=SettingsOut)
def get_settings(session: DatabaseSession) -> SettingsOut:
    setting = session.get(AppSetting, "tariff_per_kwh")
    if setting is None:
        raise HTTPException(status_code=500, detail="Tariff setting is missing")
    return SettingsOut(tariff_per_kwh=float(setting.value))


@app.put("/api/settings/tariff", response_model=SettingsOut)
def update_tariff(payload: SettingsUpdate, session: DatabaseSession) -> SettingsOut:
    setting = session.get(AppSetting, "tariff_per_kwh")
    if setting is None:
        setting = AppSetting(key="tariff_per_kwh", value=str(payload.tariff_per_kwh))
        session.add(setting)
    else:
        setting.value = str(payload.tariff_per_kwh)
    session.commit()
    return SettingsOut(tariff_per_kwh=payload.tariff_per_kwh)


@app.websocket("/ws/live")
async def live_updates(websocket: WebSocket) -> None:
    await manager.connect(websocket)
    await websocket.send_json({"type": "connected", "message": "GridGuard live feed connected"})
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


project_directory = Path(__file__).resolve().parents[2]
frontend_directory = project_directory / "Frontend" / "Frontend"
if not frontend_directory.is_dir():
    frontend_directory = project_directory / "Frontend"
if not frontend_directory.is_dir():
    frontend_directory = project_directory.parent / "Frontend" / "Frontend"
app.mount("/", StaticFiles(directory=frontend_directory, html=True), name="frontend")
