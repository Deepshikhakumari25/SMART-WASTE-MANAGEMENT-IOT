"""Time-to-full estimation from historical fill readings.

This module intentionally uses robust linear regression on historical readings,
not machine learning. It returns explicit states/reasons when data is
insufficient, the bin is full, or the fill level is not increasing.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

import numpy as np

DEFAULT_MIN_READINGS = 3
DEFAULT_MIN_SPAN_MINUTES = 15.0
DEFAULT_RESET_DROP_PP = 20.0

METHOD_DESCRIPTION = "robust_linear_regression"


@dataclass(frozen=True)
class FillRateEstimate:
    """Result of estimating a fill-rate slope (percentage points per hour)."""

    rate_pp_per_hour: float | None
    readings_used: int
    confidence: str
    r_squared: float | None
    outliers_removed: int
    reason: str | None
    window_start: datetime | None = None
    window_end: datetime | None = None


@dataclass(frozen=True)
class TimeToFullEstimate:
    """Prediction output for a single bin."""

    current_fill_percentage: float | None
    fill_rate_pp_per_hour: float | None
    remaining_capacity_percentage: float | None
    estimated_hours_to_full: float | None
    estimated_full_at: datetime | None
    readings_used: int
    confidence: str
    state: str
    reason: str | None
    is_prediction: bool = True


def _validate_reading(timestamp: datetime, fill: float) -> tuple[datetime, float]:
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("reading timestamps must be timezone-aware")
    if isinstance(fill, bool) or not isinstance(fill, (int, float, np.floating)):
        raise ValueError("fill_percentage must be numeric")
    fill_value = float(fill)
    if not math.isfinite(fill_value) or fill_value < 0.0 or fill_value > 100.0:
        raise ValueError("fill_percentage must be finite and between 0 and 100")
    return timestamp.astimezone(UTC), fill_value


def _deduplicate_points(
    readings: Sequence[tuple[datetime, float]],
) -> list[tuple[datetime, float]]:
    """Sort points and average fills that share the exact same timestamp."""
    cleaned: list[tuple[datetime, float]] = []
    for timestamp, fill in readings:
        cleaned.append(_validate_reading(timestamp, fill))
    cleaned.sort(key=lambda item: item[0])

    merged: list[tuple[datetime, float]] = []
    index = 0
    while index < len(cleaned):
        timestamp = cleaned[index][0]
        values = [cleaned[index][1]]
        index += 1
        while index < len(cleaned) and cleaned[index][0] == timestamp:
            values.append(cleaned[index][1])
            index += 1
        merged.append((timestamp, float(sum(values) / len(values))))
    return merged


def _segment_after_last_reset(
    points: list[tuple[datetime, float]], reset_drop_pp: float
) -> list[tuple[datetime, float]]:
    """Discard data before the most recent collection-style drop in fill."""
    start = 0
    for index in range(1, len(points)):
        previous_fill = points[index - 1][1]
        current_fill = points[index][1]
        if previous_fill - current_fill >= reset_drop_pp:
            start = index
    return points[start:]


def _linear_fit(
    timestamps: list[datetime], fills: np.ndarray, window_start: datetime
) -> tuple[float, float, float]:
    """Return ``(slope, intercept, r_squared)`` for fill vs. hours."""
    x = np.array(
        [(timestamp - window_start).total_seconds() / 3600.0 for timestamp in timestamps],
        dtype=float,
    )
    x_mean = float(x.mean())
    y_mean = float(fills.mean())
    sxx = float(np.sum((x - x_mean) ** 2))
    if sxx <= 0.0:
        return 0.0, y_mean, 1.0
    sxy = float(np.sum((x - x_mean) * (fills - y_mean)))
    slope = sxy / sxx
    intercept = y_mean - slope * x_mean
    predicted = intercept + slope * x
    ss_res = float(np.sum((fills - predicted) ** 2))
    ss_tot = float(np.sum((fills - y_mean) ** 2))
    r_squared = 1.0 if ss_tot <= 1e-12 else max(0.0, 1.0 - (ss_res / ss_tot))
    return slope, intercept, r_squared


def estimate_fill_rate(
    readings: Sequence[tuple[datetime, float]],
    *,
    min_readings: int = DEFAULT_MIN_READINGS,
    min_span_minutes: float = DEFAULT_MIN_SPAN_MINUTES,
    reset_drop_pp: float = DEFAULT_RESET_DROP_PP,
) -> FillRateEstimate:
    """Estimate the current fill rate in percentage points per hour.

    Steps:
    1. Sort and de-duplicate readings.
    2. Keep only the segment after the latest collection-like drop.
    3. Require a minimum number of readings and time span.
    4. Fit a least-squares line and remove residual outliers (MAD rule), then
       refit once.
    5. Report the slope, R-squared and a qualitative confidence label.
    """
    points = _deduplicate_points(readings)
    segment = _segment_after_last_reset(points, reset_drop_pp)
    if len(segment) < min_readings:
        return FillRateEstimate(
            rate_pp_per_hour=None,
            readings_used=len(segment),
            confidence="none",
            r_squared=None,
            outliers_removed=0,
            reason="insufficient_historical_data",
        )

    first_time, last_time = segment[0][0], segment[-1][0]
    span_minutes = (last_time - first_time).total_seconds() / 60.0
    if span_minutes < min_span_minutes:
        return FillRateEstimate(
            rate_pp_per_hour=None,
            readings_used=len(segment),
            confidence="none",
            r_squared=None,
            outliers_removed=0,
            reason="insufficient_time_span",
            window_start=first_time,
            window_end=last_time,
        )

    timestamps = [point[0] for point in segment]
    fills = np.array([point[1] for point in segment], dtype=float)
    window_start = first_time
    slope, intercept, r_squared = _linear_fit(timestamps, fills, window_start)
    outliers_removed = 0

    # One residual-based cleaning pass with a MAD threshold. This removes
    # isolated spikes without discarding genuine collections (handled above).
    if len(segment) >= max(5, min_readings + 1):
        x = np.array(
            [(timestamp - window_start).total_seconds() / 3600.0 for timestamp in timestamps],
            dtype=float,
        )
        residuals = fills - (intercept + slope * x)
        median_residual = float(np.median(residuals))
        mad = float(np.median(np.abs(residuals - median_residual)))
        threshold = 3.0 * 1.4826 * mad if mad > 0.0 else 1.0
        keep = np.abs(residuals - median_residual) <= threshold
        removed = int(len(segment) - int(keep.sum()))
        if 0 < removed and int(keep.sum()) >= min_readings:
            kept = [point for point, flag in zip(segment, keep, strict=True) if bool(flag)]
            timestamps = [point[0] for point in kept]
            fills = np.array([point[1] for point in kept], dtype=float)
            outliers_removed = removed
            slope, intercept, r_squared = _linear_fit(timestamps, fills, window_start)

    readings_used = len(timestamps)
    if readings_used >= 10 and r_squared >= 0.85:
        confidence = "high"
    elif readings_used >= 6 and r_squared >= 0.50:
        confidence = "medium"
    else:
        confidence = "low"

    return FillRateEstimate(
        rate_pp_per_hour=round(float(slope), 4),
        readings_used=readings_used,
        confidence=confidence,
        r_squared=round(float(r_squared), 4),
        outliers_removed=outliers_removed,
        reason=None,
        window_start=timestamps[0],
        window_end=timestamps[-1],
    )


def predict_time_to_full(
    current_fill_percentage: float | None,
    readings: Sequence[tuple[datetime, float]],
    now: datetime,
    *,
    min_readings: int = DEFAULT_MIN_READINGS,
    min_span_minutes: float = DEFAULT_MIN_SPAN_MINUTES,
    reset_drop_pp: float = DEFAULT_RESET_DROP_PP,
) -> TimeToFullEstimate:
    """Estimate remaining time until 100 % fill.

    The result is always explicitly labelled as a prediction. Zero/negative
    rates, missing data, short histories and already-full bins are reported as
    non-prediction states instead of guessing.
    """
    if now.tzinfo is None or now.utcoffset() is None:
        now = now.replace(tzinfo=UTC)

    rate = estimate_fill_rate(
        readings,
        min_readings=min_readings,
        min_span_minutes=min_span_minutes,
        reset_drop_pp=reset_drop_pp,
    )

    if current_fill_percentage is None:
        return TimeToFullEstimate(
            current_fill_percentage=None,
            fill_rate_pp_per_hour=rate.rate_pp_per_hour,
            remaining_capacity_percentage=None,
            estimated_hours_to_full=None,
            estimated_full_at=None,
            readings_used=rate.readings_used,
            confidence=rate.confidence,
            state="NO_DATA",
            reason="no_valid_fill_reading",
            is_prediction=False,
        )

    current = float(current_fill_percentage)
    if not math.isfinite(current) or current < 0.0 or current > 100.0:
        raise ValueError("current_fill_percentage must be between 0 and 100")
    remaining = round(max(0.0, 100.0 - current), 2)

    if current >= 100.0:
        return TimeToFullEstimate(
            current_fill_percentage=current,
            fill_rate_pp_per_hour=rate.rate_pp_per_hour,
            remaining_capacity_percentage=0.0,
            estimated_hours_to_full=0.0,
            estimated_full_at=now,
            readings_used=rate.readings_used,
            confidence=rate.confidence,
            state="ALREADY_FULL",
            reason="bin_is_full",
        )

    if rate.rate_pp_per_hour is None:
        return TimeToFullEstimate(
            current_fill_percentage=current,
            fill_rate_pp_per_hour=None,
            remaining_capacity_percentage=remaining,
            estimated_hours_to_full=None,
            estimated_full_at=None,
            readings_used=rate.readings_used,
            confidence=rate.confidence,
            state="INSUFFICIENT_DATA",
            reason=rate.reason or "insufficient_historical_data",
            is_prediction=False,
        )

    if rate.rate_pp_per_hour <= 0.0:
        return TimeToFullEstimate(
            current_fill_percentage=current,
            fill_rate_pp_per_hour=rate.rate_pp_per_hour,
            remaining_capacity_percentage=remaining,
            estimated_hours_to_full=None,
            estimated_full_at=None,
            readings_used=rate.readings_used,
            confidence=rate.confidence,
            state="NOT_FILLING",
            reason="zero_or_negative_fill_rate",
            is_prediction=False,
        )

    hours_to_full = remaining / rate.rate_pp_per_hour
    return TimeToFullEstimate(
        current_fill_percentage=current,
        fill_rate_pp_per_hour=rate.rate_pp_per_hour,
        remaining_capacity_percentage=remaining,
        estimated_hours_to_full=round(hours_to_full, 2),
        estimated_full_at=now + timedelta(hours=hours_to_full),
        readings_used=rate.readings_used,
        confidence=rate.confidence,
        state="PREDICTED",
        reason=None,
    )
