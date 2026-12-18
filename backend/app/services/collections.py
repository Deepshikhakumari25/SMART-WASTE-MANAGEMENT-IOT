"""Collection record service."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import Bin, CollectionRecord
from app.schemas.bin import CollectionCreate
from app.services.alerts import reset_alerts_on_collection
from app.utils.classification import CollectionSource


def create_manual_collection(
    session: Session,
    bin_row: Bin,
    payload: CollectionCreate,
    *,
    now: datetime,
    max_clock_skew_seconds: int,
    commit: bool = True,
) -> CollectionRecord:
    """Record a completed collection and reset the bin's alert state.

    The measured fill/status fields on the bin are not fabricated here; they
    change only when the next sensor reading arrives. ``commit=False`` lets a
    caller record the collection as part of a larger transaction.
    """
    collected_at = payload.collected_at or now
    if collected_at > now + timedelta(seconds=max_clock_skew_seconds):
        raise ValueError("collected_at is too far in the future")

    fill_before = (
        payload.fill_before_percentage
        if payload.fill_before_percentage is not None
        else bin_row.current_fill_percentage
    )
    fill_after = (
        payload.fill_after_percentage if payload.fill_after_percentage is not None else 0.0
    )
    record = CollectionRecord(
        bin_id=bin_row.bin_id,
        collected_at=collected_at,
        fill_before_percentage=fill_before,
        fill_after_percentage=fill_after,
        collected_by=payload.collected_by,
        notes=payload.notes,
        source=CollectionSource.MANUAL.value,
    )
    session.add(record)
    session.flush()
    reset_alerts_on_collection(session, bin_row, resolved_at=now)
    if commit:
        session.commit()
    return record
