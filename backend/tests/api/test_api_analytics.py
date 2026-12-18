"""API tests for overview, fill trends and time-to-full predictions."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.models import Alert, Bin, CollectionRecord
from tests.helpers import add_reading, create_bin


def utc_now() -> datetime:
    return datetime.now(UTC)


class TestOverview:
    def _seed(self, db_session, now: datetime):
        create_bin(
            db_session, "BIN001",
            current_status="CRITICAL", current_sensor_status="OK",
            current_fill_percentage=92.0, location="Zone A",
        )
        create_bin(
            db_session, "BIN002",
            current_status="NORMAL", current_sensor_status="OK",
            current_fill_percentage=30.0, location="Zone B",
        )
        create_bin(
            db_session, "BIN003",
            current_status="OFFLINE", current_sensor_status="NO_DATA",
            current_fill_percentage=75.0, location="Zone C", is_simulated=False,
        )
        create_bin(
            db_session, "BIN004",
            current_status="CRITICAL", current_sensor_status="OK",
            current_fill_percentage=100.0, active_status=False,
        )
        # Readings: two recent, one old; inactive bin reading is counted in total only.
        from sqlalchemy import select

        from app.models import Bin
        rows = {b.bin_id: b for b in db_session.scalars(select(Bin)).all()}
        add_reading(db_session, rows["BIN001"], recorded_at=now - timedelta(hours=1), fill_percentage=90.0, key_suffix="o1")
        add_reading(db_session, rows["BIN001"], recorded_at=now - timedelta(hours=2), fill_percentage=88.0, key_suffix="o2")
        add_reading(db_session, rows["BIN002"], recorded_at=now - timedelta(days=10), fill_percentage=20.0, key_suffix="o3")
        add_reading(db_session, rows["BIN004"], recorded_at=now - timedelta(hours=1), fill_percentage=100.0, key_suffix="o4")

        db_session.add_all(
            [
                Alert(bin_id="BIN001", alert_type="MONITOR", message="resolved", created_at=now - timedelta(hours=5), resolved_at=now - timedelta(hours=4)),
                Alert(bin_id="BIN001", alert_type="CRITICAL", message="active unack", fill_percentage=92.0, created_at=now - timedelta(hours=1)),
                Alert(bin_id="BIN003", alert_type="OFFLINE", message="active ack", acknowledged=True, acknowledged_at=now, created_at=now - timedelta(minutes=30)),
                Alert(bin_id="BIN004", alert_type="CRITICAL", message="resolved inactive bin alert", created_at=now, resolved_at=now),
            ]
        )
        db_session.add_all(
            [
                CollectionRecord(bin_id="BIN001", collected_at=now - timedelta(days=2), source="manual", fill_before_percentage=80.0),
                CollectionRecord(bin_id="BIN002", collected_at=now - timedelta(days=10), source="manual", fill_before_percentage=60.0),
            ]
        )
        db_session.commit()

    def test_overview_aggregates_active_bins(self, client, db_session):
        now = utc_now()
        self._seed(db_session, now)
        response = client.get("/api/analytics/overview")
        assert response.status_code == 200
        body = response.json()

        assert body["total_bins"] == 3
        assert body["active_bins"] == 3
        assert body["simulated_bins"] == 2
        assert body["hardware_bins"] == 1
        assert body["data_mode"] == "mixed"
        assert body["by_status"] == {
            "NORMAL": 1, "MONITOR": 0, "ALMOST_FULL": 0, "CRITICAL": 1, "OFFLINE": 1,
        }
        # OFFLINE bins are excluded from the average even when a stale fill is kept.
        assert body["average_fill_percentage"] == 61.0
        assert body["highest_fill_bin"]["bin_id"] == "BIN001"
        assert body["highest_fill_bin"]["fill_percentage"] == 92.0
        assert body["highest_fill_bin"]["status"] == "CRITICAL"
        assert body["highest_fill_bin"]["location"] == "Zone A"
        assert body["total_readings"] == 4
        assert body["readings_last_24h"] == 3
        assert body["active_alerts"] == 2
        assert body["unacknowledged_active_alerts"] == 1
        assert body["collections_last_7_days"] == 1
        assert "last_updated" in body

    def test_overview_with_no_bins_is_empty_and_simulation_mode(self, client):
        body = client.get("/api/analytics/overview").json()
        assert body["total_bins"] == 0
        assert body["data_mode"] == "simulation"
        assert body["average_fill_percentage"] is None
        assert body["highest_fill_bin"] is None
        assert body["by_status"] == {
            "NORMAL": 0, "MONITOR": 0, "ALMOST_FULL": 0, "CRITICAL": 0, "OFFLINE": 0,
        }

    def test_overview_data_mode_hardware_only(self, client, db_session):
        create_bin(db_session, "BINH1", is_simulated=False)
        assert client.get("/api/analytics/overview").json()["data_mode"] == "hardware"


class TestFillTrends:
    def _seed(self, db_session, anchor: datetime):
        create_bin(db_session, "BIN001", current_status="MONITOR", location="Zone A")
        create_bin(db_session, "BIN002", current_status="ALMOST_FULL", location="Zone B")
        create_bin(db_session, "BIN003", current_status="OFFLINE", location="Zone C")
        create_bin(db_session, "BIN004", current_status="NORMAL", active_status=False, location="Zone D")
        previous_day = anchor - timedelta(days=1)
        rows = [
            ("BIN001", previous_day, 30.0),
            ("BIN001", previous_day + timedelta(minutes=10), 50.0),
            ("BIN001", anchor, 20.0),
            ("BIN001", anchor + timedelta(minutes=10), 40.0),
            ("BIN002", anchor, 80.0),
            ("BIN004", anchor, 90.0),
        ]
        from sqlalchemy import select

        from app.models import Bin
        bin_rows = {row.bin_id: row for row in db_session.scalars(select(Bin)).all()}
        for index, (bin_id, stamp, fill) in enumerate(rows):
            add_reading(db_session, bin_rows[bin_id], recorded_at=stamp, fill_percentage=fill, key_suffix=f"t-{index}")

    def _anchor(self, now: datetime) -> datetime:
        # Two hours ago, truncated to the hour, so seeded readings at anchor and
        # anchor + 10 minutes are always in the past and on the same UTC day.
        return (now - timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)

    def test_daily_trends_series_comparison_and_waste_generation(self, client, db_session):
        now = utc_now()
        anchor = self._anchor(now)
        self._seed(db_session, anchor)
        response = client.get("/api/analytics/fill-trends", params={"days": 3})
        assert response.status_code == 200
        body = response.json()

        prev_date = (anchor - timedelta(days=1)).date().isoformat()
        curr_date = anchor.date().isoformat()
        assert body["period_days"] == 3
        assert body["bin_id"] is None
        assert [point["date"] for point in body["daily_trends"]] == [prev_date, curr_date]
        assert body["daily_trends"][0] == {
            "date": prev_date,
            "average_fill_percentage": 40.0,
            "min_fill_percentage": 30.0,
            "max_fill_percentage": 50.0,
            "reading_count": 2,
        }
        assert body["daily_trends"][1] == {
            "date": curr_date,
            "average_fill_percentage": 46.67,
            "min_fill_percentage": 20.0,
            "max_fill_percentage": 80.0,
            "reading_count": 3,
        }

        # Negative change (50 -> 20 across days) is not counted as waste; the
        # inactive bin's reading is excluded entirely.
        assert body["daily_waste_generation"] == [
            {"date": prev_date, "estimated_waste_generated_pp": 20.0},
            {"date": curr_date, "estimated_waste_generated_pp": 20.0},
        ]

        series = {entry["bin_id"]: entry for entry in body["bin_series"]}
        assert set(series) == {"BIN001", "BIN002"}
        assert series["BIN001"]["location"] == "Zone A"
        assert series["BIN001"]["points"] == [
            {"date": prev_date, "average_fill_percentage": 40.0},
            {"date": curr_date, "average_fill_percentage": 30.0},
        ]
        assert series["BIN002"]["points"] == [{"date": curr_date, "average_fill_percentage": 80.0}]

        comparison = {row["bin_id"]: row for row in body["bin_comparison"]}
        assert set(comparison) == {"BIN001", "BIN002", "BIN003"}
        assert comparison["BIN001"] == {
            "bin_id": "BIN001",
            "location": "Zone A",
            "average_fill_percentage": 35.0,
            "latest_fill_percentage": 40.0,
            "max_fill_percentage": 50.0,
            "reading_count": 4,
            "current_status": "MONITOR",
        }
        assert comparison["BIN002"]["average_fill_percentage"] == 80.0
        assert comparison["BIN002"]["current_status"] == "ALMOST_FULL"
        assert comparison["BIN003"]["average_fill_percentage"] is None
        assert comparison["BIN003"]["reading_count"] == 0

    def test_single_bin_filter(self, client, db_session):
        now = utc_now()
        anchor = self._anchor(now)
        self._seed(db_session, anchor)
        body = client.get("/api/analytics/fill-trends", params={"days": 3, "bin_id": "BIN001"}).json()
        assert body["bin_id"] == "BIN001"
        assert [row["bin_id"] for row in body["bin_comparison"]] == ["BIN001"]
        assert [point["average_fill_percentage"] for point in body["daily_trends"]] == [40.0, 30.0]
        assert [point["estimated_waste_generated_pp"] for point in body["daily_waste_generation"]] == [20.0, 20.0]

    def test_inactive_bin_can_be_requested_explicitly(self, client, db_session):
        now = utc_now()
        anchor = self._anchor(now)
        self._seed(db_session, anchor)
        body = client.get("/api/analytics/fill-trends", params={"days": 3, "bin_id": "BIN004"}).json()
        assert [row["bin_id"] for row in body["bin_comparison"]] == ["BIN004"]
        assert body["bin_comparison"][0]["latest_fill_percentage"] == 90.0

    def test_period_shorter_than_data_excludes_old_readings(self, client, db_session):
        now = utc_now()
        create_bin(db_session, "BIN001")
        from sqlalchemy import select

        from app.models import Bin
        bin1 = db_session.scalar(select(Bin).where(Bin.bin_id == "BIN001"))
        add_reading(db_session, bin1, recorded_at=now - timedelta(hours=25), fill_percentage=10.0, key_suffix="old-1")
        add_reading(db_session, bin1, recorded_at=now - timedelta(hours=1), fill_percentage=70.0, key_suffix="new-1")

        one_day = client.get("/api/analytics/fill-trends", params={"days": 1}).json()
        assert len(one_day["daily_trends"]) == 1
        assert one_day["daily_trends"][0]["average_fill_percentage"] == 70.0
        assert one_day["daily_trends"][0]["reading_count"] == 1
        assert one_day["bin_comparison"][0]["reading_count"] == 1
        # The first reading inside the window has no previous reading to compare
        # against, so no waste is attributed to it.
        assert one_day["daily_waste_generation"] == [
            {"date": one_day["daily_trends"][0]["date"], "estimated_waste_generated_pp": 0.0}
        ]

        two_days = client.get("/api/analytics/fill-trends", params={"days": 2}).json()
        assert sum(point["reading_count"] for point in two_days["daily_trends"]) == 2
        assert two_days["bin_comparison"][0]["reading_count"] == 2

    def test_unknown_bin_returns_404_and_invalid_days_422(self, client):
        assert client.get("/api/analytics/fill-trends", params={"bin_id": "NOPE999"}).status_code == 404
        assert client.get("/api/analytics/fill-trends", params={"days": 0}).status_code == 422
        assert client.get("/api/analytics/fill-trends", params={"days": 91}).status_code == 422
        assert client.get("/api/analytics/fill-trends", params={"days": "week"}).status_code == 422

    def test_bin_without_readings_returns_empty_trends(self, client, db_session):
        create_bin(db_session, "BIN001")
        create_bin(db_session, "BIN002")
        body = client.get("/api/analytics/fill-trends").json()
        assert body["period_days"] == 7
        assert body["daily_trends"] == []
        assert body["bin_series"] == []
        assert body["daily_waste_generation"] == []
        assert len(body["bin_comparison"]) == 2
        assert all(row["average_fill_percentage"] is None for row in body["bin_comparison"])


class TestPredictionsEndpoint:
    def _seed(self, db_session, now: datetime):
        create_bin(
            db_session, "BIN001", current_status="MONITOR", current_sensor_status="OK",
            current_fill_percentage=60.0, location="Zone A",
        )
        create_bin(
            db_session, "BIN002", current_status="CRITICAL", current_sensor_status="OK",
            current_fill_percentage=100.0, location="Zone B",
        )
        create_bin(
            db_session, "BIN003", current_status="OFFLINE", current_sensor_status="NO_DATA",
            current_fill_percentage=None, location="Zone C",
        )
        create_bin(
            db_session, "BIN004", current_status="NORMAL", current_sensor_status="OK",
            current_fill_percentage=20.0, location="Zone D", active_status=False,
        )
        from sqlalchemy import select

        from app.models import Bin
        bin1 = db_session.scalar(select(Bin).where(Bin.bin_id == "BIN001"))
        # 40 -> 60 over exactly one hour (20 pp/hour) -> 40 % remaining => 2 hours.
        add_reading(db_session, bin1, recorded_at=now - timedelta(minutes=70), fill_percentage=40.0, key_suffix="p1")
        add_reading(db_session, bin1, recorded_at=now - timedelta(minutes=40), fill_percentage=50.0, key_suffix="p2")
        add_reading(db_session, bin1, recorded_at=now - timedelta(minutes=10), fill_percentage=60.0, key_suffix="p3")

    def test_predictions_cover_predicted_full_and_no_data_states(self, client, db_session):
        now = utc_now()
        self._seed(db_session, now)
        response = client.get("/api/analytics/predictions")
        assert response.status_code == 200
        body = response.json()

        assert body["window_hours"] == 24
        assert body["method"] == "robust_linear_regression"
        assert "not machine learning" in body["methodology"].lower()
        assert "generated_at" in body

        predictions = {row["bin_id"]: row for row in body["predictions"]}
        assert set(predictions) == {"BIN001", "BIN002", "BIN003"}  # inactive bin excluded

        p1 = predictions["BIN001"]
        assert p1["state"] == "PREDICTED"
        assert p1["is_prediction"] is True
        assert p1["fill_rate_pp_per_hour"] == 20.0
        assert p1["remaining_capacity_percentage"] == 40.0
        assert p1["estimated_hours_to_full"] == 2.0
        assert p1["readings_used"] == 3
        assert p1["confidence"] == "low"
        assert p1["reason"] is None
        from datetime import datetime as dt
        full_at = dt.fromisoformat(p1["estimated_full_at"])
        expected = now + timedelta(hours=2)
        assert abs((full_at - expected).total_seconds()) < 120
        assert p1["location"] == "Zone A"

        p2 = predictions["BIN002"]
        assert p2["state"] == "ALREADY_FULL"
        assert p2["estimated_hours_to_full"] == 0.0
        assert p2["is_prediction"] is True

        p3 = predictions["BIN003"]
        assert p3["state"] == "NO_DATA"
        assert p3["estimated_hours_to_full"] is None
        assert p3["fill_rate_pp_per_hour"] is None

    def test_window_hours_limits_history(self, client, db_session):
        now = utc_now()
        self._seed(db_session, now)
        body = client.get("/api/analytics/predictions", params={"window_hours": 1}).json()
        p1 = next(row for row in body["predictions"] if row["bin_id"] == "BIN001")
        assert p1["state"] == "INSUFFICIENT_DATA"
        assert p1["estimated_hours_to_full"] is None
        # Two readings (-40 min, -10 min) are inside the 1-hour window: below the
        # minimum of 3 readings required for a fit.
        assert p1["readings_used"] == 2
        assert p1["fill_rate_pp_per_hour"] is None
        assert p1["reason"] == "insufficient_historical_data"

    def test_bin_filter_and_validation(self, client, db_session):
        now = utc_now()
        self._seed(db_session, now)
        body = client.get("/api/analytics/predictions", params={"bin_id": "BIN001"}).json()
        assert [row["bin_id"] for row in body["predictions"]] == ["BIN001"]
        assert client.get("/api/analytics/predictions", params={"bin_id": "NOPE999"}).status_code == 404
        assert client.get("/api/analytics/predictions", params={"window_hours": 0}).status_code == 422
        assert client.get("/api/analytics/predictions", params={"window_hours": 169}).status_code == 422
        assert client.get("/api/analytics/predictions", params={"window_hours": "x"}).status_code == 422

    def test_no_bins_returns_empty_prediction_list(self, client):
        body = client.get("/api/analytics/predictions").json()
        assert body["predictions"] == []
        assert body["method"] == "robust_linear_regression"
