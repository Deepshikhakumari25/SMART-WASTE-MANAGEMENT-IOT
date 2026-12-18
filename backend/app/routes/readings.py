"""Paginated historical readings endpoint."""

from __future__ import annotations

import math
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Bin, BinReading
from app.schemas.reading import ReadingOut, ReadingPage
from app.utils.classification import SensorStatus
from app.utils.time import ensure_utc

router = APIRouter(prefix="/readings", tags=["readings"])


def _validated_time(value: datetime | None, name: str) -> datetime | None:
    if value is None:
        return None
    try:
        return ensure_utc(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{name} must include a timezone offset",
        ) from None


@router.get("", response_model=ReadingPage, summary="List historical readings (paginated)")
def list_readings(
    bin_id: str | None = Query(default=None, min_length=1, max_length=32),
    sensor_status: SensorStatus | None = Query(default=None),
    valid_only: bool = Query(default=False, description="Only valid OK measurements with fill values"),
    from_ts: datetime | None = Query(default=None, alias="from"),
    to_ts: datetime | None = Query(default=None, alias="to"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> ReadingPage:
    from_utc = _validated_time(from_ts, "from")
    to_utc = _validated_time(to_ts, "to")
    if from_utc is not None and to_utc is not None and from_utc > to_utc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="'from' must be earlier than or equal to 'to'",
        )

    conditions = []
    if bin_id is not None:
        exists = db.scalar(select(Bin.id).where(Bin.bin_id == bin_id))
        if exists is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
        conditions.append(BinReading.bin_id == bin_id)
    if sensor_status is not None:
        conditions.append(BinReading.sensor_status == sensor_status.value)
    if valid_only:
        conditions.append(BinReading.sensor_status == SensorStatus.OK.value)
        conditions.append(BinReading.fill_percentage.is_not(None))
    if from_utc is not None:
        conditions.append(BinReading.recorded_at >= from_utc)
    if to_utc is not None:
        conditions.append(BinReading.recorded_at <= to_utc)

    total = int(
        db.scalar(select(func.count(BinReading.id)).where(*conditions)) or 0
    )
    pages = math.ceil(total / page_size) if total else 0
    rows = db.scalars(
        select(BinReading)
        .where(*conditions)
        .order_by(BinReading.recorded_at.desc(), BinReading.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return ReadingPage(
        items=[ReadingOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )
