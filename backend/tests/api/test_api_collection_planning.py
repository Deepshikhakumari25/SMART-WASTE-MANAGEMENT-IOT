"""API tests for collection planning: vehicles, crews, schedules and routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.database import SessionLocal
from app.models import Alert, Bin
from app.utils.classification import classify_fill
from tests.helpers import api_bin_payload


def register_bin(
    client,
    bin_id: str,
    *,
    latitude: float = 0.0,
    longitude: float = 0.0,
    fill: float | None = None,
    active: bool = True,
):
    response = client.post(
        "/api/bins",
        json=api_bin_payload(
            bin_id, latitude=latitude, longitude=longitude, active_status=active
        ),
    )
    assert response.status_code == 201, response.text
    if fill is not None:
        with SessionLocal() as session:
            row = session.scalar(select(Bin).where(Bin.bin_id == bin_id))
            assert row is not None
            row.current_fill_percentage = fill
            row.current_status = classify_fill(fill).value
            row.current_sensor_status = "OK"
            session.commit()
    return response.json()


def create_vehicle(client, code: str = "TRUCK-1", **overrides):
    payload = {"vehicle_code": code, "name": f"Collection truck {code}"}
    payload.update(overrides)
    response = client.post("/api/vehicles", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def create_crew(client, code: str = "CREW-1", **overrides):
    payload = {"crew_code": code, "name": f"Crew {code}", "lead_name": "A. Kumar"}
    payload.update(overrides)
    response = client.post("/api/crews", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


def create_route(client, name: str = "Morning route", **overrides):
    payload = {"name": name}
    payload.update(overrides)
    return client.post("/api/collection-routes", json=payload)


def add_active_alert(bin_id: str, alert_type: str = "CRITICAL") -> None:
    with SessionLocal() as session:
        session.add(
            Alert(
                bin_id=bin_id,
                alert_type=alert_type,
                fill_percentage=95.0,
                message="test alert",
            )
        )
        session.commit()


class TestVehicles:
    def test_create_and_list(self, client):
        created = create_vehicle(client, depot_latitude=12.97, depot_longitude=77.59)
        assert created["vehicle_code"] == "TRUCK-1"
        assert created["status"] == "AVAILABLE"
        assert created["depot_latitude"] == 12.97

        listed = client.get("/api/vehicles").json()
        assert [row["vehicle_code"] for row in listed] == ["TRUCK-1"]
        assert client.get("/api/vehicles?status=IN_USE").json() == []

    def test_duplicate_code_conflicts(self, client):
        create_vehicle(client)
        response = client.post(
            "/api/vehicles", json={"vehicle_code": "TRUCK-1", "name": "Duplicate truck"}
        )
        assert response.status_code == 409
        assert "already exists" in response.json()["detail"]

    def test_update_status_and_depot(self, client):
        vehicle = create_vehicle(client)
        response = client.patch(
            f"/api/vehicles/{vehicle['id']}",
            json={"status": "MAINTENANCE", "depot_latitude": 1.0, "depot_longitude": 2.0},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "MAINTENANCE"
        assert (body["depot_latitude"], body["depot_longitude"]) == (1.0, 2.0)

    def test_depot_pair_is_required_on_create_and_update(self, client):
        response = client.post(
            "/api/vehicles",
            json={"vehicle_code": "TRUCK-9", "name": "Bad depot", "depot_latitude": 1.0},
        )
        assert response.status_code == 422
        vehicle = create_vehicle(client)
        response = client.patch(f"/api/vehicles/{vehicle['id']}", json={"depot_longitude": 2.0})
        assert response.status_code == 422

    def test_unknown_vehicle_returns_404(self, client):
        response = client.patch("/api/vehicles/999", json={"name": "Ghost truck"})
        assert response.status_code == 404
        assert response.json()["detail"] == "Vehicle 999 not found"


class TestCrews:
    def test_create_list_and_update(self, client):
        crew = create_crew(client)
        assert crew["active"] is True
        listed = client.get("/api/crews?active=true").json()
        assert [row["crew_code"] for row in listed] == ["CREW-1"]
        response = client.patch(f"/api/crews/{crew['id']}", json={"active": False})
        assert response.status_code == 200
        assert response.json()["active"] is False
        assert client.get("/api/crews?active=true").json() == []

    def test_duplicate_code_conflicts(self, client):
        create_crew(client)
        response = client.post("/api/crews", json={"crew_code": "CREW-1", "name": "Duplicate"})
        assert response.status_code == 409


class TestSchedules:
    def test_create_list_and_deactivate(self, client):
        response = client.post(
            "/api/collection-schedules",
            json={
                "name": "Monday morning",
                "day_of_week": 0,
                "departure_time": "07:30:00",
            },
        )
        assert response.status_code == 201, response.text
        schedule = response.json()
        assert schedule["day_of_week"] == 0
        assert client.get("/api/collection-schedules").json()[0]["name"] == "Monday morning"

        patched = client.patch(
            f"/api/collection-schedules/{schedule['id']}", json={"active": False}
        )
        assert patched.status_code == 200
        assert patched.json()["active"] is False

    def test_invalid_day_is_rejected(self, client):
        response = client.post(
            "/api/collection-schedules",
            json={"name": "Bad day", "day_of_week": 7, "departure_time": "07:30:00"},
        )
        assert response.status_code == 422

    def test_unknown_vehicle_is_rejected(self, client):
        response = client.post(
            "/api/collection-schedules",
            json={
                "name": "Ghost truck",
                "day_of_week": 1,
                "departure_time": "08:00:00",
                "vehicle_id": 999,
            },
        )
        assert response.status_code == 404

    def test_schedule_materialises_a_route(self, client):
        register_bin(client, "BIN001", longitude=0.01)
        register_bin(client, "BIN002", longitude=0.02)
        schedule = client.post(
            "/api/collection-schedules",
            json={"name": "Weekly run", "day_of_week": 2, "departure_time": "06:00:00"},
        ).json()

        response = client.post(f"/api/collection-schedules/{schedule['id']}/routes")
        assert response.status_code == 201, response.text
        route = response.json()
        assert route["schedule_id"] == schedule["id"]
        assert route["stop_count"] == 2
        scheduled = datetime.fromisoformat(route["scheduled_for"].replace("Z", "+00:00"))
        assert scheduled.weekday() == 2
        assert scheduled > datetime.now(UTC)


class TestRouteCreation:
    def _line_bins(self, client):
        # Registered out of geometric order on purpose.
        register_bin(client, "BIN001", longitude=0.04)
        register_bin(client, "BIN002", longitude=0.02)
        register_bin(client, "BIN003", longitude=0.01)
        register_bin(client, "BIN004", longitude=0.03)

    def test_optimized_route_orders_stops_and_estimates_distance(self, client):
        self._line_bins(client)
        vehicle = create_vehicle(client, depot_latitude=0.0, depot_longitude=0.0)
        response = create_route(client, vehicle_id=vehicle["id"])
        assert response.status_code == 201, response.text
        route = response.json()

        assert route["route_code"] == "RT-00001"
        assert route["distance_method"] == "haversine"
        assert route["optimization_method"] == "nearest_neighbor_2opt"
        assert route["stop_count"] == 4
        assert [stop["sequence"] for stop in route["stops"]] == [1, 2, 3, 4]
        assert [stop["bin_id"] for stop in route["stops"]] == [
            "BIN003",
            "BIN002",
            "BIN004",
            "BIN001",
        ]
        legs = [stop["leg_distance_km"] for stop in route["stops"]]
        assert legs[0] > 0  # first leg starts at the vehicle depot
        assert route["total_distance_km"] == pytest.approx(sum(legs), abs=1e-2)
        assert route["estimated_duration_minutes"] >= 4 * 5
        for stop in route["stops"]:
            assert 0 <= stop["priority_score"] <= 100
            assert stop["priority_band"] in {"URGENT", "HIGH", "MEDIUM", "LOW"}
            assert stop["status"] == "PENDING"
            assert stop["latitude"] == 0.0

    def test_without_vehicle_first_leg_is_zero(self, client):
        self._line_bins(client)
        route = create_route(client).json()
        assert route["stops"][0]["leg_distance_km"] == 0.0

    def test_explicit_start_overrides_vehicle_depot(self, client):
        register_bin(client, "BIN001", latitude=0.0, longitude=1.0)
        vehicle = create_vehicle(client, depot_latitude=50.0, depot_longitude=50.0)
        route = create_route(
            client,
            vehicle_id=vehicle["id"],
            start_latitude=0.0,
            start_longitude=0.0,
        ).json()
        # ~111.19 km from (0,0) to (0,1); the far-away depot must not be used.
        assert route["stops"][0]["leg_distance_km"] == pytest.approx(111.195, abs=0.1)

    def test_bin_subset_and_unknown_bin(self, client):
        self._line_bins(client)
        route = create_route(client, bin_ids=["BIN001", "BIN003"]).json()
        assert {stop["bin_id"] for stop in route["stops"]} == {"BIN001", "BIN003"}
        assert route["stop_count"] == 2
        missing = create_route(client, bin_ids=["BIN001", "NOPE"])
        assert missing.status_code == 404
        assert "NOPE" in missing.json()["detail"]

    def test_empty_and_duplicate_bin_ids_are_rejected(self, client):
        self._line_bins(client)
        assert create_route(client, bin_ids=[]).status_code == 422
        assert create_route(client, bin_ids=["BIN001", "BIN001"]).status_code == 422

    def test_inactive_bins_are_not_planned(self, client):
        register_bin(client, "BIN001", longitude=0.01)
        register_bin(client, "BIN002", longitude=0.02, active=False)
        route = create_route(client).json()
        assert [stop["bin_id"] for stop in route["stops"]] == ["BIN001"]
        requested = create_route(client, bin_ids=["BIN002"])
        assert requested.status_code == 404

    def test_no_active_bins_is_rejected(self, client):
        response = create_route(client)
        assert response.status_code == 422
        assert "No active bins" in response.json()["detail"]

    def test_manual_order_sorts_by_priority(self, client):
        register_bin(client, "BIN001", longitude=0.01, fill=10.0)
        register_bin(client, "BIN002", longitude=0.02, fill=95.0)
        route = create_route(client, optimize=False).json()
        assert route["optimization_method"] == "manual_priority_order"
        assert [stop["bin_id"] for stop in route["stops"]] == ["BIN002", "BIN001"]
        assert route["stops"][0]["priority_score"] > route["stops"][1]["priority_score"]

    def test_priority_includes_alerts_and_collections(self, client):
        register_bin(client, "BIN001", fill=60.0)
        add_active_alert("BIN001", "MONITOR")
        route = create_route(client).json()
        # 60 * 0.5 + MONITOR 20 + 1 alert * 2 = 52
        assert route["stops"][0]["priority_score"] == pytest.approx(52.0)

    def test_naive_query_datetime_is_rejected(self, client):
        response = client.get("/api/collection-routes?scheduled_from=2026-01-01T00:00:00")
        assert response.status_code == 422
        assert "timezone offset" in response.json()["detail"]

    def test_name_validation(self, client):
        assert create_route(client, name="x").status_code == 422


class TestRouteLifecycle:
    def _planned_route(self, client, bins: int = 2):
        for index in range(1, bins + 1):
            register_bin(client, f"BIN00{index}", longitude=0.01 * index, fill=90.0)
        vehicle = create_vehicle(client)
        crew = create_crew(client)
        route = create_route(
            client, vehicle_id=vehicle["id"], crew_id=crew["id"]
        ).json()
        return route, vehicle

    def test_start_sets_timestamp_and_vehicle_in_use(self, client):
        route, vehicle = self._planned_route(client)
        response = client.patch(
            f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["started_at"] is not None
        assert client.get(f"/api/vehicles").json()[0]["status"] == "IN_USE"

    def test_collect_stop_records_collection_and_resolves_alerts(self, client):
        route, _ = self._planned_route(client, bins=1)
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"})
        add_active_alert("BIN001", "CRITICAL")
        stop = route["stops"][0]

        response = client.post(
            f"/api/collection-routes/{route['id']}/stops/{stop['id']}/collect",
            json={"collected_by": "Operator A", "notes": "Emptied"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "COLLECTED"
        assert body["collected_at"] is not None
        assert body["collection_record_id"] is not None

        collections = client.get("/api/bins/BIN001/collections").json()
        assert len(collections) == 1
        assert collections[0]["source"] == "manual"
        assert collections[0]["collected_by"] == "Operator A"
        assert collections[0]["fill_after_percentage"] == 0.0

        alerts = client.get("/api/alerts?bin_id=BIN001&status=active").json()
        assert alerts["total"] == 0
        bin_detail = client.get("/api/bins/BIN001").json()
        assert bin_detail["last_threshold_status"] == "NORMAL"
        # Measured fill is untouched until the next sensor reading.
        assert bin_detail["current_fill_percentage"] == 90.0

    def test_cannot_collect_before_starting(self, client):
        route, _ = self._planned_route(client, bins=1)
        stop = route["stops"][0]
        response = client.post(
            f"/api/collection-routes/{route['id']}/stops/{stop['id']}/collect", json={}
        )
        assert response.status_code == 409
        assert "IN_PROGRESS" in response.json()["detail"]

    def test_cannot_collect_a_stop_twice(self, client):
        route, _ = self._planned_route(client, bins=1)
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"})
        stop = route["stops"][0]
        url = f"/api/collection-routes/{route['id']}/stops/{stop['id']}/collect"
        assert client.post(url, json={}).status_code == 200
        assert client.post(url, json={}).status_code == 409

    def test_skip_stop(self, client):
        route, _ = self._planned_route(client, bins=1)
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"})
        stop = route["stops"][0]
        response = client.post(
            f"/api/collection-routes/{route['id']}/stops/{stop['id']}/skip",
            json={"reason": "Access blocked"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "SKIPPED"
        assert response.json()["skipped_reason"] == "Access blocked"

    def test_complete_requires_no_pending_stops(self, client):
        route, _ = self._planned_route(client, bins=2)
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"})
        response = client.patch(
            f"/api/collection-routes/{route['id']}", json={"status": "COMPLETED"}
        )
        assert response.status_code == 409
        assert "pending stops" in response.json()["detail"]

    def test_complete_after_all_stops_releases_vehicle(self, client):
        route, _ = self._planned_route(client, bins=1)
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"})
        stop = route["stops"][0]
        client.post(f"/api/collection-routes/{route['id']}/stops/{stop['id']}/collect", json={})
        response = client.patch(
            f"/api/collection-routes/{route['id']}", json={"status": "COMPLETED"}
        )
        assert response.status_code == 200
        assert response.json()["completed_at"] is not None
        assert client.get("/api/vehicles").json()[0]["status"] == "AVAILABLE"

    def test_cancelled_route_is_terminal(self, client):
        route, _ = self._planned_route(client, bins=1)
        cancelled = client.patch(
            f"/api/collection-routes/{route['id']}", json={"status": "CANCELLED"}
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "CANCELLED"
        blocked = client.patch(
            f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"}
        )
        assert blocked.status_code == 409

    def test_maintenance_vehicle_cannot_start(self, client):
        route, vehicle = self._planned_route(client, bins=1)
        client.patch(f"/api/vehicles/{vehicle['id']}", json={"status": "MAINTENANCE"})
        response = client.patch(
            f"/api/collection-routes/{route['id']}", json={"status": "IN_PROGRESS"}
        )
        assert response.status_code == 409
        assert "maintenance" in response.json()["detail"]

    def test_unknown_route_and_stop_return_404(self, client):
        assert client.get("/api/collection-routes/999").status_code == 404
        route, _ = self._planned_route(client, bins=1)
        response = client.post(
            f"/api/collection-routes/{route['id']}/stops/999/collect", json={}
        )
        assert response.status_code == 404

    def test_route_list_filters_by_status(self, client):
        route, _ = self._planned_route(client, bins=1)
        assert len(client.get("/api/collection-routes?status=PLANNED").json()) == 1
        assert client.get("/api/collection-routes?status=COMPLETED").json() == []
        client.patch(f"/api/collection-routes/{route['id']}", json={"status": "CANCELLED"})
        assert client.get("/api/collection-routes?status=PLANNED").json() == []
        assert len(client.get("/api/collection-routes?status=CANCELLED").json()) == 1
