"""Unit tests for statistical time-to-full estimation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.analytics.predictions import estimate_fill_rate, predict_time_to_full

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 17, hour, minute, tzinfo=UTC)


def _series(values: list[float], start: datetime, step_minutes: int = 5) -> list[tuple[datetime, float]]:
    return [
        (start + timedelta(minutes=index * step_minutes), float(value))
        for index, value in enumerate(values)
    ]


def test_documented_example_40_to_60_in_one_hour_predicts_two_hours():
    readings = [(_at(10), 40.0), (_at(10, 30), 50.0), (_at(11), 60.0)]
    estimate = predict_time_to_full(60.0, readings, _at(11))

    assert estimate.state == "PREDICTED"
    assert estimate.fill_rate_pp_per_hour == pytest.approx(20.0, abs=0.01)
    assert estimate.remaining_capacity_percentage == 40.0
    assert estimate.estimated_hours_to_full == pytest.approx(2.0, abs=0.01)
    assert estimate.estimated_full_at == _at(13)
    assert estimate.readings_used == 3
    assert estimate.reason is None
    assert estimate.is_prediction is True


def test_rate_is_linear_fit_in_percentage_points_per_hour():
    readings = [
        (_at(10), 20.0),
        (_at(10, 15), 22.5),
        (_at(10, 30), 25.0),
        (_at(10, 45), 27.5),
        (_at(11), 30.0),
    ]
    rate = estimate_fill_rate(readings)
    assert rate.rate_pp_per_hour == pytest.approx(10.0, abs=0.01)
    assert rate.r_squared == pytest.approx(1.0)
    assert rate.outliers_removed == 0
    assert rate.confidence == "low"  # fewer than 6 readings


def test_insufficient_historical_data_returns_no_estimate():
    readings = [(_at(10), 40.0), (_at(10, 5), 41.0)]
    estimate = predict_time_to_full(41.0, readings, NOW)
    assert estimate.state == "INSUFFICIENT_DATA"
    assert estimate.reason == "insufficient_historical_data"
    assert estimate.estimated_hours_to_full is None
    assert estimate.estimated_full_at is None
    assert estimate.fill_rate_pp_per_hour is None
    assert estimate.is_prediction is False


def test_insufficient_time_span_returns_no_estimate():
    readings = [(_at(10, 0), 40.0), (_at(10, 2), 41.0), (_at(10, 5), 42.0)]
    estimate = predict_time_to_full(42.0, readings, NOW)
    assert estimate.state == "INSUFFICIENT_DATA"
    assert estimate.reason == "insufficient_time_span"
    assert estimate.estimated_hours_to_full is None


def test_zero_fill_rate_is_not_reported_as_a_prediction():
    readings = _series([50.0] * 6, _at(10))
    estimate = predict_time_to_full(50.0, readings, NOW)
    assert estimate.state == "NOT_FILLING"
    assert estimate.reason == "zero_or_negative_fill_rate"
    assert estimate.fill_rate_pp_per_hour == 0.0
    assert estimate.estimated_hours_to_full is None
    assert estimate.estimated_full_at is None
    assert estimate.is_prediction is False


def test_negative_fill_rate_is_not_reported_as_a_prediction():
    readings = _series([60.0, 59.0, 58.0, 57.0, 56.0, 55.0], _at(10))
    estimate = predict_time_to_full(55.0, readings, NOW)
    assert estimate.state == "NOT_FILLING"
    assert estimate.reason == "zero_or_negative_fill_rate"
    assert estimate.fill_rate_pp_per_hour is not None
    assert estimate.fill_rate_pp_per_hour < 0
    assert estimate.estimated_hours_to_full is None
    assert estimate.is_prediction is False


def test_already_full_bin_is_reported_without_division():
    readings = _series([80.0, 90.0, 100.0], _at(10))
    estimate = predict_time_to_full(100.0, readings, NOW)
    assert estimate.state == "ALREADY_FULL"
    assert estimate.reason == "bin_is_full"
    assert estimate.remaining_capacity_percentage == 0.0
    assert estimate.estimated_hours_to_full == 0.0
    assert estimate.estimated_full_at == NOW


def test_missing_current_fill_returns_no_data_state():
    estimate = predict_time_to_full(None, [], NOW)
    assert estimate.state == "NO_DATA"
    assert estimate.reason == "no_valid_fill_reading"
    assert estimate.estimated_hours_to_full is None
    assert estimate.is_prediction is False


def test_residual_outlier_spike_is_removed_before_fitting():
    # 12 pp/hour => +1 pp every 5 minutes. One reading is inflated by +12 pp.
    # (A drop of >= 20 pp after a spike would instead be treated as a collection
    # reset, which is covered by the collection-reset tests below.)
    values = [20.0, 21.0, 22.0, 23.0, 36.0, 25.0, 26.0, 27.0, 28.0, 29.0]
    readings = _series(values, _at(10))
    rate = estimate_fill_rate(readings)

    assert rate.outliers_removed == 1
    assert rate.rate_pp_per_hour == pytest.approx(12.0, abs=0.2)
    assert rate.r_squared is not None and rate.r_squared > 0.99
    assert rate.readings_used == 9
    assert rate.confidence == "medium"


def test_clean_linear_series_with_more_readings_is_high_confidence():
    values = [10.0 + 0.5 * index for index in range(12)]  # 6 pp/hour
    rate = estimate_fill_rate(_series(values, _at(9)))
    assert rate.rate_pp_per_hour == pytest.approx(6.0, abs=0.01)
    assert rate.confidence == "high"
    assert rate.outliers_removed == 0


def test_collection_reset_segment_is_used_for_current_estimate():
    values = [20.0, 30.0, 40.0, 50.0, 60.0, 2.0, 4.0, 6.0, 8.0, 10.0]
    readings = _series(values, _at(9))
    estimate = predict_time_to_full(10.0, readings, NOW)

    assert estimate.fill_rate_pp_per_hour == pytest.approx(24.0, abs=0.01)
    assert estimate.readings_used == 5
    assert estimate.remaining_capacity_percentage == 90.0
    assert estimate.estimated_hours_to_full == pytest.approx(3.75, abs=0.01)


def test_only_old_segment_is_used_when_collection_left_too_few_points():
    values = [20.0, 30.0, 40.0, 50.0, 2.0, 3.0]
    rate = estimate_fill_rate(_series(values, _at(9)))
    assert rate.rate_pp_per_hour is None
    assert rate.reason == "insufficient_historical_data"
    assert rate.readings_used == 2


def test_duplicate_timestamps_are_averaged_not_double_counted():
    timestamp = _at(10)
    readings = [
        (timestamp, 20.0),
        (timestamp, 24.0),
        (_at(10, 30), 32.0),
        (_at(11), 42.0),
    ]
    rate = estimate_fill_rate(readings)
    assert rate.readings_used == 3
    assert rate.rate_pp_per_hour == pytest.approx(20.0, abs=0.01)


def test_naive_timestamps_and_out_of_range_fills_are_rejected():
    with pytest.raises(ValueError):
        estimate_fill_rate([(datetime(2026, 12, 17, 10), 20.0)] * 3)
    with pytest.raises(ValueError):
        estimate_fill_rate([(_at(10), 20.0), (_at(10, 10), 101.0), (_at(10, 20), 30.0)])
    with pytest.raises(ValueError):
        predict_time_to_full(150.0, [], NOW)
