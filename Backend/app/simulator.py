import asyncio
import random
from collections import defaultdict
from datetime import datetime, timezone
from typing import Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import (
    SIMULATION_INTERVAL_SECONDS,
)
from app.models import MeterNode, Reading, Zone


class BroadcastManager(Protocol):
    async def broadcast(self, message: dict[str, object]) -> None: ...


class SensorSimulator:
    def __init__(self) -> None:
        self.random = random.Random()

    def generate_readings(self, session: Session) -> list[Reading]:
        zones = session.scalars(select(Zone)).all()
        nodes = session.scalars(select(MeterNode).order_by(MeterNode.id)).all()
        nodes_by_zone: dict[str, list[MeterNode]] = defaultdict(list)
        for node in nodes:
            nodes_by_zone[node.zone_id].append(node)

        timestamp = datetime.now(timezone.utc)
        readings: list[Reading] = []
        for zone in zones:
            zone_nodes = nodes_by_zone[zone.id]
            consumer_values: dict[str, list[tuple[MeterNode, float, float, float]]] = defaultdict(list)
            for node in zone_nodes:
                if node.node_type != "consumer":
                    continue
                base_current = 5.0 + sum(ord(char) for char in node.id) % 6 * 1.8
                current = max(0.1, base_current + self.random.uniform(-0.15, 0.15))
                voltage = self._nominal_voltage(node.voltage_level) + self.random.uniform(-0.5, 0.5)
                power_factor = self.random.uniform(0.915, 0.925)
                real_power = voltage * current * power_factor
                neutral_current = max(0.0, current + self.random.uniform(-0.02, 0.02))
                consumer_values[node.phase].append((node, current, power_factor, real_power))
                readings.append(
                    self._reading(
                        node=node,
                        voltage=voltage,
                        phase_current=current,
                        neutral_current=neutral_current,
                        power_factor=power_factor,
                        real_power=real_power,
                        timestamp=timestamp,
                    )
                )

            upstream_by_phase = {node.phase: node for node in zone_nodes if node.node_type == "upstream"}
            for phase, values in consumer_values.items():
                upstream = upstream_by_phase[phase]
                loss = 0.04
                # Summing RMS currents is an approximation for this simulator.
                current_sum = sum(value[1] for value in values)
                power_sum = sum(value[3] for value in values)
                upstream_current = current_sum * (1.0 + loss)
                upstream_voltage = self._nominal_voltage(upstream.voltage_level)
                readings.append(
                    self._reading(
                        node=upstream,
                        voltage=upstream_voltage + self.random.uniform(-0.5, 0.5),
                        phase_current=upstream_current,
                        neutral_current=upstream_current * self.random.uniform(0.01, 0.015),
                        power_factor=self.random.uniform(0.915, 0.925),
                        real_power=power_sum * (1.0 + loss),
                        timestamp=timestamp,
                    )
                )
        return readings

    @staticmethod
    def _nominal_voltage(voltage_level: str) -> float:
        return {"11kV": 11_000.0, "415V": 415.0, "230V": 230.0}[voltage_level]

    @staticmethod
    def _reading(
        node: MeterNode,
        voltage: float,
        phase_current: float,
        neutral_current: float,
        power_factor: float,
        real_power: float,
        timestamp: datetime,
    ) -> Reading:
        return Reading(
            node_id=node.id,
            zone_id=node.zone_id,
            node_type=node.node_type,
            voltage_level=node.voltage_level,
            phase=node.phase,
            voltage=voltage,
            phase_current=phase_current,
            neutral_current=neutral_current,
            power_factor=power_factor,
            real_power=real_power,
            timestamp=timestamp,
        )


async def run_simulator(
    session_factory: sessionmaker[Session],
    manager: BroadcastManager,
) -> None:
    simulator = SensorSimulator()
    while True:
        with session_factory() as session:
            readings = simulator.generate_readings(session)
            session.add_all(readings)
            session.commit()
            payload = [
                {
                    "id": reading.id,
                    "node_id": reading.node_id,
                    "zone_id": reading.zone_id,
                    "node_type": reading.node_type,
                    "voltage_level": reading.voltage_level,
                    "phase": reading.phase,
                    "voltage": reading.voltage,
                    "phase_current": reading.phase_current,
                    "neutral_current": reading.neutral_current,
                    "power_factor": reading.power_factor,
                    "real_power": reading.real_power,
                    "timestamp": reading.timestamp.isoformat(),
                }
                for reading in readings
            ]
        await manager.broadcast({"type": "readings", "data": payload})
        await asyncio.sleep(SIMULATION_INTERVAL_SECONDS)
