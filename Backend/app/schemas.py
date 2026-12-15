from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PoleOut(ORMModel):
    id: str
    feeder_id: str
    name: str
    latitude: float
    longitude: float


class ZoneOut(ORMModel):
    id: str
    feeder_id: str
    name: str
    from_pole_id: str
    to_pole_id: str
    voltage_level: str
    expected_line_loss_pct: float


class FeederOut(ORMModel):
    id: str
    name: str
    voltage_level: str
    poles: list[PoleOut]
    zones: list[ZoneOut]


class MeterNodeOut(ORMModel):
    id: str
    feeder_id: str
    zone_id: str
    pole_id: str
    name: str
    node_type: str
    voltage_level: str
    phase: str
    latitude: float
    longitude: float


class MeterNodeCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=100)
    zone_id: str = Field(min_length=1, max_length=32)
    phase: Literal["A", "B", "C"]
    email: str = Field(
        min_length=6,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )


class MeterContactOut(ORMModel):
    meter_id: str
    email: str
    updated_at: datetime


class MeterContactUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    email: str = Field(
        min_length=6,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    )


class MeterThreatOut(ORMModel):
    id: int
    meter_id: str
    description: str
    severity: str
    status: str
    is_demo: bool
    created_at: datetime
    email_status: str
    email_error: str | None


class ReadingOut(ORMModel):
    id: int
    node_id: str
    zone_id: str
    node_type: str
    voltage_level: str
    phase: str
    voltage: float
    phase_current: float
    neutral_current: float
    power_factor: float
    real_power: float
    timestamp: datetime


class TheftEventOut(ORMModel):
    id: int
    zone_id: str
    latitude: float
    longitude: float
    start_time: datetime
    end_time: datetime | None
    duration_seconds: int | None
    event_type: str
    unaccounted_current_a: float
    stolen_power_w: float
    stolen_energy_kwh: float
    estimated_loss_inr: float
    severity: str
    status: str


class SettingsOut(BaseModel):
    tariff_per_kwh: float


class MeterCostOut(BaseModel):
    node_id: str
    energy_kwh: float
    cost_inr: float


class MeterCostsOut(BaseModel):
    period_start: datetime
    tariff_per_kwh: float
    meters: list[MeterCostOut]


class SettingsUpdate(BaseModel):
    tariff_per_kwh: float = Field(ge=0, le=100_000)
