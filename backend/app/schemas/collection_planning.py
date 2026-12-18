"""Schemas for collection planning: vehicles, crews, schedules and routes."""

from __future__ import annotations

from datetime import datetime, time

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.utils.classification import (
    BinStatus,
    PriorityBand,
    RouteStatus,
    StopStatus,
    VehicleStatus,
)
from app.utils.time import ensure_utc

CODE_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


def _validate_depot_pair(latitude: float | None, longitude: float | None) -> None:
    if (latitude is None) != (longitude is None):
        raise ValueError("depot_latitude and depot_longitude must be provided together")


# --------------------------------------------------------------------- vehicles
class VehicleCreate(_StrictModel):
    vehicle_code: str = Field(min_length=1, max_length=32, pattern=CODE_PATTERN)
    name: str = Field(min_length=2, max_length=100)
    capacity_kg: float | None = Field(default=None, gt=0)
    status: VehicleStatus = VehicleStatus.AVAILABLE
    depot_latitude: float | None = Field(default=None, ge=-90, le=90)
    depot_longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _depot_pair(self) -> "VehicleCreate":
        _validate_depot_pair(self.depot_latitude, self.depot_longitude)
        return self


class VehicleUpdate(_StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    capacity_kg: float | None = Field(default=None, gt=0)
    status: VehicleStatus | None = None
    depot_latitude: float | None = Field(default=None, ge=-90, le=90)
    depot_longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _depot_pair(self) -> "VehicleUpdate":
        provided = self.model_fields_set
        if ("depot_latitude" in provided) != ("depot_longitude" in provided):
            raise ValueError("depot_latitude and depot_longitude must be provided together")
        _validate_depot_pair(self.depot_latitude, self.depot_longitude)
        return self


class VehicleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vehicle_code: str
    name: str
    capacity_kg: float | None
    status: VehicleStatus
    depot_latitude: float | None
    depot_longitude: float | None
    notes: str | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------------ crews
class CrewCreate(_StrictModel):
    crew_code: str = Field(min_length=1, max_length=32, pattern=CODE_PATTERN)
    name: str = Field(min_length=2, max_length=100)
    lead_name: str | None = Field(default=None, max_length=100)
    active: bool = True
    notes: str | None = Field(default=None, max_length=500)


class CrewUpdate(_StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    lead_name: str | None = Field(default=None, max_length=100)
    active: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


class CrewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    crew_code: str
    name: str
    lead_name: str | None
    active: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime


# -------------------------------------------------------------------- schedules
class ScheduleCreate(_StrictModel):
    name: str = Field(min_length=2, max_length=100)
    day_of_week: int = Field(ge=0, le=6, description="0 = Monday … 6 = Sunday")
    departure_time: time
    vehicle_id: int | None = Field(default=None, gt=0)
    crew_id: int | None = Field(default=None, gt=0)
    active: bool = True
    notes: str | None = Field(default=None, max_length=500)


class ScheduleUpdate(_StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    departure_time: time | None = None
    vehicle_id: int | None = Field(default=None, gt=0)
    crew_id: int | None = Field(default=None, gt=0)
    active: bool | None = None
    notes: str | None = Field(default=None, max_length=500)


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    day_of_week: int
    departure_time: time
    vehicle_id: int | None
    crew_id: int | None
    active: bool
    notes: str | None
    created_at: datetime
    updated_at: datetime


# ----------------------------------------------------------------------- routes
class RouteCreate(_StrictModel):
    name: str = Field(min_length=2, max_length=100)
    scheduled_for: datetime | None = None
    vehicle_id: int | None = Field(default=None, gt=0)
    crew_id: int | None = Field(default=None, gt=0)
    bin_ids: list[str] | None = Field(default=None, max_length=100)
    optimize: bool = True
    start_latitude: float | None = Field(default=None, ge=-90, le=90)
    start_longitude: float | None = Field(default=None, ge=-180, le=180)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("scheduled_for")
    @classmethod
    def _scheduled_timezone(cls, value: datetime | None) -> datetime | None:
        return None if value is None else ensure_utc(value)

    @field_validator("bin_ids")
    @classmethod
    def _bin_ids(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        cleaned = [item.strip() for item in value if item.strip()]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("bin_ids must not contain duplicates")
        return cleaned

    @model_validator(mode="after")
    def _start_pair(self) -> "RouteCreate":
        _validate_depot_pair(self.start_latitude, self.start_longitude)
        return self


class RouteUpdate(_StrictModel):
    name: str | None = Field(default=None, min_length=2, max_length=100)
    scheduled_for: datetime | None = None
    vehicle_id: int | None = Field(default=None, gt=0)
    crew_id: int | None = Field(default=None, gt=0)
    status: RouteStatus | None = None
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("scheduled_for")
    @classmethod
    def _scheduled_timezone(cls, value: datetime | None) -> datetime | None:
        return None if value is None else ensure_utc(value)


class RouteStopOut(BaseModel):
    id: int
    sequence: int
    bin_id: str
    location: str
    latitude: float
    longitude: float
    priority_score: float
    priority_band: PriorityBand
    fill_at_planning: float | None
    current_fill_percentage: float | None
    current_status: BinStatus
    status: StopStatus
    leg_distance_km: float | None
    collected_at: datetime | None
    skipped_reason: str | None
    collection_record_id: int | None


class RouteOut(BaseModel):
    id: int
    route_code: str
    name: str
    scheduled_for: datetime | None
    status: RouteStatus
    schedule_id: int | None
    vehicle_id: int | None
    vehicle_code: str | None
    crew_id: int | None
    crew_name: str | None
    stop_count: int
    pending_stops: int
    collected_stops: int
    skipped_stops: int
    total_distance_km: float | None
    estimated_duration_minutes: int | None
    optimization_method: str
    distance_method: str
    notes: str | None
    started_at: datetime | None
    completed_at: datetime | None
    created_at: datetime


class RouteDetailOut(RouteOut):
    stops: list[RouteStopOut]


class StopCollectRequest(_StrictModel):
    collected_at: datetime | None = None
    collected_by: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)
    fill_after_percentage: float | None = Field(default=None, ge=0, le=100)

    @field_validator("collected_at")
    @classmethod
    def _collected_timezone(cls, value: datetime | None) -> datetime | None:
        return None if value is None else ensure_utc(value)


class StopSkipRequest(_StrictModel):
    reason: str = Field(min_length=1, max_length=255)
