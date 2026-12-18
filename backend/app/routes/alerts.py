"""Alert history and acknowledgement endpoints."""

from __future__ import annotations

import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Alert, User
from app.schemas.alert import AlertOut, AlertPage
from app.security.dependencies import require_operator
from app.utils.classification import AlertType
from app.utils.time import utc_now

router = APIRouter(prefix="/alerts", tags=["alerts"])


@router.get("", response_model=AlertPage, summary="List alerts with filters and pagination")
def list_alerts(
    bin_id: str | None = Query(default=None, min_length=1, max_length=32),
    status_filter: Literal["active", "resolved", "all"] = Query(default="all", alias="status"),
    acknowledged: bool | None = Query(default=None),
    alert_type: AlertType | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: Session = Depends(get_db),
) -> AlertPage:
    conditions = []
    if bin_id is not None:
        conditions.append(Alert.bin_id == bin_id)
    if status_filter == "active":
        conditions.append(Alert.resolved_at.is_(None))
    elif status_filter == "resolved":
        conditions.append(Alert.resolved_at.is_not(None))
    if acknowledged is not None:
        conditions.append(Alert.acknowledged.is_(acknowledged))
    if alert_type is not None:
        conditions.append(Alert.alert_type == alert_type.value)

    total = int(db.scalar(select(func.count(Alert.id)).where(*conditions)) or 0)
    pages = math.ceil(total / page_size) if total else 0
    rows = db.scalars(
        select(Alert)
        .where(*conditions)
        .order_by(Alert.created_at.desc(), Alert.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    active_conditions = [Alert.resolved_at.is_(None)]
    if bin_id is not None:
        active_conditions.append(Alert.bin_id == bin_id)
    active_count = int(
        db.scalar(select(func.count(Alert.id)).where(*active_conditions)) or 0
    )

    return AlertPage(
        items=[AlertOut.model_validate(row) for row in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
        active_count=active_count,
    )


@router.post(
    "/{alert_id}/acknowledge",
    response_model=AlertOut,
    summary="Acknowledge an alert (idempotent)",
)
def acknowledge_alert(
    alert_id: int,
    _: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> AlertOut:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Alert {alert_id} not found")
    if not alert.acknowledged:
        alert.acknowledged = True
        alert.acknowledged_at = utc_now()
        db.commit()
        db.refresh(alert)
    return AlertOut.model_validate(alert)
