from datetime import datetime, timezone

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base, UTCDateTime


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Feeder(Base):
    __tablename__ = "feeders"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    voltage_level: Mapped[str] = mapped_column(String(16), nullable=False, default="11kV")
    poles: Mapped[list["Pole"]] = relationship(back_populates="feeder")
    zones: Mapped[list["Zone"]] = relationship(back_populates="feeder")


class Pole(Base):
    __tablename__ = "poles"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    feeder_id: Mapped[str] = mapped_column(ForeignKey("feeders.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    feeder: Mapped[Feeder] = relationship(back_populates="poles")


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    feeder_id: Mapped[str] = mapped_column(ForeignKey("feeders.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    from_pole_id: Mapped[str] = mapped_column(ForeignKey("poles.id"), nullable=False)
    to_pole_id: Mapped[str] = mapped_column(ForeignKey("poles.id"), nullable=False)
    voltage_level: Mapped[str] = mapped_column(String(16), nullable=False)
    expected_line_loss_pct: Mapped[float] = mapped_column(Float, nullable=False)

    feeder: Mapped[Feeder] = relationship(back_populates="zones")
    from_pole: Mapped[Pole] = relationship(foreign_keys=[from_pole_id])
    to_pole: Mapped[Pole] = relationship(foreign_keys=[to_pole_id])
    meter_nodes: Mapped[list["MeterNode"]] = relationship(back_populates="zone")
    readings: Mapped[list["Reading"]] = relationship(back_populates="zone")


class MeterNode(Base):
    __tablename__ = "meter_nodes"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    feeder_id: Mapped[str] = mapped_column(ForeignKey("feeders.id"), nullable=False)
    zone_id: Mapped[str] = mapped_column(ForeignKey("zones.id"), nullable=False)
    pole_id: Mapped[str] = mapped_column(ForeignKey("poles.id"), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    node_type: Mapped[str] = mapped_column(String(16), nullable=False)
    voltage_level: Mapped[str] = mapped_column(String(16), nullable=False)
    phase: Mapped[str] = mapped_column(String(1), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)

    zone: Mapped[Zone] = relationship(back_populates="meter_nodes")
    readings: Mapped[list["Reading"]] = relationship(back_populates="node")


class MeterContact(Base):
    __tablename__ = "meter_contacts"

    meter_id: Mapped[str] = mapped_column(ForeignKey("meter_nodes.id"), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now)


class MeterThreat(Base):
    __tablename__ = "meter_threats"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    meter_id: Mapped[str] = mapped_column(ForeignKey("meter_nodes.id"), nullable=False, index=True)
    description: Mapped[str] = mapped_column(String(200), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active", index=True)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)
    email_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    email_error: Mapped[str | None] = mapped_column(String(300), nullable=True)


class Reading(Base):
    __tablename__ = "readings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    node_id: Mapped[str] = mapped_column(ForeignKey("meter_nodes.id"), nullable=False, index=True)
    zone_id: Mapped[str] = mapped_column(ForeignKey("zones.id"), nullable=False, index=True)
    node_type: Mapped[str] = mapped_column(String(16), nullable=False)
    voltage_level: Mapped[str] = mapped_column(String(16), nullable=False)
    phase: Mapped[str] = mapped_column(String(1), nullable=False)
    voltage: Mapped[float] = mapped_column(Float, nullable=False)
    phase_current: Mapped[float] = mapped_column(Float, nullable=False)
    neutral_current: Mapped[float] = mapped_column(Float, nullable=False)
    power_factor: Mapped[float] = mapped_column(Float, nullable=False)
    real_power: Mapped[float] = mapped_column(Float, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(UTCDateTime(), default=utc_now, index=True)

    node: Mapped[MeterNode] = relationship(back_populates="readings")
    zone: Mapped[Zone] = relationship(back_populates="readings")


class TheftEvent(Base):
    __tablename__ = "theft_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    zone_id: Mapped[str] = mapped_column(ForeignKey("zones.id"), nullable=False, index=True)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    start_time: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False, index=True)
    end_time: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    duration_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    unaccounted_current_a: Mapped[float] = mapped_column(Float, nullable=False)
    stolen_power_w: Mapped[float] = mapped_column(Float, nullable=False)
    stolen_energy_kwh: Mapped[float] = mapped_column(Float, nullable=False)
    estimated_loss_inr: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="Active", index=True)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(128), nullable=False)
