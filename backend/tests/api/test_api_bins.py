"""API tests for bin registration, listing, detail and collections."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Alert, Bin, CollectionRecord
from app.services.ingestion import TelemetryIngestor
from tests.helpers import api_bin_payload, create_bin


def register_bin(client, bin_id: str = "BIN001", **overrides):
    return client.post("/api/bins", json=api_bin_payload(bin_id, **overrides))


def post_telemetry(bin_id: str, fill: float, *, timestamp: datetime | None = None, message_id: str | None = None):
    """Publish a valid measurement through the ingestion service (as MQTT would)."""
    depth = 30.0
    distance = round(depth * (1.0 - fill / 100.0), 2)
    payload = {
        "bin_id": bin_id,
        "distance_cm": distance,
        "sensor_status": "OK",
        "timestamp": (timestamp or datetime.now(UTC)).isoformat(),
    }
    if message_id:
        payload["message_id"] = message_id
    ingestor = TelemetryIngestor(SessionLocal, get_settings())
    return ingestor.ingest_data(json.dumps(payload))


class TestBinRegistration:
    def test_register_bin_returns_201_with_defaults(self, client):
        response = client.post(
            "/api/bins",
            json={
                "bin_id": "BIN100",
                "location": "Test Zone - Sample Location",
                "latitude": 12.9716,
                "longitude": 77.5946,
                "bin_depth_cm": 30.0,
            },
        )
        assert response.status_code == 201
        body = response.json()
        assert body["bin_id"] == "BIN100"
        assert body["sensor_min_cm"] == 2.0
        assert body["sensor_max_cm"] == 35.0  # depth + 5 cm margin
        assert body["is_simulated"] is True
        assert body["active_status"] is True
        assert body["current_status"] == "OFFLINE"
        assert body["current_sensor_status"] == "UNKNOWN"
        assert body["current_fill_percentage"] is None
        assert body["active_alert_count"] == 0
        assert body["installation_date"] == datetime.now(UTC).date().isoformat()

    def test_sensor_max_default_is_capped_at_400(self, client):
        payload = api_bin_payload("BINMAX", bin_depth_cm=400.0)
        del payload["sensor_max_cm"]
        response = client.post("/api/bins", json=payload)
        assert response.status_code == 201, response.text
        assert response.json()["sensor_max_cm"] == 400.0

    def test_explicit_fields_are_persisted(self, client):
        payload = api_bin_payload(
            "BINHARD1",
            location="  Hardware Bay 1  ",
            installation_date="2026-02-01",
            active_status=False,
            sensor_min_cm=3.0,
            sensor_max_cm=45.0,
            is_simulated=False,
        )
        response = client.post("/api/bins", json=payload)
        assert response.status_code == 201
        body = response.json()
        assert body["location"] == "Hardware Bay 1"
        assert body["installation_date"] == "2026-02-01"
        assert body["active_status"] is False
        assert body["sensor_min_cm"] == 3.0
        assert body["sensor_max_cm"] == 45.0
        assert body["is_simulated"] is False

    def test_duplicate_bin_id_returns_409(self, client):
        assert register_bin(client, "BIN001").status_code == 201
        duplicate = register_bin(client, "BIN001", location="Another Location")
        assert duplicate.status_code == 409
        assert "already registered" in duplicate.json()["detail"]

    @pytest.mark.parametrize(
        "overrides",
        [
            {"bin_id": "bad id"},
            {"bin_id": ""},
            {"bin_id": "x" * 33},
            {"bin_id": "BIN/001"},
            {"location": "a"},
            {"location": "   "},
            {"latitude": 90.01},
            {"latitude": -90.01},
            {"longitude": 180.01},
            {"longitude": -180.01},
            {"bin_depth_cm": 0},
            {"bin_depth_cm": -5},
            {"bin_depth_cm": 401},
            {"sensor_min_cm": -1},
            {"sensor_min_cm": 400},
            {"sensor_min_cm": 30, "sensor_max_cm": 30},
            {"sensor_min_cm": 20, "bin_depth_cm": 10},
            {"installation_date": "not-a-date"},
            {"unexpected_field": "value"},
            {"is_simulated": "maybe"},
        ],
    )
    def test_invalid_bin_payloads_return_422(self, client, overrides):
        payload = api_bin_payload("BINBAD1")
        payload.update(overrides)
        response = client.post("/api/bins", json=payload)
        assert response.status_code == 422, response.text

    def test_missing_required_fields_return_422(self, client):
        for field in ("bin_id", "location", "latitude", "longitude", "bin_depth_cm"):
            payload = api_bin_payload("BINMISS1")
            del payload[field]
            assert client.post("/api/bins", json=payload).status_code == 422

    def test_malformed_json_returns_422(self, client):
        response = client.post(
            "/api/bins", content=b"{not json", headers={"Content-Type": "application/json"}
        )
        assert response.status_code == 422

    def test_bad_coordinates_types_return_422(self, client):
        payload = api_bin_payload("BINBAD2")
        payload["latitude"] = "north"
        assert client.post("/api/bins", json=payload).status_code == 422
        payload = api_bin_payload("BINBAD3")
        payload["bin_depth_cm"] = None
        assert client.post("/api/bins", json=payload).status_code == 422


class TestBinListing:
    def _seed(self, db_session):
        create_bin(db_session, "BIN003", current_status="CRITICAL", current_fill_percentage=92.0, current_sensor_status="OK", is_simulated=True)
        create_bin(db_session, "BIN001", current_status="NORMAL", current_fill_percentage=20.0, current_sensor_status="OK", is_simulated=True)
        create_bin(db_session, "BIN002", current_status="OFFLINE", current_sensor_status="NO_DATA", is_simulated=False)
        create_bin(db_session, "BIN004", current_status="NORMAL", current_fill_percentage=5.0, current_sensor_status="OK", is_simulated=True, active_status=False)

    def test_list_returns_active_bins_sorted_with_counts(self, client, db_session):
        self._seed(db_session)
        response = client.get("/api/bins")
        assert response.status_code == 200
        body = response.json()
        assert [item["bin_id"] for item in body["items"]] == ["BIN001", "BIN002", "BIN003"]
        assert body["total"] == 3
        assert body["simulated"] == 2
        assert body["hardware"] == 1
        assert all(item["active_alert_count"] == 0 for item in body["items"])

    def test_list_includes_inactive_when_requested(self, client, db_session):
        self._seed(db_session)
        body = client.get("/api/bins", params={"include_inactive": "true"}).json()
        assert [item["bin_id"] for item in body["items"]] == ["BIN001", "BIN002", "BIN003", "BIN004"]
        assert body["total"] == 4

    def test_status_and_simulated_filters(self, client, db_session):
        self._seed(db_session)
        critical = client.get("/api/bins", params={"status": "CRITICAL"}).json()
        assert [item["bin_id"] for item in critical["items"]] == ["BIN003"]
        assert critical["simulated"] == 1 and critical["hardware"] == 0

        hardware = client.get("/api/bins", params={"simulated": "false"}).json()
        assert [item["bin_id"] for item in hardware["items"]] == ["BIN002"]

        empty = client.get("/api/bins", params={"status": "OFFLINE", "simulated": "true"}).json()
        assert empty == {"items": [], "total": 0, "simulated": 0, "hardware": 0}

        assert client.get("/api/bins", params={"status": "BOGUS"}).status_code == 422

    def test_active_alert_counts_are_aggregated_per_bin(self, client, db_session):
        create_bin(db_session, "BIN001", current_status="CRITICAL", current_fill_percentage=92.0)
        create_bin(db_session, "BIN002")
        now = datetime.now(UTC)
        db_session.add_all(
            [
                Alert(bin_id="BIN001", alert_type="MONITOR", message="old", resolved_at=now, created_at=now),
                Alert(bin_id="BIN001", alert_type="CRITICAL", message="active", created_at=now),
                Alert(bin_id="BIN001", alert_type="OFFLINE", message="active2", resolved_at=None, created_at=now),
                Alert(bin_id="BIN002", alert_type="SENSOR_ERROR", message="other", created_at=now),
            ]
        )
        db_session.commit()
        body = client.get("/api/bins").json()
        counts = {item["bin_id"]: item["active_alert_count"] for item in body["items"]}
        assert counts == {"BIN001": 2, "BIN002": 1}


class TestBinDetail:
    def test_detail_includes_latest_reading_and_active_alerts(self, client):
        assert register_bin(client).status_code == 201
        post_telemetry("BIN001", 55.0, message_id="d-1")

        response = client.get("/api/bins/BIN001")
        assert response.status_code == 200
        body = response.json()
        assert body["bin_id"] == "BIN001"
        assert body["current_status"] == "MONITOR"
        assert body["current_fill_percentage"] == pytest.approx(55.0, abs=0.2)
        assert body["active_alert_count"] == 1
        assert body["latest_reading"]["status"] == "MONITOR"
        assert body["latest_reading"]["fill_percentage"] == pytest.approx(55.0, abs=0.2)
        assert [alert["alert_type"] for alert in body["active_alerts"]] == ["MONITOR"]
        assert body["active_alerts"][0]["is_active"] is True

    def test_detail_for_new_bin_has_no_reading_or_alerts(self, client):
        register_bin(client)
        body = client.get("/api/bins/BIN001").json()
        assert body["latest_reading"] is None
        assert body["active_alerts"] == []
        assert body["active_alert_count"] == 0

    def test_unknown_bin_returns_404(self, client):
        response = client.get("/api/bins/NOPE999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"]

    def test_invalid_bin_id_returns_422(self, client):
        assert client.get("/api/bins/bad%20id").status_code == 422
        assert client.get("/api/bins/" + "X" * 33).status_code == 422


class TestCollections:
    def test_manual_collection_resets_alerts_but_not_measured_fill(self, client, db_session):
        register_bin(client)
        post_telemetry("BIN001", 92.0, message_id="c-1")
        detail = client.get("/api/bins/BIN001").json()
        assert detail["current_status"] == "CRITICAL"
        assert [alert["alert_type"] for alert in detail["active_alerts"]] == ["CRITICAL"]

        response = client.post(
            "/api/bins/BIN001/collections",
            json={"collected_by": "Truck 7", "notes": "Morning pick-up"},
        )
        assert response.status_code == 201
        record = response.json()
        assert record["bin_id"] == "BIN001"
        assert record["source"] == "manual"
        assert record["collected_by"] == "Truck 7"
        assert record["notes"] == "Morning pick-up"
        assert record["fill_before_percentage"] == pytest.approx(92.0, abs=0.2)
        assert record["fill_after_percentage"] == 0.0

        after = client.get("/api/bins/BIN001").json()
        assert after["active_alerts"] == []
        assert after["active_alert_count"] == 0
        # Measured state is not fabricated by a manual collection record.
        assert after["current_status"] == "CRITICAL"
        assert after["current_fill_percentage"] == pytest.approx(92.0, abs=0.2)

        alert_rows = db_session.scalars(select(Alert)).all()
        assert len(alert_rows) == 1 and alert_rows[0].resolved_at is not None

    def test_collection_with_explicit_values_and_past_timestamp(self, client, db_session):
        register_bin(client)
        past = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
        response = client.post(
            "/api/bins/BIN001/collections",
            json={
                "collected_at": past,
                "fill_before_percentage": 88.0,
                "fill_after_percentage": 2.5,
            },
        )
        assert response.status_code == 201
        record = response.json()
        assert record["fill_before_percentage"] == 88.0
        assert record["fill_after_percentage"] == 2.5
        assert datetime.fromisoformat(record["collected_at"]) == datetime.fromisoformat(past)

    def test_collection_for_unknown_bin_returns_404(self, client):
        response = client.post("/api/bins/GHOST01/collections", json={})
        assert response.status_code == 404

    def test_collection_in_future_is_rejected(self, client):
        register_bin(client)
        future = (datetime.now(UTC) + timedelta(minutes=10)).isoformat()
        response = client.post("/api/bins/BIN001/collections", json={"collected_at": future})
        assert response.status_code == 422
        assert "future" in response.json()["detail"]

    @pytest.mark.parametrize(
        "payload",
        [
            {"collected_at": "2026-12-17T10:00:00"},  # naive timestamp
            {"collected_at": "not-a-date"},
            {"fill_before_percentage": 101},
            {"fill_before_percentage": -1},
            {"fill_after_percentage": 150},
            {"collected_by": "x" * 101},
            {"notes": "x" * 501},
            {"unknown": True},
        ],
    )
    def test_invalid_collection_payloads_return_422(self, client, payload):
        register_bin(client)
        assert client.post("/api/bins/BIN001/collections", json=payload).status_code == 422

    def test_list_collections_sorted_newest_first_with_limit(self, client, db_session):
        register_bin(client)
        base = datetime.now(UTC) - timedelta(hours=5)
        for index in range(4):
            assert (
                client.post(
                    "/api/bins/BIN001/collections",
                    json={
                        "collected_at": (base + timedelta(hours=index)).isoformat(),
                        "notes": f"pickup-{index}",
                    },
                ).status_code
                == 201
            )
        response = client.get("/api/bins/BIN001/collections")
        assert response.status_code == 200
        items = response.json()
        assert [item["notes"] for item in items] == ["pickup-3", "pickup-2", "pickup-1", "pickup-0"]
        limited = client.get("/api/bins/BIN001/collections", params={"limit": 2}).json()
        assert [item["notes"] for item in limited] == ["pickup-3", "pickup-2"]
        assert client.get("/api/bins/BIN001/collections", params={"limit": 0}).status_code == 422
        assert client.get("/api/bins/BIN001/collections", params={"limit": 201}).status_code == 422
        assert client.get("/api/bins/NOPE999/collections").status_code == 404

    def test_collection_without_readings_leaves_fill_before_null(self, client, db_session):
        register_bin(client)
        response = client.post("/api/bins/BIN001/collections", json={})
        assert response.status_code == 201
        assert response.json()["fill_before_percentage"] is None
        with db_session:
            pass
        assert db_session.scalar(select(func.count(CollectionRecord.id))) == 1
