"""Analytics, trends and prediction endpoints."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.predictions import (
    METHOD_DESCRIPTION,
    predict_time_to_full,
)
from app.analytics.trends import compute_fill_trends
from app.database import get_db
from app.models import Alert, Bin, BinReading, CollectionRecord
from app.routes.health import compute_data_mode
from app.routes.bins import BIN_ID_PATH
from app.schemas.analytics import (
    FillTrendsOut,
    HighestFillBin,
    OverviewOut,
    PredictionOut,
    PredictionsOut,
)
from app.utils.classification import BinStatus, SensorStatus
from app.utils.time import utc_now

router = APIRouter(prefix="/analytics", tags=["analytics"])


@router.get("/overview", response_model=OverviewOut, summary="Dashboard summary metrics")
def analytics_overview(db: Session = Depends(get_db)) -> OverviewOut:
    now = utc_now()
    bins = list(db.scalars(select(Bin).where(Bin.active_status.is_(True))).all())

    by_status = {bin_status.value: 0 for bin_status in BinStatus}
    for bin_row in bins:
        if bin_row.current_status in by_status:
            by_status[bin_row.current_status] += 1

    fill_rows = [
        bin_row
        for bin_row in bins
        if bin_row.current_fill_percentage is not None
        and bin_row.current_status != BinStatus.OFFLINE.value
    ]
    average_fill = (
        round(sum(float(row.current_fill_percentage) for row in fill_rows) / len(fill_rows), 2)
        if fill_rows
        else None
    )
    highest: HighestFillBin | None = None
    if fill_rows:
        top = max(fill_rows, key=lambda row: float(row.current_fill_percentage))
        highest = HighestFillBin(
            bin_id=top.bin_id,
            location=top.location,
            fill_percentage=float(top.current_fill_percentage),
            status=BinStatus(top.current_status),
        )

    total_readings = int(db.scalar(select(func.count(BinReading.id))) or 0)
    readings_24h = int(
        db.scalar(
            select(func.count(BinReading.id)).where(
                BinReading.recorded_at >= now - timedelta(hours=24)
            )
        )
        or 0
    )
    active_alerts = int(
        db.scalar(select(func.count(Alert.id)).where(Alert.resolved_at.is_(None))) or 0
    )
    unacknowledged = int(
        db.scalar(
            select(func.count(Alert.id)).where(
                Alert.resolved_at.is_(None), Alert.acknowledged.is_(False)
            )
        )
        or 0
    )
    collections_7d = int(
        db.scalar(
            select(func.count(CollectionRecord.id)).where(
                CollectionRecord.collected_at >= now - timedelta(days=7)
            )
        )
        or 0
    )
    simulated = sum(1 for bin_row in bins if bin_row.is_simulated)
    return OverviewOut(
        total_bins=len(bins),
        active_bins=len(bins),
        simulated_bins=simulated,
        hardware_bins=len(bins) - simulated,
        by_status=by_status,
        average_fill_percentage=average_fill,
        highest_fill_bin=highest,
        total_readings=total_readings,
        readings_last_24h=readings_24h,
        active_alerts=active_alerts,
        unacknowledged_active_alerts=unacknowledged,
        collections_last_7_days=collections_7d,
        data_mode=compute_data_mode(bins),
        last_updated=now,
    )


@router.get(
    "/fill-trends",
    response_model=FillTrendsOut,
    summary="Daily fill trends, waste generation estimate and bin comparison",
)
def analytics_fill_trends(
    bin_id: str | None = Query(default=None, min_length=1, max_length=32),
    days: int = Query(default=7, ge=1, le=90),
    db: Session = Depends(get_db),
) -> FillTrendsOut:
    now = utc_now()
    cutoff = now - timedelta(days=days)

    bins_statement = select(Bin).order_by(Bin.bin_id)
    if bin_id is not None:
        if db.scalar(select(Bin.id).where(Bin.bin_id == bin_id)) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
        bins_statement = bins_statement.where(Bin.bin_id == bin_id)
    else:
        bins_statement = bins_statement.where(Bin.active_status.is_(True))
    bins_rows = list(db.scalars(bins_statement).all())
    bins_info = [
        {
            "bin_id": row.bin_id,
            "location": row.location,
            "current_status": row.current_status,
        }
        for row in bins_rows
    ]
    bin_ids = {row.bin_id for row in bins_rows}

    reading_rows: list[dict[str, object]] = []
    if bin_ids:
        statement = (
            select(BinReading.bin_id, BinReading.recorded_at, BinReading.fill_percentage)
            .where(
                BinReading.bin_id.in_(bin_ids),
                BinReading.recorded_at >= cutoff,
                BinReading.recorded_at <= now,
                BinReading.sensor_status == SensorStatus.OK.value,
                BinReading.fill_percentage.is_not(None),
            )
            .order_by(BinReading.recorded_at)
        )
        reading_rows = [
            {"bin_id": row[0], "recorded_at": row[1], "fill_percentage": row[2]}
            for row in db.execute(statement).all()
        ]

    result = compute_fill_trends(
        reading_rows, bins_info, period_days=days, now=now, bin_id=bin_id
    )
    return FillTrendsOut.model_validate(result)


@router.get(
    "/predictions",
    response_model=PredictionsOut,
    summary="Estimated time-to-full from historical readings (statistical prediction)",
)
def analytics_predictions(
    window_hours: int = Query(default=24, ge=1, le=168),
    bin_id: str | None = Query(default=None, min_length=1, max_length=32),
    db: Session = Depends(get_db),
) -> PredictionsOut:
    now = utc_now()
    cutoff = now - timedelta(hours=window_hours)

    bins_statement = select(Bin).where(Bin.active_status.is_(True)).order_by(Bin.bin_id)
    if bin_id is not None:
        if db.scalar(select(Bin.id).where(Bin.bin_id == bin_id)) is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Bin '{bin_id}' not found")
        bins_statement = bins_statement.where(Bin.bin_id == bin_id)
    bins_rows = list(db.scalars(bins_statement).all())
    bin_ids = [row.bin_id for row in bins_rows]

    grouped: dict[str, list[tuple[datetime, float]]] = defaultdict(list)
    if bin_ids:
        rows = db.execute(
            select(BinReading.bin_id, BinReading.recorded_at, BinReading.fill_percentage)
            .where(
                BinReading.bin_id.in_(bin_ids),
                BinReading.recorded_at >= cutoff,
                BinReading.recorded_at <= now,
                BinReading.sensor_status == SensorStatus.OK.value,
                BinReading.fill_percentage.is_not(None),
            )
            .order_by(BinReading.recorded_at)
        ).all()
        for row in rows:
            grouped[str(row[0])].append((row[1], float(row[2])))

    predictions: list[PredictionOut] = []
    for bin_row in bins_rows:
        points = grouped.get(bin_row.bin_id, [])
        current_fill = points[-1][1] if points else bin_row.current_fill_percentage
        estimate = predict_time_to_full(current_fill, points, now)
        predictions.append(
            PredictionOut(
                bin_id=bin_row.bin_id,
                location=bin_row.location,
                current_fill_percentage=estimate.current_fill_percentage,
                fill_rate_pp_per_hour=estimate.fill_rate_pp_per_hour,
                remaining_capacity_percentage=estimate.remaining_capacity_percentage,
                estimated_hours_to_full=estimate.estimated_hours_to_full,
                estimated_full_at=estimate.estimated_full_at,
                readings_used=estimate.readings_used,
                confidence=estimate.confidence,
                state=estimate.state,
                reason=estimate.reason,
                is_prediction=estimate.is_prediction,
            )
        )

    return PredictionsOut(
        generated_at=now,
        window_hours=window_hours,
        method=METHOD_DESCRIPTION,
        methodology=(
            "Estimated time-to-full = remaining capacity / fill rate. Fill rate is the "
            "robust linear-regression slope of valid fill readings in the lookback window, "
            "after the latest collection-style drop, with MAD-based residual outlier "
            "removal. Estimates are statistical predictions, not machine learning, and "
            "are omitted when historical data is insufficient or the rate is zero/negative."
        ),
        predictions=predictions,
    )
