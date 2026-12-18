"""Bin lifecycle operations: safe metadata updates and deletion policy.

Deactivation is the soft-delete mechanism (``bins.active_status = false``).
It never removes readings, alerts, collection records or route stops, and the
bin remains addressable by its ``bin_id`` for history and detail views.
A hard delete is only permitted when the bin has no dependent records at all.
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Alert, Bin, BinReading, CollectionRecord, RouteStop
from app.schemas.bin import BinUpdate
from app.utils.sensor import MAX_SENSOR_RANGE_CM


def _validate_geometry(
    bin_depth_cm: float, sensor_min_cm: float, sensor_max_cm: float
) -> None:
    """Validate the effective geometry (existing values merged with the update)."""
    if not (0 < bin_depth_cm <= MAX_SENSOR_RANGE_CM):
        raise ValueError(f"bin_depth_cm must be greater than 0 and at most {MAX_SENSOR_RANGE_CM:g}")
    if not (0 <= sensor_min_cm <= MAX_SENSOR_RANGE_CM):
        raise ValueError(f"sensor_min_cm must be between 0 and {MAX_SENSOR_RANGE_CM:g}")
    if not (0 < sensor_max_cm <= MAX_SENSOR_RANGE_CM):
        raise ValueError(f"sensor_max_cm must be greater than 0 and at most {MAX_SENSOR_RANGE_CM:g}")
    if sensor_min_cm >= bin_depth_cm:
        raise ValueError("sensor_min_cm must be less than bin_depth_cm")
    if sensor_max_cm <= sensor_min_cm:
        raise ValueError("sensor_max_cm must be greater than sensor_min_cm")


def update_bin(session: Session, bin_row: Bin, payload: BinUpdate) -> Bin:
    """Apply a partial update after validating the merged configuration."""
    data = payload.model_dump(exclude_unset=True, exclude_none=True)
    _validate_geometry(
        float(data.get("bin_depth_cm", bin_row.bin_depth_cm)),
        float(data.get("sensor_min_cm", bin_row.sensor_min_cm)),
        float(data.get("sensor_max_cm", bin_row.sensor_max_cm)),
    )
    for field, value in data.items():
        setattr(bin_row, field, value)
    session.commit()
    session.refresh(bin_row)
    return bin_row


def bin_dependency_counts(session: Session, bin_id: str) -> dict[str, int]:
    """Rows that reference the bin and would be lost by a hard delete."""

    def count(model) -> int:
        return int(session.scalar(select(func.count()).select_from(model).where(model.bin_id == bin_id)) or 0)

    return {
        "reading": count(BinReading),
        "alert": count(Alert),
        "collection record": count(CollectionRecord),
        "route stop": count(RouteStop),
    }
