"""Role-based access control matrix tests (ADMIN / OPERATOR / VIEWER)."""

from __future__ import annotations

import pytest

from app.database import SessionLocal
from app.models import Alert
from app.security.rate_limit import reset_auth_limiter
from tests.helpers import api_bin_payload

PASSWORD = "password-123"


@pytest.fixture(autouse=True)
def _reset_limiter():
    reset_auth_limiter()
    yield
    reset_auth_limiter()


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def make_user(client, username: str, role: str = "VIEWER") -> tuple[int, str]:
    created = client.post(
        "/api/auth/register", json={"username": username, "password": PASSWORD}
    ).json()
    if role != "VIEWER":
        response = client.patch(f"/api/auth/users/{created['id']}", json={"role": role})
        assert response.status_code == 200, response.text
    token = client.post(
        "/api/auth/login", json={"username": username, "password": PASSWORD}
    ).json()["access_token"]
    return created["id"], token


def register_bin(client, bin_id: str = "BIN001") -> dict:
    response = client.post("/api/bins", json=api_bin_payload(bin_id))
    assert response.status_code == 201, response.text
    return response.json()


def add_alert(bin_id: str) -> int:
    with SessionLocal() as session:
        alert = Alert(bin_id=bin_id, alert_type="MONITOR", fill_percentage=55.0, message="rbac")
        session.add(alert)
        session.commit()
        return alert.id


class TestViewer:
    def test_viewer_can_read(self, client):
        register_bin(client)
        _, token = make_user(client, "viewer")
        for path in (
            "/api/bins",
            "/api/readings",
            "/api/alerts",
            "/api/analytics/overview",
            "/api/analytics/fill-trends",
            "/api/analytics/predictions",
            "/api/collection-routes",
            "/api/vehicles",
            "/api/config",
        ):
            response = client.get(path, headers=auth(token))
            assert response.status_code == 200, f"{path} -> {response.status_code} {response.text}"

    def test_viewer_cannot_write(self, client):
        bin_row = register_bin(client)
        alert_id = add_alert(bin_row["bin_id"])
        _, token = make_user(client, "viewer")
        headers = auth(token)
        attempts = [
            client.post("/api/bins", json=api_bin_payload("BIN002"), headers=headers),
            client.patch("/api/bins/BIN001", json={"location": "New place"}, headers=headers),
            client.delete("/api/bins/BIN001", headers=headers),
            client.post("/api/bins/BIN001/collections", json={}, headers=headers),
            client.post(f"/api/alerts/{alert_id}/acknowledge", headers=headers),
            client.post("/api/collection-routes", json={"name": "Viewer route"}, headers=headers),
            client.post("/api/vehicles", json={"vehicle_code": "V1", "name": "Truck"}, headers=headers),
            client.post("/api/crews", json={"crew_code": "C1", "name": "Crew"}, headers=headers),
            client.post(
                "/api/collection-schedules",
                json={"name": "Sched", "day_of_week": 1, "departure_time": "07:00:00"},
                headers=headers,
            ),
            client.get("/api/auth/users", headers=headers),
        ]
        assert [response.status_code for response in attempts] == [403] * len(attempts)


class TestOperator:
    def test_operator_can_update_metadata_and_routes(self, client):
        register_bin(client)
        _, token = make_user(client, "operator", "OPERATOR")
        headers = auth(token)

        updated = client.patch("/api/bins/BIN001", json={"location": "Operator edit"}, headers=headers)
        assert updated.status_code == 200, updated.text
        assert updated.json()["location"] == "Operator edit"

        collection = client.post("/api/bins/BIN001/collections", json={}, headers=headers)
        assert collection.status_code == 201, collection.text

        route = client.post("/api/collection-routes", json={"name": "Operator route"}, headers=headers)
        assert route.status_code == 201, route.text
        started = client.patch(
            f"/api/collection-routes/{route.json()['id']}",
            json={"status": "IN_PROGRESS"},
            headers=headers,
        )
        assert started.status_code == 200, started.text

    def test_operator_cannot_manage_lifecycle_or_infrastructure(self, client):
        register_bin(client)
        _, token = make_user(client, "operator", "OPERATOR")
        headers = auth(token)
        attempts = [
            client.patch("/api/bins/BIN001", json={"active_status": False}, headers=headers),
            client.post("/api/bins", json=api_bin_payload("BIN002"), headers=headers),
            client.delete("/api/bins/BIN001", headers=headers),
            client.post("/api/vehicles", json={"vehicle_code": "V1", "name": "Truck"}, headers=headers),
            client.post("/api/crews", json={"crew_code": "C1", "name": "Crew"}, headers=headers),
            client.post(
                "/api/collection-schedules",
                json={"name": "Sched", "day_of_week": 1, "departure_time": "07:00:00"},
                headers=headers,
            ),
            client.get("/api/auth/users", headers=headers),
        ]
        assert [response.status_code for response in attempts] == [403] * len(attempts)

    def test_operator_can_acknowledge_alerts(self, client):
        bin_row = register_bin(client)
        alert_id = add_alert(bin_row["bin_id"])
        _, token = make_user(client, "operator", "OPERATOR")
        response = client.post(f"/api/alerts/{alert_id}/acknowledge", headers=auth(token))
        assert response.status_code == 200, response.text
        assert response.json()["acknowledged"] is True


class TestAdmin:
    def test_admin_has_full_access(self, client):
        created = register_bin(client)
        assert client.post("/api/vehicles", json={"vehicle_code": "V1", "name": "Truck"}).status_code == 201
        assert client.post("/api/crews", json={"crew_code": "C1", "name": "Crew"}).status_code == 201
        assert (
            client.post(
                "/api/collection-schedules",
                json={"name": "Sched", "day_of_week": 1, "departure_time": "07:00:00"},
            ).status_code
            == 201
        )
        assert client.get("/api/auth/users").status_code == 200
        deactivated = client.patch("/api/bins/BIN001", json={"active_status": False})
        assert deactivated.status_code == 200
        assert deactivated.json()["active_status"] is False
        assert client.delete(f"/api/bins/{created['bin_id']}").status_code == 204

    def test_admin_promotes_and_role_change_is_immediate(self, client):
        user_id, token = make_user(client, "viewer")
        # Still a VIEWER: read-only.
        assert client.post("/api/bins/BIN001/collections", json={}, headers=auth(token)).status_code == 403
        assert client.patch(f"/api/auth/users/{user_id}", json={"role": "OPERATOR"}).status_code == 200
        # The same access token now carries OPERATOR permissions (role read from DB).
        register_bin(client)
        response = client.post("/api/bins/BIN001/collections", json={}, headers=auth(token))
        assert response.status_code == 201, response.text


class TestDeactivatedAccounts:
    def test_deactivated_user_token_is_rejected(self, client):
        user_id, token = make_user(client, "viewer")
        assert client.get("/api/auth/me", headers=auth(token)).status_code == 200
        assert client.patch(f"/api/auth/users/{user_id}", json={"is_active": False}).status_code == 200
        response = client.get("/api/auth/me", headers=auth(token))
        assert response.status_code == 401
