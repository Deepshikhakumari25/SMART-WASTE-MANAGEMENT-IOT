"""API tests for health, runtime config, docs, CORS and error handling."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import create_bin

REQUIRED_PATHS = {
    "/api/health": {"get"},
    "/api/bins": {"get", "post"},
    "/api/bins/{bin_id}": {"get"},
    "/api/readings": {"get"},
    "/api/alerts": {"get"},
    "/api/analytics/overview": {"get"},
    "/api/analytics/fill-trends": {"get"},
    "/api/analytics/predictions": {"get"},
}


class TestHealth:
    def test_health_ok_with_mqtt_and_monitor_disabled(self, client):
        response = client.get("/api/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "ok"
        assert body["service"] == "Smart Waste Management & Bin Level Detection System"
        assert body["version"] == "1.0.0"
        assert body["database"] == {"connected": True, "error": None}
        assert body["mqtt"]["enabled"] is False
        assert body["mqtt"]["connected"] is False
        assert body["mqtt"]["broker"] == "localhost"
        assert body["mqtt"]["port"] == 1883
        assert body["mqtt"]["client_id"] == "smartwaste-backend"
        assert body["mqtt"]["topics"] == ["smartwaste/bin/+/data", "smartwaste/bin/+/alert"]
        assert "received" in body["mqtt"]["metrics"]
        assert body["offline_monitor"]["enabled"] is False
        assert body["offline_monitor"]["running"] is False
        assert body["offline_monitor"]["offline_after_seconds"] == 30.0
        assert "timestamp" in body

    def test_health_is_degraded_when_mqtt_enabled_but_disconnected(self, client, monkeypatch):
        class FakeSubscriber:
            def status(self):
                return {
                    "enabled": True,
                    "connected": False,
                    "broker": "localhost",
                    "port": 1883,
                    "client_id": "smartwaste-backend",
                    "topics": ["smartwaste/bin/+/data", "smartwaste/bin/+/alert"],
                    "last_connected_at": None,
                    "last_disconnected_at": None,
                    "last_error": "connection_failed",
                    "metrics": {"received": 0},
                }

        original = app.state.mqtt_subscriber
        app.state.mqtt_subscriber = FakeSubscriber()
        try:
            response = client.get("/api/health")
        finally:
            app.state.mqtt_subscriber = original
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "degraded"
        assert body["database"]["connected"] is True
        assert body["mqtt"]["enabled"] is True
        assert body["mqtt"]["connected"] is False

    def test_health_is_unhealthy_503_when_database_unavailable(self, client, monkeypatch):
        import app.routes.health as health_module

        monkeypatch.setattr(
            health_module, "check_database_connection", lambda: (False, "connection refused")
        )
        response = client.get("/api/health")
        assert response.status_code == 503
        body = response.json()
        assert body["status"] == "unhealthy"
        assert body["database"] == {"connected": False, "error": "connection refused"}

    def test_health_uses_started_monitor_and_subscriber_state(self, client):
        assert app.state.offline_monitor is not None
        assert app.state.mqtt_subscriber is not None
        assert app.state.ingestor is not None
        body = client.get("/api/health").json()
        assert body["mqtt"]["enabled"] is False
        assert body["offline_monitor"]["enabled"] is False


class TestRuntimeConfig:
    def test_config_describes_bands_topics_and_methodology(self, client):
        response = client.get("/api/config")
        assert response.status_code == 200
        body = response.json()
        assert body["app_name"] == "Smart Waste Management & Bin Level Detection System"
        assert body["data_mode"] == "simulation"
        assert body["status_thresholds"] == [
            {"status": "NORMAL", "min_fill": 0, "max_fill": 49, "label": "0-49%"},
            {"status": "MONITOR", "min_fill": 50, "max_fill": 79, "label": "50-79%"},
            {"status": "ALMOST_FULL", "min_fill": 80, "max_fill": 89, "label": "80-89%"},
            {"status": "CRITICAL", "min_fill": 90, "max_fill": 100, "label": "90-100%"},
        ]
        assert body["offline_after_seconds"] == 30.0
        assert body["sensor_median_window"] == 5
        assert body["collection_drop_threshold_percentage"] == 25.0
        assert body["mqtt_topics"] == {
            "data": "smartwaste/bin/+/data",
            "alert": "smartwaste/bin/+/alert",
        }
        assert body["realtime_transport"] == "HTTP polling"
        assert any("not machine learning" in note for note in body["notes"])
        assert any("simulation" in note.lower() for note in body["notes"])

    def test_config_data_mode_reflects_registered_bins(self, client, db_session):
        create_bin(db_session, "BIN001", is_simulated=True)
        assert client.get("/api/config").json()["data_mode"] == "simulation"
        create_bin(db_session, "BINH1", is_simulated=False)
        assert client.get("/api/config").json()["data_mode"] == "mixed"


class TestDocsAndRouting:
    def test_root_returns_service_information(self, client):
        response = client.get("/")
        assert response.status_code == 200
        assert response.json() == {
            "service": "Smart Waste Management & Bin Level Detection System",
            "version": "1.0.0",
            "docs": "/docs",
            "health": "/api/health",
        }

    def test_openapi_exposes_all_required_endpoints(self, client):
        response = client.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()
        assert schema["info"]["version"] == "1.0.0"
        for path, methods in REQUIRED_PATHS.items():
            assert path in schema["paths"], f"missing OpenAPI path {path}"
            available = {method.lower() for method in schema["paths"][path]}
            assert methods <= available, f"{path} missing methods {methods - available}"
        # Additional operational endpoints documented as well.
        for path in ("/api/alerts/{alert_id}/acknowledge", "/api/bins/{bin_id}/collections", "/api/config"):
            assert path in schema["paths"]

    def test_swagger_and_redoc_pages_are_served(self, client):
        assert client.get("/docs").status_code == 200
        assert client.get("/redoc").status_code == 200

    def test_unknown_route_returns_json_404(self, client):
        response = client.get("/api/does-not-exist")
        assert response.status_code == 404
        assert response.json() == {"detail": "Not Found"}

    def test_wrong_method_returns_405(self, client):
        response = client.delete("/api/bins")
        assert response.status_code == 405

    def test_cors_headers_for_allowed_development_origin(self, client):
        response = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
        assert response.status_code == 200
        assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"

        preflight = client.options(
            "/api/bins",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == "http://localhost:5173"

    def test_disallowed_origin_gets_no_cors_allow_header(self, client):
        response = client.get("/api/health", headers={"Origin": "http://evil.example"})
        assert response.status_code == 200
        assert "access-control-allow-origin" not in response.headers

    def test_unhandled_exception_returns_generic_500_without_internals(self):
        async def boom() -> None:
            raise RuntimeError("secret internal detail should never leak")

        app.add_api_route("/api/_test_boom", boom, methods=["GET"], include_in_schema=False)
        try:
            with TestClient(app, raise_server_exceptions=False) as failing_client:
                response = failing_client.get("/api/_test_boom")
            assert response.status_code == 500
            assert response.json() == {"detail": "Internal server error"}
            assert "secret" not in response.text
        finally:
            app.router.routes = [
                route for route in app.router.routes if getattr(route, "path", None) != "/api/_test_boom"
            ]

    def test_validation_error_has_structured_detail(self, client):
        response = client.post("/api/bins", json={})
        assert response.status_code == 422
        body = response.json()
        assert isinstance(body["detail"], list)
        assert all("loc" in item and "msg" in item for item in body["detail"])
