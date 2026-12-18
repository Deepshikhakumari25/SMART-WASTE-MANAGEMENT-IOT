"""MQTT wire-format schemas and validation."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.utils.classification import AlertType, BinStatus, SensorStatus
from app.utils.time import ensure_utc

BIN_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$"
MESSAGE_ID_PATTERN = r"^[A-Za-z0-9._:-]+$"


class TelemetryPayload(BaseModel):
    """Payload published to ``smartwaste/bin/{bin_id}/data``.

    A valid measurement has ``sensor_status = OK`` and a numeric ``distance_cm``.
    An error event must carry a non-OK ``sensor_status``, ``distance_cm = null``
    and ``fill_percentage = null`` so an invalid echo can never be read as a
    full bin.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)

    bin_id: str = Field(pattern=BIN_ID_PATTERN)
    distance_cm: float | None = Field(default=None, ge=0, le=400)
    fill_percentage: float | None = Field(default=None, ge=0, le=100)
    status: BinStatus | None = None
    sensor_status: SensorStatus
    timestamp: datetime
    temperature: float | None = Field(default=None, ge=-50, le=125)
    humidity: float | None = Field(default=None, ge=0, le=100)
    message_id: str | None = Field(
        default=None, min_length=1, max_length=100, pattern=MESSAGE_ID_PATTERN
    )

    @field_validator("timestamp")
    @classmethod
    def _timestamp_must_be_aware(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @model_validator(mode="after")
    def _validate_measurement_consistency(self) -> "TelemetryPayload":
        if self.sensor_status == SensorStatus.OK:
            if self.distance_cm is None:
                raise ValueError("distance_cm is required when sensor_status is OK")
            if self.status == BinStatus.OFFLINE:
                raise ValueError("status cannot be OFFLINE when sensor_status is OK")
        else:
            if self.distance_cm is not None or self.fill_percentage is not None:
                raise ValueError(
                    "distance_cm and fill_percentage must be null when sensor_status is not OK"
                )
            if self.status not in (None, BinStatus.OFFLINE):
                raise ValueError(
                    "status must be OFFLINE or omitted when sensor_status is not OK"
                )
        return self


class AlertPayload(BaseModel):
    """Payload published to ``smartwaste/bin/{bin_id}/alert``."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, str_strip_whitespace=True)

    bin_id: str = Field(pattern=BIN_ID_PATTERN)
    alert_type: AlertType
    fill_percentage: float | None = Field(default=None, ge=0, le=100)
    message: str = Field(min_length=1, max_length=500)
    sensor_status: SensorStatus = SensorStatus.OK
    timestamp: datetime
    message_id: str | None = Field(
        default=None, min_length=1, max_length=100, pattern=MESSAGE_ID_PATTERN
    )

    @field_validator("timestamp")
    @classmethod
    def _timestamp_must_be_aware(cls, value: datetime) -> datetime:
        return ensure_utc(value)

    @model_validator(mode="after")
    def _validate_alert_consistency(self) -> "AlertPayload":
        if self.alert_type in (AlertType.OFFLINE, AlertType.SENSOR_ERROR):
            if self.fill_percentage is not None and self.alert_type == AlertType.OFFLINE:
                raise ValueError("fill_percentage must be null for OFFLINE alerts")
        else:
            if self.sensor_status != SensorStatus.OK:
                raise ValueError("threshold alerts require sensor_status OK")
            if self.fill_percentage is None:
                raise ValueError("fill_percentage is required for threshold alerts")
        return self
