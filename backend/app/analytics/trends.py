"""Pandas-based historical aggregation for trends and bin comparisons."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import pandas as pd


def _round_or_none(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    return round(float(value), 2)


def compute_fill_trends(
    readings: Sequence[Mapping[str, Any]],
    bins: Sequence[Mapping[str, Any]],
    *,
    period_days: int,
    now: datetime,
    bin_id: str | None = None,
) -> dict[str, Any]:
    """Aggregate valid readings into daily trends, comparisons and waste generation.

    ``readings`` rows need ``bin_id``, ``recorded_at`` and ``fill_percentage``.
    ``bins`` rows need ``bin_id``, ``location`` and ``current_status``.

    Waste generation is an estimate in percentage points: for each bin, the
    positive increases between consecutive valid readings are summed per day.
    Collection resets (negative changes) are therefore not counted as waste.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    cutoff = now - timedelta(days=period_days)

    bin_rows = [dict(row) for row in bins if bin_id is None or row["bin_id"] == bin_id]
    bin_ids = [row["bin_id"] for row in bin_rows]
    reading_rows = [
        dict(row)
        for row in readings
        if (bin_id is None or row["bin_id"] == bin_id)
        and (not bin_ids or row["bin_id"] in bin_ids)
    ]

    if not reading_rows:
        return {
            "period_days": period_days,
            "bin_id": bin_id,
            "generated_at": now,
            "daily_trends": [],
            "bin_series": [],
            "daily_waste_generation": [],
            "bin_comparison": [
                {
                    "bin_id": row["bin_id"],
                    "location": row["location"],
                    "average_fill_percentage": None,
                    "latest_fill_percentage": None,
                    "max_fill_percentage": None,
                    "reading_count": 0,
                    "current_status": row["current_status"],
                }
                for row in bin_rows
            ],
        }

    frame = pd.DataFrame(reading_rows)
    frame["recorded_at"] = pd.to_datetime(frame["recorded_at"], utc=True)
    frame["fill_percentage"] = pd.to_numeric(frame["fill_percentage"], errors="coerce")
    frame = frame.dropna(subset=["fill_percentage", "recorded_at"])
    frame = frame[(frame["recorded_at"] >= cutoff) & (frame["recorded_at"] <= now)]
    frame = frame.sort_values(["recorded_at", "bin_id"]).reset_index(drop=True)

    if frame.empty:
        return compute_fill_trends([], bins, period_days=period_days, now=now, bin_id=bin_id)

    frame["date"] = frame["recorded_at"].dt.strftime("%Y-%m-%d")

    daily = (
        frame.groupby("date", as_index=False)
        .agg(
            average_fill_percentage=("fill_percentage", "mean"),
            min_fill_percentage=("fill_percentage", "min"),
            max_fill_percentage=("fill_percentage", "max"),
            reading_count=("fill_percentage", "count"),
        )
        .sort_values("date")
    )
    daily_trends = [
        {
            "date": str(row.date),
            "average_fill_percentage": round(float(row.average_fill_percentage), 2),
            "min_fill_percentage": round(float(row.min_fill_percentage), 2),
            "max_fill_percentage": round(float(row.max_fill_percentage), 2),
            "reading_count": int(row.reading_count),
        }
        for row in daily.itertuples(index=False)
    ]

    bin_series: list[dict[str, Any]] = []
    for row in bin_rows:
        subset = frame[frame["bin_id"] == row["bin_id"]]
        if subset.empty:
            continue
        grouped = (
            subset.groupby("date", as_index=False)
            .agg(average_fill_percentage=("fill_percentage", "mean"))
            .sort_values("date")
        )
        bin_series.append(
            {
                "bin_id": row["bin_id"],
                "location": row["location"],
                "points": [
                    {
                        "date": str(point.date),
                        "average_fill_percentage": round(
                            float(point.average_fill_percentage), 2
                        ),
                    }
                    for point in grouped.itertuples(index=False)
                ],
            }
        )

    # Positive fill increases between consecutive readings per bin, by day.
    frame["previous_fill"] = frame.groupby("bin_id")["fill_percentage"].shift(1)
    frame["increase"] = (frame["fill_percentage"] - frame["previous_fill"]).clip(lower=0.0)
    frame["increase"] = frame["increase"].fillna(0.0)
    generation = (
        frame.groupby("date", as_index=False)
        .agg(estimated_waste_generated_pp=("increase", "sum"))
        .sort_values("date")
    )
    daily_waste_generation = [
        {
            "date": str(row.date),
            "estimated_waste_generated_pp": round(float(row.estimated_waste_generated_pp), 2),
        }
        for row in generation.itertuples(index=False)
    ]

    totals = (
        frame.groupby("bin_id", as_index=False)
        .agg(
            average_fill_percentage=("fill_percentage", "mean"),
            max_fill_percentage=("fill_percentage", "max"),
            reading_count=("fill_percentage", "count"),
        )
    )
    totals_by_bin = {str(row.bin_id): row for row in totals.itertuples(index=False)}
    latest_frame = (
        frame.sort_values("recorded_at").groupby("bin_id", as_index=False).tail(1)
    )
    latest_by_bin = {str(row.bin_id): row for row in latest_frame.itertuples(index=False)}

    bin_comparison: list[dict[str, Any]] = []
    for row in bin_rows:
        identifier = row["bin_id"]
        aggregate = totals_by_bin.get(identifier)
        latest = latest_by_bin.get(identifier)
        bin_comparison.append(
            {
                "bin_id": identifier,
                "location": row["location"],
                "average_fill_percentage": (
                    _round_or_none(aggregate.average_fill_percentage) if aggregate else None
                ),
                "latest_fill_percentage": (
                    _round_or_none(latest.fill_percentage) if latest else None
                ),
                "max_fill_percentage": (
                    _round_or_none(aggregate.max_fill_percentage) if aggregate else None
                ),
                "reading_count": int(aggregate.reading_count) if aggregate else 0,
                "current_status": row["current_status"],
            }
        )

    return {
        "period_days": period_days,
        "bin_id": bin_id,
        "generated_at": now,
        "daily_trends": daily_trends,
        "bin_series": bin_series,
        "daily_waste_generation": daily_waste_generation,
        "bin_comparison": bin_comparison,
    }
