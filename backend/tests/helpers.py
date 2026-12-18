"""Shared test data builders."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.models import Bin, BinReading
from app.utils.classification import BinStatus, SensorStatus, classify_fill
from app.utils.sensor import calculate_fill_percentage

DEFAULT_BIN_VALUES: dict[str, Any] = {
    "location": "Simulation Zone A - Sample Location (simulated)",
    "latitude": 12.9716,
    "longitude": 77.5946,
    "installation_date": date(2026, 1, 15),
    "active_status": True,
    "bin_depth_cm": 30.0,
    "sensor_min_cm": 2.0,
    "sensor_max_cm": 35.0,
    "is_simulated": True,
    "current_status": BinStatus.OFFLINE.value,
    "current_sensor_status": SensorStatus.UNKNOWN.value,
}


def create_bin(session: Session, bin_id: str = "BIN001", **overrides: Any) -> Bin:
    values = dict(DEFAULT_BIN_VALUES)
    values.update(overrides)
    bin_row = Bin(bin_id=bin_id, **values)
    session.add(bin_row)
    session.commit()
    session.refresh(bin_row)
    return bin_row


def telemetry_payload(
    bin_id: str = "BIN001",
    *,
    distance_cm: float | None = 10.0,
    depth_cm: float = 30.0,
    sensor_min_cm: float = 2.0,
    sensor_max_cm: float = 35.0,
    sensor_status: SensorStatus = SensorStatus.OK,
    status: BinStatus | None = None,
    timestamp: datetime | None = None,
    message_id: str | None = None,
    temperature: float | None = 27.5,
    humidity: float | None = 55.0,
    include_derived: bool = True,
) -> dict[str, Any]:
    """Build a telemetry payload; derived fill/status use the shared sensor math."""
    payload: dict[str, Any] = {
        "bin_id": bin_id,
        "sensor_status": sensor_status.value,
        "timestamp": (timestamp or datetime.now(UTC)).isoformat(),
        "temperature": temperature,
        "humidity": humidity,
    }
    if sensor_status == SensorStatus.OK:
        assert distance_cm is not None
        payload["distance_cm"] = distance_cm
        if include_derived:
            fill = calculate_fill_percentage(
                distance_cm, depth_cm, sensor_min_cm, sensor_max_cm
            )
            payload["fill_percentage"] = fill
            payload["status"] = (status or classify_fill(fill)).value
    else:
        payload["distance_cm"] = None
        payload["fill_percentage"] = None
        payload["status"] = (status or BinStatus.OFFLINE).value
    if message_id is not None:
        payload["message_id"] = message_id
    return payload


def api_bin_payload(bin_id: str = "BIN001", **overrides: Any) -> dict[str, Any]:
    """Payload for POST /api/bins with clearly-labelled sample coordinates."""
    payload: dict[str, Any] = {
        "bin_id": bin_id,
        "location": f"Simulation Zone - Sample Location {bin_id} (simulated)",
        "latitude": 12.9716,
        "longitude": 77.5946,
        "installation_date": "2026-01-15",
        "bin_depth_cm": 30.0,
        "sensor_min_cm": 2.0,
        "sensor_max_cm": 35.0,
        "is_simulated": True,
    }
    payload.update(overrides)
    return payload


def add_reading(
    session: Session,
    bin_row: Bin,
    *,
    recorded_at: datetime,
    fill_percentage: float,
    sensor_status: SensorStatus = SensorStatus.OK,
    temperature: float | None = 27.5,
    humidity: float | None = 55.0,
    raw_distance_cm: float | None = None,
    key_suffix: str | None = None,
) -> BinReading:
    """Insert a measurement directly for analytics query tests."""
    if sensor_status == SensorStatus.OK:
        distance = round(bin_row.bin_depth_cm * (1.0 - fill_percentage / 100.0), 2)
        status = classify_fill(fill_percentage).value
        fill: float | None = fill_percentage
    else:
        distance = None
        status = BinStatus.OFFLINE.value
        fill = None
    key_basis = key_suffix or f"{bin_row.bin_id}-{recorded_at.isoformat()}-{fill_percentage}-{len(bin_row.readings) if bin_row in session else 'x'}"
    message_key = hashlib.sha256(
        f"{key_basis}-{recorded_at.timestamp()}".encode()
    ).hexdigest()
    reading = BinReading(
        bin_id=bin_row.bin_id,
        distance_cm=distance,
        raw_distance_cm=raw_distance_cm if raw_distance_cm is not None else distance,
        fill_percentage=fill,
        temperature=temperature,
        humidity=humidity,
        sensor_status=sensor_status.value,
        status=status,
        message_key=message_key,
        recorded_at=recorded_at.astimezone(UTC),
    )
    session.add(reading)
    session.commit()
    session.refresh(reading)
    return reading
