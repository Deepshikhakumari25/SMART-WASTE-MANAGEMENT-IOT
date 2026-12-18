"""API tests for paginated readings and alert listing/acknowledgement."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models import Alert
from app.utils.classification import SensorStatus
from tests.helpers import add_reading, create_bin

NOW = datetime.now(UTC).replace(microsecond=0)


def seed_readings(db_session):
    bin1 = create_bin(db_session, "BIN001")
    bin2 = create_bin(db_session, "BIN002")
    rows = []
    # BIN001: 6 valid readings over the last 3 hours plus one sensor error.
    for index in range(6):
        rows.append(
            add_reading(
                db_session,
                bin1,
                recorded_at=NOW - timedelta(minutes=30 * (6 - index)),
                fill_percentage=10.0 + index * 10.0,
                key_suffix=f"r1-{index}",
            )
        )
    rows.append(
        add_reading(
            db_session,
            bin1,
            recorded_at=NOW - timedelta(minutes=5),
            fill_percentage=0.0,
            sensor_status=SensorStatus.NO_ECHO,
            key_suffix="r1-err",
        )
    )
    rows.append(
        add_reading(
            db_session,
            bin2,
            recorded_at=NOW - timedelta(hours=26),
            fill_percentage=55.0,
            key_suffix="r2-0",
        )
    )
    return rows


class TestReadingsEndpoint:
    def test_default_pagination_is_newest_first(self, client, db_session):
        seed_readings(db_session)
        response = client.get("/api/readings")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 8
        assert body["page"] == 1
        assert body["page_size"] == 50
        assert body["pages"] == 1
        assert len(body["items"]) == 8
        timestamps = [item["recorded_at"] for item in body["items"]]
        assert timestamps == sorted(timestamps, reverse=True)
        # The error reading has null measurements and OFFLINE status.
        error = next(item for item in body["items"] if item["sensor_status"] == "NO_ECHO")
        assert error["distance_cm"] is None and error["fill_percentage"] is None
        assert error["status"] == "OFFLINE"

    def test_page_and_page_size_slicing(self, client, db_session):
        seed_readings(db_session)
        first = client.get("/api/readings", params={"page": 1, "page_size": 3}).json()
        second = client.get("/api/readings", params={"page": 2, "page_size": 3}).json()
        third = client.get("/api/readings", params={"page": 3, "page_size": 3}).json()
        fourth = client.get("/api/readings", params={"page": 4, "page_size": 3}).json()
        assert first["pages"] == 3 and second["pages"] == 3 and third["pages"] == 3
        assert len(first["items"]) == 3 and len(second["items"]) == 3 and len(third["items"]) == 2
        assert fourth["items"] == [] and fourth["total"] == 8 and fourth["pages"] == 3

        seen = [
            item["id"]
            for page in (first, second, third)
            for item in page["items"]
        ]
        assert len(seen) == len(set(seen)) == 8

    def test_filter_by_bin_id(self, client, db_session):
        seed_readings(db_session)
        body = client.get("/api/readings", params={"bin_id": "BIN002"}).json()
        assert body["total"] == 1
        assert body["items"][0]["bin_id"] == "BIN002"
        assert body["items"][0]["fill_percentage"] == 55.0
        assert client.get("/api/readings", params={"bin_id": "GHOST01"}).status_code == 404

    def test_filter_valid_only_and_sensor_status(self, client, db_session):
        seed_readings(db_session)
        valid = client.get("/api/readings", params={"valid_only": "true"}).json()
        assert valid["total"] == 7
        assert all(item["sensor_status"] == "OK" and item["fill_percentage"] is not None for item in valid["items"])

        errors = client.get("/api/readings", params={"sensor_status": "NO_ECHO"}).json()
        assert errors["total"] == 1
        assert errors["items"][0]["sensor_status"] == "NO_ECHO"

        none_ok = client.get("/api/readings", params={"valid_only": "true", "sensor_status": "NO_ECHO"}).json()
        assert none_ok["total"] == 0 and none_ok["pages"] == 0

    def test_filter_time_range(self, client, db_session):
        seed_readings(db_session)
        start = (NOW - timedelta(hours=2)).isoformat()
        end = (NOW - timedelta(hours=1)).isoformat()
        body = client.get("/api/readings", params={"from": start, "to": end}).json()
        # BIN001 readings at -120, -90, -60 minutes fall inside the range.
        assert body["total"] == 3
        for item in body["items"]:
            recorded = datetime.fromisoformat(item["recorded_at"])
            assert datetime.fromisoformat(start) <= recorded <= datetime.fromisoformat(end)

        future = (NOW + timedelta(days=1)).isoformat()
        assert client.get("/api/readings", params={"from": future}).json()["total"] == 0

    def test_timezone_offsets_are_converted(self, client, db_session):
        seed_readings(db_session)
        start = (NOW - timedelta(hours=2)).isoformat().replace("+00:00", "Z")
        body_z = client.get("/api/readings", params={"from": start}).json()
        assert body_z["total"] == 5  # readings at -120, -90, -60, -30, -5 (less than -26h one)
        # Same instant expressed in +05:30.
        ist = timezone(timedelta(hours=5, minutes=30))
        start_ist = (NOW - timedelta(hours=2)).astimezone(ist).isoformat()
        body_offset = client.get("/api/readings", params={"from": start_ist}).json()
        assert body_offset["total"] == body_z["total"]

    @pytest.mark.parametrize(
        "params",
        [
            {"page": 0},
            {"page": -1},
            {"page": "abc"},
            {"page_size": 0},
            {"page_size": 201},
            {"from": "not-a-date"},
            {"to": "2026-12-17T10:00:00"},  # naive
            {"from": "2026-12-17T10:00:00"},  # naive
            {"bin_id": ""},
            {"sensor_status": "BOGUS"},
        ],
    )
    def test_invalid_query_parameters_return_422(self, client, params):
        assert client.get("/api/readings", params=params).status_code == 422

    def test_from_after_to_returns_422(self, client):
        response = client.get(
            "/api/readings",
            params={
                "from": (NOW - timedelta(hours=1)).isoformat(),
                "to": (NOW - timedelta(hours=2)).isoformat(),
            },
        )
        assert response.status_code == 422
        assert "'from'" in response.json()["detail"]

    def test_equal_from_and_to_is_allowed(self, client, db_session):
        seed_readings(db_session)
        stamp = (NOW - timedelta(hours=1)).isoformat()
        response = client.get("/api/readings", params={"from": stamp, "to": stamp})
        assert response.status_code == 200
        assert response.json()["total"] == 1


def seed_alerts(db_session) -> list[Alert]:
    create_bin(db_session, "BIN001")
    create_bin(db_session, "BIN002")
    rows = [
        Alert(
            bin_id="BIN001", alert_type="MONITOR", fill_percentage=55.0, message="m1",
            acknowledged=False, created_at=NOW - timedelta(hours=5),
            resolved_at=NOW - timedelta(hours=4),
        ),
        Alert(
            bin_id="BIN001", alert_type="ALMOST_FULL", fill_percentage=82.0, message="m2",
            acknowledged=True, acknowledged_at=NOW - timedelta(hours=3, minutes=30),
            created_at=NOW - timedelta(hours=3), resolved_at=NOW - timedelta(hours=2),
        ),
        Alert(
            bin_id="BIN001", alert_type="CRITICAL", fill_percentage=93.0, message="m3",
            acknowledged=False, created_at=NOW - timedelta(hours=1),
        ),
        Alert(
            bin_id="BIN002", alert_type="OFFLINE", fill_percentage=None, message="m4",
            acknowledged=False, created_at=NOW - timedelta(minutes=30),
        ),
        Alert(
            bin_id="BIN002", alert_type="SENSOR_ERROR", fill_percentage=None, message="m5",
            acknowledged=True, acknowledged_at=NOW - timedelta(minutes=20),
            created_at=NOW - timedelta(minutes=25),
        ),
    ]
    db_session.add_all(rows)
    db_session.commit()
    return rows


class TestAlertsEndpoint:
    def test_list_all_alerts_newest_first_with_active_count(self, client, db_session):
        seed_alerts(db_session)
        response = client.get("/api/alerts")
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == 5
        assert body["active_count"] == 3
        assert body["pages"] == 1
        assert [item["message"] for item in body["items"]] == ["m5", "m4", "m3", "m2", "m1"]
        assert body["items"][0]["is_active"] is True
        assert "resolved_at" in body["items"][0]

    def test_status_filters(self, client, db_session):
        seed_alerts(db_session)
        active = client.get("/api/alerts", params={"status": "active"}).json()
        assert active["total"] == 3 and active["active_count"] == 3
        assert all(item["is_active"] is True and item["resolved_at"] is None for item in active["items"])

        resolved = client.get("/api/alerts", params={"status": "resolved"}).json()
        assert resolved["total"] == 2 and resolved["active_count"] == 3
        assert all(item["is_active"] is False for item in resolved["items"])

        all_items = client.get("/api/alerts", params={"status": "all"}).json()
        assert all_items["total"] == 5

        assert client.get("/api/alerts", params={"status": "open"}).status_code == 422

    def test_bin_acknowledged_and_type_filters(self, client, db_session):
        seed_alerts(db_session)
        by_bin = client.get("/api/alerts", params={"bin_id": "BIN001"}).json()
        assert by_bin["total"] == 3 and by_bin["active_count"] == 1

        unack = client.get("/api/alerts", params={"acknowledged": "false"}).json()
        assert unack["total"] == 3
        ack = client.get("/api/alerts", params={"acknowledged": "true"}).json()
        assert ack["total"] == 2

        critical = client.get("/api/alerts", params={"alert_type": "CRITICAL"}).json()
        assert critical["total"] == 1 and critical["items"][0]["alert_type"] == "CRITICAL"
        assert client.get("/api/alerts", params={"alert_type": "NORMAL"}).status_code == 422

    def test_pagination(self, client, db_session):
        seed_alerts(db_session)
        page1 = client.get("/api/alerts", params={"page": 1, "page_size": 2}).json()
        page3 = client.get("/api/alerts", params={"page": 3, "page_size": 2}).json()
        assert page1["pages"] == 3 and len(page1["items"]) == 2
        assert page3["pages"] == 3 and len(page3["items"]) == 1
        assert page3["items"][0]["message"] == "m1"
        assert page3["active_count"] == 3
        empty = client.get("/api/alerts", params={"page": 9, "page_size": 2}).json()
        assert empty["items"] == [] and empty["total"] == 5 and empty["pages"] == 3
        assert client.get("/api/alerts", params={"page": 0}).status_code == 422
        assert client.get("/api/alerts", params={"page_size": 201}).status_code == 422

    def test_acknowledge_is_idempotent(self, client, db_session):
        seed_alerts(db_session)
        critical_id = db_session.scalar(select(Alert.id).where(Alert.message == "m3"))
        first = client.post(f"/api/alerts/{critical_id}/acknowledge")
        assert first.status_code == 200
        body = first.json()
        assert body["acknowledged"] is True
        assert body["acknowledged_at"] is not None
        assert body["resolved_at"] is None
        first_time = body["acknowledged_at"]

        second = client.post(f"/api/alerts/{critical_id}/acknowledge")
        assert second.status_code == 200
        assert second.json()["acknowledged_at"] == first_time
        # Acknowledging does not resolve or hide the active alert.
        active = client.get("/api/alerts", params={"status": "active"}).json()
        assert active["total"] == 3

    def test_acknowledge_unknown_alert_returns_404(self, client):
        response = client.post("/api/alerts/999999/acknowledge")
        assert response.status_code == 404
        assert client.post("/api/alerts/not-an-int/acknowledge").status_code == 422

    def test_acknowledging_resolved_alert_still_works(self, client, db_session):
        seed_alerts(db_session)
        resolved_id = db_session.scalar(select(Alert.id).where(Alert.message == "m1"))
        response = client.post(f"/api/alerts/{resolved_id}/acknowledge")
        assert response.status_code == 200
        body = response.json()
        assert body["acknowledged"] is True
        assert body["is_active"] is False
