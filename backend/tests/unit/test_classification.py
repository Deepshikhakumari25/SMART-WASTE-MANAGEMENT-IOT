"""Unit tests for fill-band boundary classification."""

from __future__ import annotations

import pytest

from app.utils.classification import (
    AlertType,
    BinStatus,
    alert_type_to_status,
    classify_fill,
    status_to_threshold_alert_type,
)


@pytest.mark.parametrize(
    ("fill", "expected"),
    [
        (0, BinStatus.NORMAL),
        (20, BinStatus.NORMAL),
        (49, BinStatus.NORMAL),
        (50, BinStatus.MONITOR),
        (79, BinStatus.MONITOR),
        (80, BinStatus.ALMOST_FULL),
        (85, BinStatus.ALMOST_FULL),
        (89, BinStatus.ALMOST_FULL),
        (90, BinStatus.CRITICAL),
        (95, BinStatus.CRITICAL),
        (100, BinStatus.CRITICAL),
    ],
)
def test_required_boundary_values(fill, expected):
    assert classify_fill(fill) == expected


@pytest.mark.parametrize(
    ("fill", "expected"),
    [
        (0.0, BinStatus.NORMAL),
        (49.99, BinStatus.NORMAL),
        (50.0, BinStatus.MONITOR),
        (79.99, BinStatus.MONITOR),
        (80.0, BinStatus.ALMOST_FULL),
        (89.99, BinStatus.ALMOST_FULL),
        (90.0, BinStatus.CRITICAL),
        (100.0, BinStatus.CRITICAL),
    ],
)
def test_fractional_boundaries_use_lower_bound_inclusive_bands(fill, expected):
    assert classify_fill(fill) == expected


@pytest.mark.parametrize("bad_fill", [-0.01, -1, 100.01, 150, float("nan"), float("inf"), True, "50", None])
def test_out_of_domain_fill_is_rejected(bad_fill):
    with pytest.raises(ValueError):
        classify_fill(bad_fill)  # type: ignore[arg-type]


def test_threshold_status_alert_mapping():
    assert status_to_threshold_alert_type(BinStatus.NORMAL) is None
    assert status_to_threshold_alert_type(BinStatus.MONITOR) == AlertType.MONITOR
    assert status_to_threshold_alert_type(BinStatus.ALMOST_FULL) == AlertType.ALMOST_FULL
    assert status_to_threshold_alert_type(BinStatus.CRITICAL) == AlertType.CRITICAL
    assert status_to_threshold_alert_type(BinStatus.OFFLINE) is None


def test_alert_type_status_mapping():
    assert alert_type_to_status(AlertType.MONITOR) == BinStatus.MONITOR
    assert alert_type_to_status(AlertType.ALMOST_FULL) == BinStatus.ALMOST_FULL
    assert alert_type_to_status(AlertType.CRITICAL) == BinStatus.CRITICAL
    assert alert_type_to_status(AlertType.OFFLINE) is None
    assert alert_type_to_status(AlertType.SENSOR_ERROR) is None
