"""Bin registry and collection schemas."""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.alert import AlertOut
from app.schemas.reading import ReadingOut
from app.utils.classification import BinStatus, SensorStatus
from app.utils.sensor import DEFAULT_SENSOR_MARGIN_CM, MAX_SENSOR_RANGE_CM, MIN_SENSOR_RANGE_CM
from app.utils.time import ensure_utc


class BinCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    bin_id: str = Field(
        min_length=1,
        max_length=32,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
        description="Unique business identifier, e.g. BIN001",
    )
    location: str = Field(min_length=2, max_length=255)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    installation_date: date | None = None
    active_status: bool = True
    bin_depth_cm: float = Field(gt=0, le=MAX_SENSOR_RANGE_CM)
    sensor_min_cm: float = Field(default=MIN_SENSOR_RANGE_CM, ge=0, le=MAX_SENSOR_RANGE_CM)
    sensor_max_cm: float | None = Field(default=None, gt=0, le=MAX_SENSOR_RANGE_CM)
    is_simulated: bool = True

    @field_validator("location")
    @classmethod
    def _location_not_blank(cls, value: str) -> str:
        if len(value.strip()) < 2:
            raise ValueError("location must contain at least 2 non-space characters")
        return value.strip()

    @model_validator(mode="after")
    def _resolve_sensor_range(self) -> "BinCreate":
        if self.sensor_max_cm is None:
            self.sensor_max_cm = min(
                MAX_SENSOR_RANGE_CM, float(self.bin_depth_cm) + DEFAULT_SENSOR_MARGIN_CM
            )
        if self.sensor_min_cm >= self.bin_depth_cm:
            raise ValueError("sensor_min_cm must be less than bin_depth_cm")
        if self.sensor_max_cm <= self.sensor_min_cm:
            raise ValueError("sensor_max_cm must be greater than sensor_min_cm")
        return self


class BinOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bin_id: str
    location: str
    latitude: float
    longitude: float
    installation_date: date
    active_status: bool
    bin_depth_cm: float
    sensor_min_cm: float
    sensor_max_cm: float
    is_simulated: bool
    current_fill_percentage: float | None
    current_status: BinStatus
    current_sensor_status: SensorStatus
    last_threshold_status: BinStatus | None
    last_distance_cm: float | None
    last_seen_at: datetime | None
    last_reading_at: datetime | None
    created_at: datetime
    updated_at: datetime
    active_alert_count: int = 0


class BinDetail(BinOut):
    latest_reading: ReadingOut | None = None
    active_alerts: list[AlertOut] = Field(default_factory=list)


class BinUpdate(BaseModel):
    """Partial update of editable bin metadata.

    ``bin_id`` is the immutable identity and is not accepted. Fields set to
    ``null`` are treated as omitted (the columns are not nullable).
    ``active_status`` is the lifecycle flag used for deactivation.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    location: str | None = Field(default=None, min_length=2, max_length=255)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    installation_date: date | None = None
    active_status: bool | None = None
    bin_depth_cm: float | None = Field(default=None, gt=0, le=MAX_SENSOR_RANGE_CM)
    sensor_min_cm: float | None = Field(default=None, ge=0, le=MAX_SENSOR_RANGE_CM)
    sensor_max_cm: float | None = Field(default=None, gt=0, le=MAX_SENSOR_RANGE_CM)

    @field_validator("location")
    @classmethod
    def _location_not_blank(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if len(value.strip()) < 2:
            raise ValueError("location must contain at least 2 non-space characters")
        return value.strip()


class BinListOut(BaseModel):
    items: list[BinOut]
    total: int
    simulated: int
    hardware: int


class CollectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)

    collected_at: datetime | None = None
    fill_before_percentage: float | None = Field(default=None, ge=0, le=100)
    fill_after_percentage: float | None = Field(default=None, ge=0, le=100)
    collected_by: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=500)

    @field_validator("collected_at")
    @classmethod
    def _collected_at_timezone(cls, value: datetime | None) -> datetime | None:
        return None if value is None else ensure_utc(value)


class CollectionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bin_id: str
    collected_at: datetime
    fill_before_percentage: float | None
    fill_after_percentage: float | None
    collected_by: str | None
    notes: str | None
    source: str
    created_at: datetime
