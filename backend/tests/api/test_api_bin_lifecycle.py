"""Bin lifecycle API tests: filtering, updates, activation and safe deletion."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Alert, Bin
from tests.helpers import add_reading, api_bin_payload


def register(client, bin_id: str = "BIN001", **overrides):
    response = client.post("/api/bins", json=api_bin_payload(bin_id, **overrides))
    assert response.status_code == 201, response.text
    return response.json()


def bin_row(bin_id: str) -> Bin:
    with SessionLocal() as session:
        row = session.scalar(select(Bin).where(Bin.bin_id == bin_id))
        assert row is not None
        return row


def set_state(bin_id: str, status: str, fill: float | None) -> None:
    with SessionLocal() as session:
        row = session.scalar(select(Bin).where(Bin.bin_id == bin_id))
        assert row is not None
        row.current_status = status
        row.current_fill_percentage = fill
        session.commit()


def add_reading_for(bin_id: str, fill: float = 40.0) -> None:
    with SessionLocal() as session:
        row = session.scalar(select(Bin).where(Bin.bin_id == bin_id))
        assert row is not None
        add_reading(session, row, recorded_at=datetime.now(UTC), fill_percentage=fill)


def add_alert_for(bin_id: str) -> None:
    with SessionLocal() as session:
        session.add(
            Alert(
                bin_id=bin_id,
                alert_type="MONITOR",
                fill_percentage=55.0,
                message="lifecycle test alert",
            )
        )
        session.commit()


class TestBinListing:
    def test_default_list_excludes_inactive(self, client):
        register(client, "BIN001")
        register(client, "BIN002", active_status=False)

        body = client.get("/api/bins").json()
        assert [row["bin_id"] for row in body["items"]] == ["BIN001"]
        assert body["total"] == 1
        assert body["simulated"] == 1

        with_inactive = client.get("/api/bins", params={"include_inactive": True}).json()
        assert [row["bin_id"] for row in with_inactive["items"]] == ["BIN001", "BIN002"]

    def test_status_and_source_filters(self, client):
        register(client, "BIN001", is_simulated=True)
        register(client, "BIN002", is_simulated=False)
        set_state("BIN001", "CRITICAL", 95.0)
        set_state("BIN002", "NORMAL", 10.0)

        critical = client.get("/api/bins", params={"status": "CRITICAL"}).json()
        assert [row["bin_id"] for row in critical["items"]] == ["BIN001"]
        hardware = client.get("/api/bins", params={"simulated": False}).json()
        assert [row["bin_id"] for row in hardware["items"]] == ["BIN002"]
        simulated = client.get("/api/bins", params={"simulated": True}).json()
        assert [row["bin_id"] for row in simulated["items"]] == ["BIN001"]

    def test_search_matches_id_and_location_case_insensitively(self, client):
        register(client, "BIN001", location="Central Market")
        register(client, "BIN002", location="City Library")

        assert [
            row["bin_id"]
            for row in client.get("/api/bins", params={"search": "central"}).json()["items"]
        ] == ["BIN001"]
        assert [
            row["bin_id"]
            for row in client.get("/api/bins", params={"search": "bin002"}).json()["items"]
        ] == ["BIN002"]
        assert client.get("/api/bins", params={"search": "nothing"}).json()["total"] == 0

    def test_search_wildcards_are_literal(self, client):
        register(client, "BIN001", location="Plain zone")
        register(client, "BIN002", location="100% full zone")
        matches = client.get("/api/bins", params={"search": "%"}).json()["items"]
        assert [row["bin_id"] for row in matches] == ["BIN002"]
        assert client.get("/api/bins", params={"search": "_"}).json()["total"] == 0

    def test_search_with_no_match_returns_empty_envelope(self, client):
        register(client, "BIN001")
        body = client.get("/api/bins", params={"search": "zzz"}).json()
        assert body["items"] == []
        assert body["total"] == 0


class TestBinDetail:
    def test_detail_of_inactive_bin_remains_available(self, client):
        register(client, "BIN001", active_status=False)
        response = client.get("/api/bins/BIN001")
        assert response.status_code == 200
        body = response.json()
        assert body["active_status"] is False
        assert body["latest_reading"] is None
        assert body["active_alerts"] == []

    def test_unknown_bin_detail_is_404(self, client):
        response = client.get("/api/bins/NOPE")
        assert response.status_code == 404
        assert response.json()["detail"] == "Bin 'NOPE' not found"


class TestBinUpdates:
    def test_update_metadata(self, client):
        register(client, "BIN001")
        response = client.patch(
            "/api/bins/BIN001",
            json={
                "location": "  New placement  ",
                "latitude": 10.5,
                "longitude": 20.25,
                "bin_depth_cm": 50.0,
                "sensor_min_cm": 3.0,
                "sensor_max_cm": 55.0,
                "installation_date": "2026-02-01",
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["location"] == "New placement"
        assert body["latitude"] == 10.5
        assert body["longitude"] == 20.25
        assert body["bin_depth_cm"] == 50.0
        assert body["sensor_min_cm"] == 3.0
        assert body["sensor_max_cm"] == 55.0
        assert body["installation_date"] == "2026-02-01"
        assert client.get("/api/bins/BIN001").json()["location"] == "New placement"

    def test_partial_update_merges_existing_geometry(self, client):
        register(client, "BIN001")  # depth 30, sensor 2-35
        assert client.patch("/api/bins/BIN001", json={"bin_depth_cm": 32.0}).status_code == 200
        conflict = client.patch("/api/bins/BIN001", json={"sensor_min_cm": 33.0})
        assert conflict.status_code == 422
        assert "less than bin_depth_cm" in conflict.json()["detail"]
        too_shallow = client.patch("/api/bins/BIN001", json={"bin_depth_cm": 1.5})
        assert too_shallow.status_code == 422

    @pytest.mark.parametrize(
        "payload",
        [
            {"latitude": 91},
            {"latitude": -91},
            {"longitude": 181},
            {"bin_depth_cm": 0},
            {"bin_depth_cm": 401},
            {"sensor_min_cm": -1},
            {"sensor_max_cm": -5},
            {"sensor_max_cm": 2.0},
            {"location": " x "},
        ],
    )
    def test_invalid_values_are_rejected(self, client, payload):
        register(client, "BIN001")
        response = client.patch("/api/bins/BIN001", json=payload)
        assert response.status_code == 422

    def test_identity_is_immutable(self, client):
        register(client, "BIN001")
        response = client.patch("/api/bins/BIN001", json={"bin_id": "BIN009"})
        assert response.status_code == 422
        assert client.get("/api/bins/BIN009").status_code == 404

    def test_empty_or_null_update_is_a_noop(self, client):
        register(client, "BIN001")
        for payload in ({}, {"location": None, "active_status": None}):
            response = client.patch("/api/bins/BIN001", json=payload)
            assert response.status_code == 200
            assert response.json()["location"] == "Simulation Zone - Sample Location BIN001 (simulated)"

    def test_unknown_bin_update_is_404(self, client):
        response = client.patch("/api/bins/NOPE", json={"location": "Somewhere else"})
        assert response.status_code == 404

    def test_metrics_are_not_rewritten_by_geometry_changes(self, client):
        register(client, "BIN001")
        # A fresh reading then a geometry change must not rewrite history.
        add_reading_for("BIN001", fill=40.0)
        client.patch("/api/bins/BIN001", json={"bin_depth_cm": 60.0, "sensor_max_cm": 65.0})
        readings = client.get("/api/readings", params={"bin_id": "BIN001"}).json()
        assert readings["total"] == 1
        assert readings["items"][0]["fill_percentage"] == 40.0


class TestActivation:
    def test_deactivate_and_reactivate(self, client):
        register(client, "BIN001")
        off = client.patch("/api/bins/BIN001", json={"active_status": False}).json()
        assert off["active_status"] is False
        assert client.get("/api/bins").json()["total"] == 0
        assert client.get("/api/bins", params={"include_inactive": True}).json()["total"] == 1

        on = client.patch("/api/bins/BIN001", json={"active_status": True}).json()
        assert on["active_status"] is True
        assert client.get("/api/bins").json()["total"] == 1

    def test_inactive_bin_is_excluded_from_new_routes_by_default(self, client):
        register(client, "BIN001")
        register(client, "BIN002", active_status=False)
        route = client.post("/api/collection-routes", json={"name": "Test route"})
        assert route.status_code == 201, route.text
        assert [stop["bin_id"] for stop in route.json()["stops"]] == ["BIN001"]

        explicit = client.post(
            "/api/collection-routes", json={"name": "Explicit route", "bin_ids": ["BIN002"]}
        )
        assert explicit.status_code == 404
        assert "BIN002" in explicit.json()["detail"]

    def test_deactivation_preserves_history(self, client):
        register(client, "BIN001")
        add_reading_for("BIN001")
        add_alert_for("BIN001")
        collection = client.post("/api/bins/BIN001/collections", json={})
        assert collection.status_code == 201
        route = client.post("/api/collection-routes", json={"name": "Route with BIN001"}).json()

        assert client.patch("/api/bins/BIN001", json={"active_status": False}).status_code == 200

        readings = client.get("/api/readings", params={"bin_id": "BIN001"}).json()
        assert readings["total"] == 1
        alerts = client.get("/api/alerts", params={"bin_id": "BIN001"}).json()
        assert alerts["total"] == 1
        collections = client.get("/api/bins/BIN001/collections").json()
        assert len(collections) == 1
        route_detail = client.get(f"/api/collection-routes/{route['id']}").json()
        assert route_detail["stops"][0]["bin_id"] == "BIN001"


class TestDeletionPolicy:
    def test_unreferenced_bin_can_be_deleted(self, client):
        register(client, "BIN001")
        response = client.delete("/api/bins/BIN001")
        assert response.status_code == 204
        assert response.content == b""
        assert client.get("/api/bins/BIN001").status_code == 404

    def test_bin_with_readings_cannot_be_deleted(self, client):
        register(client, "BIN001")
        add_reading_for("BIN001")
        response = client.delete("/api/bins/BIN001")
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "1 reading" in detail
        assert "Deactivate it instead" in detail
        assert client.get("/api/bins/BIN001").status_code == 200
        assert client.get("/api/readings", params={"bin_id": "BIN001"}).json()["total"] == 1

    def test_bin_with_alerts_or_collections_cannot_be_deleted(self, client):
        register(client, "BIN001")
        add_alert_for("BIN001")
        client.post("/api/bins/BIN001/collections", json={})
        response = client.delete("/api/bins/BIN001")
        assert response.status_code == 409
        detail = response.json()["detail"]
        assert "1 alert" in detail
        assert "1 collection record" in detail

    def test_bin_with_route_stop_cannot_be_deleted(self, client):
        register(client, "BIN001")
        route = client.post("/api/collection-routes", json={"name": "Route"}).json()
        response = client.delete("/api/bins/BIN001")
        assert response.status_code == 409
        assert "1 route stop" in response.json()["detail"]
        assert client.get(f"/api/collection-routes/{route['id']}").status_code == 200

    def test_unknown_bin_delete_is_404(self, client):
        assert client.delete("/api/bins/NOPE").status_code == 404

    def test_deactivated_bin_with_history_still_cannot_be_deleted(self, client):
        register(client, "BIN001")
        add_reading_for("BIN001")
        client.patch("/api/bins/BIN001", json={"active_status": False})
        response = client.delete("/api/bins/BIN001")
        assert response.status_code == 409
        assert client.get("/api/bins/BIN001").status_code == 200


class TestPhaseOneCompatibility:
    def test_updated_coordinates_affect_new_routes_only(self, client):
        register(client, "BIN001", latitude=0.0, longitude=0.0)
        register(client, "BIN002", latitude=0.0, longitude=0.05)
        route = client.post("/api/collection-routes", json={"name": "Before"}).json()
        original_total = route["total_distance_km"]
        assert original_total > 0

        updated = client.patch("/api/bins/BIN002", json={"longitude": 0.1})
        assert updated.status_code == 200

        existing = client.get(f"/api/collection-routes/{route['id']}").json()
        assert existing["total_distance_km"] == original_total
        # The stop row shows the current registry data for the bin.
        moved_stop = next(stop for stop in existing["stops"] if stop["bin_id"] == "BIN002")
        assert moved_stop["longitude"] == 0.1

        new_route = client.post("/api/collection-routes", json={"name": "After"}).json()
        assert new_route["total_distance_km"] > original_total

    def test_collecting_still_works_after_location_update(self, client):
        register(client, "BIN001", longitude=0.01)
        route = client.post("/api/collection-routes", json={"name": "Route"}).json()
        client.patch("/api/bins/BIN001", json={"location": "Moved location"})
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"})
        stop_id = route["stops"][0]["id"]
        response = client.post(
            f"/api/collection-routes/{route['id']}/stops/{stop_id}/collect", json={}
        )
        assert response.status_code == 200, response.text
        assert response.json()["status"] == "COLLECTED"
