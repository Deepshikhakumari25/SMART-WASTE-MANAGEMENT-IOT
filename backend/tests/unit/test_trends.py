"""Unit tests for pandas-based fill trend aggregation."""

from __future__ import annotations

from datetime import UTC, datetime

from app.analytics.trends import compute_fill_trends

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def _reading(bin_id: str, day: int, hour: int, fill: float) -> dict[str, object]:
    return {
        "bin_id": bin_id,
        "recorded_at": datetime(2026, 12, day, hour, 0, tzinfo=UTC),
        "fill_percentage": fill,
    }


BINS = [
    {"bin_id": "BIN001", "location": "Zone A", "current_status": "MONITOR"},
    {"bin_id": "BIN002", "location": "Zone B", "current_status": "NORMAL"},
]
READINGS = [
    _reading("BIN001", 16, 8, 10.0),
    _reading("BIN001", 16, 9, 30.0),
    _reading("BIN001", 17, 8, 20.0),  # collection drop from 30 -> 20 not counted as waste
    _reading("BIN001", 17, 9, 35.0),
    _reading("BIN002", 16, 8, 40.0),
    _reading("BIN002", 16, 9, 50.0),
]


def test_daily_fill_trends_aggregate_average_min_max_and_count():
    result = compute_fill_trends(READINGS, BINS, period_days=7, now=NOW)

    assert result["period_days"] == 7
    assert result["bin_id"] is None
    assert [point["date"] for point in result["daily_trends"]] == ["2026-12-16", "2026-12-17"]
    day_one, day_two = result["daily_trends"]
    assert day_one == {
        "date": "2026-12-16",
        "average_fill_percentage": 32.5,
        "min_fill_percentage": 10.0,
        "max_fill_percentage": 50.0,
        "reading_count": 4,
    }
    assert day_two == {
        "date": "2026-12-17",
        "average_fill_percentage": 27.5,
        "min_fill_percentage": 20.0,
        "max_fill_percentage": 35.0,
        "reading_count": 2,
    }


def test_waste_generation_counts_positive_changes_only():
    result = compute_fill_trends(READINGS, BINS, period_days=7, now=NOW)
    assert result["daily_waste_generation"] == [
        {"date": "2026-12-16", "estimated_waste_generated_pp": 30.0},
        {"date": "2026-12-17", "estimated_waste_generated_pp": 15.0},
    ]


def test_bin_series_and_comparison_rows():
    result = compute_fill_trends(READINGS, BINS, period_days=7, now=NOW)

    assert result["bin_series"] == [
        {
            "bin_id": "BIN001",
            "location": "Zone A",
            "points": [
                {"date": "2026-12-16", "average_fill_percentage": 20.0},
                {"date": "2026-12-17", "average_fill_percentage": 27.5},
            ],
        },
        {
            "bin_id": "BIN002",
            "location": "Zone B",
            "points": [{"date": "2026-12-16", "average_fill_percentage": 45.0}],
        },
    ]
    comparison = {row["bin_id"]: row for row in result["bin_comparison"]}
    assert comparison["BIN001"]["average_fill_percentage"] == 23.75
    assert comparison["BIN001"]["latest_fill_percentage"] == 35.0
    assert comparison["BIN001"]["max_fill_percentage"] == 35.0
    assert comparison["BIN001"]["reading_count"] == 4
    assert comparison["BIN001"]["current_status"] == "MONITOR"
    assert comparison["BIN002"]["average_fill_percentage"] == 45.0
    assert comparison["BIN002"]["latest_fill_percentage"] == 50.0


def test_filtering_to_single_bin():
    result = compute_fill_trends(READINGS, BINS, period_days=7, now=NOW, bin_id="BIN001")
    assert result["bin_id"] == "BIN001"
    assert [row["bin_id"] for row in result["bin_comparison"]] == ["BIN001"]
    assert result["daily_trends"][0]["average_fill_percentage"] == 20.0
    assert result["daily_waste_generation"][0]["estimated_waste_generated_pp"] == 20.0


def test_empty_readings_returns_empty_series_but_keeps_bin_comparison():
    result = compute_fill_trends([], BINS, period_days=7, now=NOW)
    assert result["daily_trends"] == []
    assert result["bin_series"] == []
    assert result["daily_waste_generation"] == []
    assert len(result["bin_comparison"]) == 2
    assert all(row["average_fill_percentage"] is None for row in result["bin_comparison"])
    assert all(row["reading_count"] == 0 for row in result["bin_comparison"])


def test_readings_outside_period_are_excluded():
    old = [
        {
            "bin_id": "BIN001",
            "recorded_at": datetime(2026, 11, 1, 8, 0, tzinfo=UTC),
            "fill_percentage": 90.0,
        }
    ]
    result = compute_fill_trends(old, BINS, period_days=7, now=NOW)
    assert result["daily_trends"] == []
    assert result["bin_comparison"][0]["reading_count"] == 0
