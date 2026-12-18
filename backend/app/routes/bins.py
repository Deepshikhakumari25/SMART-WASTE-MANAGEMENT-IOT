"""Bin registry, detail and collection endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import Alert, Bin, BinReading, CollectionRecord, User
from app.schemas.alert import AlertOut
from app.schemas.bin import (
    BinCreate,
    BinDetail,
    BinListOut,
    BinOut,
    BinUpdate,
    CollectionCreate,
    CollectionOut,
)
from app.schemas.reading import ReadingOut
from app.security.dependencies import require_admin, require_operator
from app.services.bin_lifecycle import bin_dependency_counts, update_bin
from app.services.collections import create_manual_collection
from app.utils.classification import BinStatus, SensorStatus, UserRole
from app.utils.time import utc_now

router = APIRouter(prefix="/bins", tags=["bins"])

BIN_ID_PATH = Path(
    min_length=1,
    max_length=32,
    pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    description="Registered bin identifier",
)


def active_alert_counts(db: Session, bin_ids: list[str] | None = None) -> dict[str, int]:
    statement = (
        select(Alert.bin_id, func.count(Alert.id))
        .where(Alert.resolved_at.is_(None))
        .group_by(Alert.bin_id)
    )
    if bin_ids is not None:
        if not bin_ids:
            return {}
        statement = statement.where(Alert.bin_id.in_(bin_ids))
    return {str(bin_id): int(count) for bin_id, count in db.execute(statement).all()}


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("", response_model=BinListOut, summary="List registered bins with current state")
def list_bins(
    status_filter: BinStatus | None = Query(default=None, alias="status"),
    simulated: bool | None = Query(default=None),
    include_inactive: bool = Query(default=False),
    search: str | None = Query(default=None, min_length=1, max_length=100),
    db: Session = Depends(get_db),
) -> BinListOut:
    statement = select(Bin)
    if not include_inactive:
        statement = statement.where(Bin.active_status.is_(True))
    if search is not None:
        term = f"%{_escape_like(search)}%"
        statement = statement.where(
            or_(
                Bin.bin_id.ilike(term, escape="\\"),
                Bin.location.ilike(term, escape="\\"),
            )
        )
    if status_filter is not None:
        statement = statement.where(Bin.current_status == status_filter.value)
    if simulated is not None:
        statement = statement.where(Bin.is_simulated.is_(simulated))
    bins = list(db.scalars(statement.order_by(Bin.bin_id)).all())
    counts = active_alert_counts(db, [bin_row.bin_id for bin_row in bins])

    items: list[BinOut] = []
    for bin_row in bins:
        item = BinOut.model_validate(bin_row)
        item.active_alert_count = counts.get(bin_row.bin_id, 0)
        items.append(item)

    simulated_count = sum(1 for bin_row in bins if bin_row.is_simulated)
    return BinListOut(
        items=items,
        total=len(items),
        simulated=simulated_count,
        hardware=len(items) - simulated_count,
    )


@router.post(
    "",
    response_model=BinOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new bin",
)
def create_bin(
    payload: BinCreate,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> BinOut:
    existing = db.scalar(select(Bin).where(Bin.bin_id == payload.bin_id))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Bin '{payload.bin_id}' is already registered",
        )

    assert payload.sensor_max_cm is not None  # resolved by BinCreate validator
    bin_row = Bin(
        bin_id=payload.bin_id,
        location=payload.location,
        latitude=payload.latitude,
        longitude=payload.longitude,
        installation_date=payload.installation_date or utc_now().date(),
        active_status=payload.active_status,
        bin_depth_cm=payload.bin_depth_cm,
        sensor_min_cm=payload.sensor_min_cm,
        sensor_max_cm=payload.sensor_max_cm,
        is_simulated=payload.is_simulated,
        current_status=BinStatus.OFFLINE.value,
        current_sensor_status=SensorStatus.UNKNOWN.value,
    )
    db.add(bin_row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Bin '{payload.bin_id}' is already registered",
        ) from None
    db.refresh(bin_row)
    result = BinOut.model_validate(bin_row)
    result.active_alert_count = 0
    return result


@router.patch(
    "/{bin_id}",
    response_model=BinOut,
    summary="Update bin metadata or activate/deactivate the bin",
)
def patch_bin(
    payload: BinUpdate,
    bin_id: str = BIN_ID_PATH,
    actor: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> BinOut:
    if "active_status" in payload.model_fields_set and actor.role != UserRole.ADMIN.value:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can change a bin's lifecycle status",
        )
    bin_row = db.scalar(select(Bin).where(Bin.bin_id == bin_id))
    if bin_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
    try:
        updated = update_bin(db, bin_row, payload)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)
        ) from None
    result = BinOut.model_validate(updated)
    result.active_alert_count = active_alert_counts(db, [bin_id]).get(bin_id, 0)
    return result


@router.delete(
    "/{bin_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a bin only when it has no dependent records",
)
def delete_bin(
    bin_id: str = BIN_ID_PATH,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Response:
    bin_row = db.scalar(select(Bin).where(Bin.bin_id == bin_id))
    if bin_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
    counts = bin_dependency_counts(db, bin_id)
    dependent = {label: count for label, count in counts.items() if count}
    if dependent:
        summary = ", ".join(
            f"{count} {label}{'' if count == 1 else 's'}" for label, count in dependent.items()
        )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Bin '{bin_id}' cannot be deleted because it has dependent records "
                f"({summary}). Deactivate it instead (PATCH active_status=false); "
                "its history is preserved."
            ),
        )
    db.delete(bin_row)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{bin_id}", response_model=BinDetail, summary="Get one bin with latest reading and active alerts")
def get_bin(bin_id: str = BIN_ID_PATH, db: Session = Depends(get_db)) -> BinDetail:
    bin_row = db.scalar(select(Bin).where(Bin.bin_id == bin_id))
    if bin_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")

    latest_reading = db.scalar(
        select(BinReading)
        .where(BinReading.bin_id == bin_id)
        .order_by(BinReading.recorded_at.desc(), BinReading.id.desc())
        .limit(1)
    )
    active_alerts = list(
        db.scalars(
            select(Alert)
            .where(Alert.bin_id == bin_id, Alert.resolved_at.is_(None))
            .order_by(Alert.created_at.desc(), Alert.id.desc())
        ).all()
    )
    detail = BinDetail.model_validate(bin_row)
    detail.active_alert_count = len(active_alerts)
    detail.latest_reading = (
        ReadingOut.model_validate(latest_reading) if latest_reading is not None else None
    )
    detail.active_alerts = [AlertOut.model_validate(alert) for alert in active_alerts]
    return detail


@router.get(
    "/{bin_id}/collections",
    response_model=list[CollectionOut],
    summary="List collection records for a bin",
)
def list_bin_collections(
    bin_id: str = BIN_ID_PATH,
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[CollectionOut]:
    bin_row = db.scalar(select(Bin).where(Bin.bin_id == bin_id))
    if bin_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
    records = db.scalars(
        select(CollectionRecord)
        .where(CollectionRecord.bin_id == bin_id)
        .order_by(CollectionRecord.collected_at.desc(), CollectionRecord.id.desc())
        .limit(limit)
    ).all()
    return [CollectionOut.model_validate(record) for record in records]


@router.post(
    "/{bin_id}/collections",
    response_model=CollectionOut,
    status_code=status.HTTP_201_CREATED,
    summary="Record a completed collection and reset the bin's alert state",
)
def create_bin_collection(
    payload: CollectionCreate,
    bin_id: str = BIN_ID_PATH,
    _: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> CollectionOut:
    bin_row = db.scalar(select(Bin).where(Bin.bin_id == bin_id))
    if bin_row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
    settings = get_settings()
    try:
        record = create_manual_collection(
            db,
            bin_row,
            payload,
            now=utc_now(),
            max_clock_skew_seconds=settings.max_clock_skew_seconds,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from None
    return CollectionOut.model_validate(record)
