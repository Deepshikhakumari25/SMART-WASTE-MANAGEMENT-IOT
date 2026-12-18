"""End-to-end system tests against the running SmartWaste stack.

These tests exercise the real deployment surface instead of an in-process test
client: MQTT publish -> Mosquitto -> backend subscriber -> ingestion pipeline
-> PostgreSQL -> REST API. They complement the backend unit/API tests and the
in-process MQTT integration tests under ``backend/tests``.

Requirements
------------
* PostgreSQL + Mosquitto running (``docker compose up -d``).
* An authenticated backend running, e.g. the isolated E2E backend on
  ``http://127.0.0.1:8012`` with MQTT and the offline monitor enabled.
* ``API_BASE_URL`` (environment or root ``.env``) pointing at that backend.
* ``SYSTEM_TEST_USERNAME`` / ``SYSTEM_TEST_PASSWORD`` for an ADMIN account
  (defaults match the disposable E2E stack: ``e2e-admin``).

Each test registers its own uniquely named bins, so the suite can be re-run
against a non-empty development database without touching existing bins.
Tests are marked ``system``; run them with::

    backend\\.venv\\Scripts\\python.exe -m pytest tests\\system -q
"""

from __future__ import annotations

import json
import os
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import httpx
import paho.mqtt.client as mqtt
import pytest
from dotenv import dotenv_values
from paho.mqtt.enums import CallbackAPIVersion

pytestmark = pytest.mark.system

ROOT_DIR = Path(__file__).resolve().parents[2]
_FILE_ENV = dotenv_values(ROOT_DIR / ".env")


def _setting(name: str, default: str) -> str:
    return os.environ.get(name) or str(_FILE_ENV.get(name) or default)


API_URL = _setting("API_BASE_URL", "http://localhost:8000").rstrip("/")
BROKER_HOST = _setting("MQTT_BROKER_HOST", "localhost")
BROKER_PORT = int(_setting("MQTT_PORT", "1883"))
# Test-only credentials for the disposable E2E stack; override for another backend.
SYSTEM_TEST_USERNAME = _setting("SYSTEM_TEST_USERNAME", "e2e-admin")
SYSTEM_TEST_PASSWORD = _setting("SYSTEM_TEST_PASSWORD", "E2e-admin-pass-123")

DEPTH_CM = 40.0
SENSOR_MIN_CM = 2.0
SENSOR_MAX_CM = 45.0


# --------------------------------------------------------------------------- helpers
def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def unique_bin_id(tag: str) -> str:
    """Bin IDs are limited to 32 chars matching ^[A-Za-z0-9][A-Za-z0-9_-]*$."""
    return f"SYS{tag}{uuid.uuid4().hex[:8].upper()}"[:32]


def distance_for_fill(fill: float, depth: float = DEPTH_CM) -> float:
    return round(depth * (1.0 - fill / 100.0), 2)


def wait_until(predicate: Callable[[], Any], *, timeout: float = 15.0, interval: float = 0.2) -> Any:
    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception as exc:  # pragma: no cover - diagnostic aid only
            last_error = exc
        time.sleep(interval)
    if last_error is not None:
        raise AssertionError(f"condition not met within {timeout}s; last error: {last_error!r}")
    raise AssertionError(f"condition not met within {timeout}s")


@pytest.fixture(scope="module")
def api() -> httpx.Client:
    with httpx.Client(base_url=API_URL, timeout=15.0) as client:
        try:
            health = client.get("/api/health")
            health.raise_for_status()
        except httpx.HTTPError as exc:  # pragma: no cover - environment guard
            pytest.fail(
                f"Backend is not reachable at {API_URL} ({exc}). Start it with "
                "`uvicorn app.main:app --host 127.0.0.1 --port 8012` and set API_BASE_URL."
            )
        failure = health.json()
        if failure.get("status") != "ok":
            pytest.fail(f"Backend reports unhealthy state: {failure}")

        login = client.post(
            "/api/auth/login",
            json={"username": SYSTEM_TEST_USERNAME, "password": SYSTEM_TEST_PASSWORD},
        )
        if login.status_code != 200:
            pytest.fail(
                "Could not authenticate the system tests "
                f"(HTTP {login.status_code}). Set SYSTEM_TEST_USERNAME and "
                "SYSTEM_TEST_PASSWORD to an ADMIN account on this backend."
            )
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        yield client


@pytest.fixture(scope="module")
def publisher():
    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=f"smartwaste-system-test-{uuid.uuid4().hex[:8]}",
    )
    client.connect(BROKER_HOST, BROKER_PORT, keepalive=30)
    client.loop_start()
    try:
        yield client
    finally:
        try:
            client.disconnect()
            client.loop_stop()
        except Exception:  # pragma: no cover - best effort cleanup
            pass


def publish(publisher: mqtt.Client, topic: str, payload: dict[str, Any] | str) -> None:
    body = payload if isinstance(payload, str) else json.dumps(payload)
    info = publisher.publish(topic, body, qos=1)
    info.wait_for_publish(timeout=10)
    assert info.is_published(), f"MQTT publish to {topic} was not acknowledged"


def register_bin(
    api: httpx.Client,
    bin_id: str,
    location: str = "System Test Site",
    *,
    sensor_max_cm: float = SENSOR_MAX_CM,
) -> dict[str, Any]:
    response = api.post(
        "/api/bins",
        json={
            "bin_id": bin_id,
            "location": location,
            "latitude": 12.9716,
            "longitude": 77.5946,
            "bin_depth_cm": DEPTH_CM,
            "sensor_min_cm": SENSOR_MIN_CM,
            "sensor_max_cm": sensor_max_cm,
            "is_simulated": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def data_topic(bin_id: str) -> str:
    return f"smartwaste/bin/{bin_id}/data"


def alert_topic(bin_id: str) -> str:
    return f"smartwaste/bin/{bin_id}/alert"


def valid_payload(
    bin_id: str,
    *,
    fill: float | None = None,
    distance_cm: float | None = None,
    timestamp: datetime | None = None,
    message_id: str | None = None,
    status: str | None = None,
    include_fill: bool = True,
    depth: float = DEPTH_CM,
) -> dict[str, Any]:
    if distance_cm is None:
        assert fill is not None
        distance_cm = distance_for_fill(fill, depth)
    payload: dict[str, Any] = {
        "bin_id": bin_id,
        "distance_cm": distance_cm,
        "sensor_status": "OK",
        "timestamp": iso(timestamp or utcnow()),
        "temperature": 27.5,
        "humidity": 58.0,
        "message_id": message_id or uuid.uuid4().hex,
    }
    if include_fill:
        raw_fill = (depth - distance_cm) / depth * 100.0
        payload["fill_percentage"] = round(raw_fill, 2)
    if status is not None:
        payload["status"] = status
    return payload


def error_payload(
    bin_id: str, *, sensor_status: str = "NO_ECHO", message_id: str | None = None
) -> dict[str, Any]:
    return {
        "bin_id": bin_id,
        "distance_cm": None,
        "fill_percentage": None,
        "status": "OFFLINE",
        "sensor_status": sensor_status,
        "timestamp": iso(utcnow()),
        "message_id": message_id or uuid.uuid4().hex,
    }


def publish_fill(
    api: httpx.Client,
    publisher: mqtt.Client,
    bin_id: str,
    fill: float,
    *,
    samples: int = 5,
    depth: float = DEPTH_CM,
    timestamp: datetime | None = None,
) -> None:
    """Publish ``samples`` identical readings so the rolling median converges.

    The backend applies a rolling median over the last 5 raw distances, so a
    single new value is intentionally damped. Five identical samples replace the
    whole window and make the filtered fill deterministic.
    """
    for index in range(samples):
        moment = timestamp or utcnow()
        if timestamp is not None:
            moment = timestamp + timedelta(milliseconds=index)
        publish(
            publisher,
            data_topic(bin_id),
            valid_payload(bin_id, fill=fill, timestamp=moment, depth=depth),
        )
    expected = round(fill, 2)
    wait_until(
        lambda: abs((get_bin(api, bin_id)["current_fill_percentage"] or -1) - expected) < 0.05,
        timeout=10,
    )


def get_bin(api: httpx.Client, bin_id: str) -> dict[str, Any]:
    response = api.get(f"/api/bins/{bin_id}")
    assert response.status_code == 200, response.text
    return response.json()


def active_alerts(api: httpx.Client, bin_id: str) -> list[dict[str, Any]]:
    response = api.get(
        "/api/alerts",
        params={"bin_id": bin_id, "status": "active", "page_size": 100},
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def all_alerts(api: httpx.Client, bin_id: str) -> list[dict[str, Any]]:
    response = api.get("/api/alerts", params={"bin_id": bin_id, "status": "all", "page_size": 200})
    assert response.status_code == 200, response.text
    return response.json()["items"]


def readings_total(api: httpx.Client, bin_id: str) -> int:
    response = api.get("/api/readings", params={"bin_id": bin_id, "page_size": 1})
    assert response.status_code == 200, response.text
    return int(response.json()["total"])


def health_metric(api: httpx.Client, name: str) -> int:
    health = api.get("/api/health").json()
    return int(health["mqtt"]["metrics"].get(name, 0))


# ----------------------------------------------------------------------------- tests
def test_health_and_config_expose_runtime_dependencies(api: httpx.Client) -> None:
    health = api.get("/api/health").json()
    assert health["status"] == "ok"
    assert health["database"]["connected"] is True
    assert health["mqtt"]["enabled"] is True
    assert health["mqtt"]["connected"] is True
    assert health["mqtt"]["topics"] == [
        "smartwaste/bin/+/data",
        "smartwaste/bin/+/alert",
    ]
    assert health["offline_monitor"]["enabled"] is True
    assert health["offline_monitor"]["running"] is True
    assert health["offline_monitor"]["offline_after_seconds"] > 0

    config = api.get("/api/config").json()
    assert [row["status"] for row in config["status_thresholds"]] == [
        "NORMAL",
        "MONITOR",
        "ALMOST_FULL",
        "CRITICAL",
    ]
    assert [row["min_fill"] for row in config["status_thresholds"]] == [0, 50, 80, 90]
    assert config["realtime_transport"] == "HTTP polling"
    assert config["mqtt_topics"] == {
        "data": "smartwaste/bin/+/data",
        "alert": "smartwaste/bin/+/alert",
    }
    assert config["data_mode"] in ("simulation", "hardware", "mixed")


def test_validation_rejections_do_not_store_readings(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    bin_id = unique_bin_id("V")
    # sensor_max_cm is 35 cm (< 40 cm depth) so a 36 cm echo is a valid 10% fill
    # for the payload schema but outside the configured sensor measurement range.
    register_bin(api, bin_id, sensor_max_cm=35.0)

    # Duplicate registration is rejected by the database uniqueness constraint.
    duplicate = api.post(
        "/api/bins",
        json={
            "bin_id": bin_id,
            "location": "Duplicate",
            "latitude": 12.97,
            "longitude": 77.59,
            "bin_depth_cm": DEPTH_CM,
        },
    )
    assert duplicate.status_code == 409

    # Schema-level validation: sensor_min_cm must be below bin_depth_cm.
    bad_geometry = api.post(
        "/api/bins",
        json={
            "bin_id": unique_bin_id("G"),
            "location": "Bad geometry",
            "latitude": 12.97,
            "longitude": 77.59,
            "bin_depth_cm": 40,
            "sensor_min_cm": 40,
        },
    )
    assert bad_geometry.status_code == 422

    before_total = readings_total(api, bin_id)
    before_future = health_metric(api, "rejected_future")
    before_invalid = health_metric(api, "rejected_invalid")
    before_unknown = health_metric(api, "unknown_bin")

    # 1) Timestamp beyond the allowed clock skew (default 300 s).
    publish(
        publisher,
        data_topic(bin_id),
        valid_payload(bin_id, fill=30, timestamp=utcnow() + timedelta(hours=1)),
    )
    wait_until(lambda: health_metric(api, "rejected_future") >= before_future + 1)

    # 2) Missing required fields / wrong topic pairing.
    publish(
        publisher,
        data_topic(bin_id),
        json.dumps({"bin_id": bin_id, "sensor_status": "OK", "timestamp": iso(utcnow())}),
    )
    other_bin = unique_bin_id("X")
    publish(publisher, data_topic(other_bin), valid_payload(bin_id, fill=30))
    wait_until(lambda: health_metric(api, "rejected_invalid") >= before_invalid + 2)

    # 3) Out-of-range distance (> sensor_max_cm 35 cm) is stored as a sensor-error
    #    event, never as a fill measurement, and never as a full bin.
    publish(publisher, data_topic(bin_id), valid_payload(bin_id, distance_cm=36.0))
    wait_until(lambda: readings_total(api, bin_id) == before_total + 1)
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "OFFLINE"
    assert detail["current_sensor_status"] == "OUT_OF_RANGE"
    assert detail["current_fill_percentage"] is None
    assert detail["latest_reading"]["sensor_status"] == "OUT_OF_RANGE"
    assert detail["latest_reading"]["raw_distance_cm"] == 36.0
    assert detail["latest_reading"]["distance_cm"] is None
    assert detail["latest_reading"]["fill_percentage"] is None

    # 4) Inconsistent client fill percentage is rejected (authoritative server calc).
    after_error_total = readings_total(api, bin_id)
    inconsistent = valid_payload(bin_id, fill=30)
    inconsistent["fill_percentage"] = 95.0
    publish(publisher, data_topic(bin_id), inconsistent)
    # Inconsistent status band is rejected too.
    wrong_status = valid_payload(bin_id, fill=30)
    wrong_status["status"] = "CRITICAL"
    publish(publisher, data_topic(bin_id), wrong_status)
    wait_until(lambda: health_metric(api, "rejected_invalid") >= before_invalid + 4)
    assert readings_total(api, bin_id) == after_error_total

    # 5) Unknown bin is not stored.
    unknown_id = unique_bin_id("U")
    publish(publisher, data_topic(unknown_id), valid_payload(unknown_id, fill=40))
    wait_until(lambda: health_metric(api, "unknown_bin") >= before_unknown + 1)
    assert api.get(f"/api/bins/{unknown_id}").status_code == 404

    # 6) Query parameter boundaries on the REST API.
    assert api.get("/api/readings", params={"page": 0}).status_code == 422
    assert api.get("/api/readings", params={"page_size": 201}).status_code == 422
    assert api.get("/api/alerts", params={"page": 0}).status_code == 422
    assert api.get("/api/readings", params={"bin_id": unknown_id}).status_code == 404
    assert api.get("/api/analytics/fill-trends", params={"days": 0}).status_code == 422
    assert api.get("/api/analytics/fill-trends", params={"days": 91}).status_code == 422
    assert api.get("/api/analytics/predictions", params={"window_hours": 0}).status_code == 422
    assert api.get("/api/analytics/predictions", params={"bin_id": unknown_id}).status_code == 404


def test_deduplication_and_historical_backfill(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    bin_id = unique_bin_id("D")
    register_bin(api, bin_id)
    publish_fill(api, publisher, bin_id, 30.0)

    # Same message_id twice (QoS 1 redelivery) -> stored exactly once.
    message_id = f"dup-{uuid.uuid4().hex}"
    payload = valid_payload(bin_id, fill=40.0, message_id=message_id)
    publish(publisher, data_topic(bin_id), payload)
    publish(publisher, data_topic(bin_id), payload)
    before_dup = health_metric(api, "duplicate")
    # Third publish guarantees the duplicate path ran even if the second raced.
    publish(publisher, data_topic(bin_id), payload)
    wait_until(lambda: health_metric(api, "duplicate") >= before_dup + 1)

    # publish_fill(30) wrote 5 rows; the duplicate message must add exactly one
    # row (identified by its raw distance of 24.0 cm) no matter how often it is
    # redelivered.
    rows_40 = [
        row
        for row in api.get(
            "/api/readings", params={"bin_id": bin_id, "page_size": 200}
        ).json()["items"]
        if row["raw_distance_cm"] == pytest.approx(24.0, abs=0.01)
    ]
    assert len(rows_40) == 1, "duplicate message_id was stored more than once"
    assert readings_total(api, bin_id) == 6

    # Late-arriving historical reading: stored verbatim, no live state/alert effect.
    state_before = get_bin(api, bin_id)
    alerts_before = len(all_alerts(api, bin_id))
    historical_at = utcnow() - timedelta(hours=3)
    publish(
        publisher,
        data_topic(bin_id),
        valid_payload(bin_id, fill=95.0, timestamp=historical_at),
    )
    wait_until(
        lambda: any(
            row["recorded_at"].startswith(historical_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M"))
            for row in api.get(
                "/api/readings", params={"bin_id": bin_id, "page_size": 200}
            ).json()["items"]
        )
    )
    state_after = get_bin(api, bin_id)
    # The one live sample at 40% is damped by the rolling median (window was
    # 5x30%); the historical 95% reading changed nothing at all.
    assert state_after["current_fill_percentage"] == pytest.approx(30.0, abs=0.05)
    assert state_after["current_status"] == "NORMAL"
    assert len(all_alerts(api, bin_id)) == alerts_before
    # Fresh timestamp must be later than the live reading so the test bin is not
    # marked "last_reading_at" in the past; history only moves the window backwards.
    assert state_after["last_reading_at"] == state_before["last_reading_at"]
    historic = [
        row
        for row in api.get(
            "/api/readings", params={"bin_id": bin_id, "page_size": 200}
        ).json()["items"]
        if row["recorded_at"].startswith(historical_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M"))
    ]
    assert len(historic) == 1
    assert historic[0]["fill_percentage"] == pytest.approx(95.0, abs=0.01)
    assert historic[0]["status"] == "CRITICAL"


def test_threshold_alert_lifecycle_acknowledge_and_telemetry_collection(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    bin_id = unique_bin_id("A")
    register_bin(api, bin_id)

    # NORMAL: no alert.
    publish_fill(api, publisher, bin_id, 30.0)
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "NORMAL"
    assert detail["current_sensor_status"] == "OK"
    assert detail["active_alert_count"] == 0
    assert active_alerts(api, bin_id) == []

    # NORMAL -> MONITOR: MONITOR alert created.
    publish_fill(api, publisher, bin_id, 65.0)
    monitor_alerts = active_alerts(api, bin_id)
    assert [alert["alert_type"] for alert in monitor_alerts] == ["MONITOR"]
    monitor_alert = monitor_alerts[0]
    assert monitor_alert["acknowledged"] is False
    assert monitor_alert["fill_percentage"] == pytest.approx(65.0, abs=0.05)

    # Acknowledge is idempotent and keeps the alert active (only resolved by
    # telemetry or a collection record).
    ack = api.post(f"/api/alerts/{monitor_alert['id']}/acknowledge")
    assert ack.status_code == 200
    first_ack = ack.json()
    assert first_ack["acknowledged"] is True
    assert first_ack["acknowledged_at"] is not None
    assert first_ack["is_active"] is True
    second_ack = api.post(f"/api/alerts/{monitor_alert['id']}/acknowledge")
    assert second_ack.status_code == 200
    assert second_ack.json()["acknowledged_at"] == first_ack["acknowledged_at"]
    assert active_alerts(api, bin_id)[0]["id"] == monitor_alert["id"]

    # MONITOR -> ALMOST_FULL: old alert resolved, new band alert active.
    publish_fill(api, publisher, bin_id, 84.0)
    almost_alerts = active_alerts(api, bin_id)
    assert [alert["alert_type"] for alert in almost_alerts] == ["ALMOST_FULL"]
    resolved_monitor = api.get(
        "/api/alerts",
        params={"bin_id": bin_id, "status": "resolved", "alert_type": "MONITOR"},
    ).json()["items"]
    assert len(resolved_monitor) == 1
    assert resolved_monitor[0]["id"] == monitor_alert["id"]
    assert resolved_monitor[0]["resolved_at"] is not None
    assert resolved_monitor[0]["acknowledged"] is True

    # ALMOST_FULL -> CRITICAL: exactly one active CRITICAL alert, even with
    # repeated readings in the same band (no duplicate alerts).
    publish_fill(api, publisher, bin_id, 94.0)
    assert [alert["alert_type"] for alert in active_alerts(api, bin_id)] == ["CRITICAL"]
    publish_fill(api, publisher, bin_id, 95.0)
    critical_alerts = active_alerts(api, bin_id)
    assert [alert["alert_type"] for alert in critical_alerts] == ["CRITICAL"]
    assert len(critical_alerts) == 1
    # The alert is raised once on the band transition (at 94%); continued
    # readings in the same band keep the single alert without duplicating it.
    assert critical_alerts[0]["fill_percentage"] == pytest.approx(94.0, abs=0.05)

    # Telemetry-detected collection: a confirmed >=25 pp drop ending <=20% resets
    # the median window, resolves alerts and records a telemetry_detected collection.
    publish_fill(api, publisher, bin_id, 10.0)
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "NORMAL"
    assert detail["current_fill_percentage"] == pytest.approx(10.0, abs=0.05)
    assert detail["active_alert_count"] == 0
    assert active_alerts(api, bin_id) == []

    collections = api.get(f"/api/bins/{bin_id}/collections").json()
    assert len(collections) == 1
    record = collections[0]
    assert record["source"] == "telemetry_detected"
    assert record["fill_before_percentage"] == pytest.approx(95.0, abs=0.05)
    assert record["fill_after_percentage"] == pytest.approx(10.0, abs=0.05)
    assert record["collected_by"] is None

    # Resolved history contains all three threshold alerts in resolved state.
    resolved_types = sorted(
        alert["alert_type"]
        for alert in all_alerts(api, bin_id)
        if alert["resolved_at"] is not None
    )
    assert resolved_types == ["ALMOST_FULL", "CRITICAL", "MONITOR"]
    assert api.post("/api/alerts/999999999/acknowledge").status_code == 404


def test_sensor_error_range_fault_and_recovery(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    bin_id = unique_bin_id("S")
    # sensor_max_cm 35 cm so a 36 cm echo (10% payload fill) is out of range.
    register_bin(api, bin_id, sensor_max_cm=35.0)

    publish_fill(api, publisher, bin_id, 65.0)
    assert [alert["alert_type"] for alert in active_alerts(api, bin_id)] == ["MONITOR"]

    # Device-reported sensor fault (non-OK sensor_status with null measurements).
    publish(publisher, data_topic(bin_id), error_payload(bin_id, sensor_status="NO_ECHO"))
    wait_until(lambda: get_bin(api, bin_id)["current_sensor_status"] == "NO_ECHO")
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "OFFLINE"
    assert detail["current_fill_percentage"] is None
    assert detail["last_distance_cm"] is None
    types = sorted(alert["alert_type"] for alert in active_alerts(api, bin_id))
    # The MONITOR threshold alert stays active through the outage (still a
    # collection risk); a separate SENSOR_ERROR connectivity alert is raised.
    assert types == ["MONITOR", "SENSOR_ERROR"]

    # Range fault on an otherwise "OK" payload: raw distance is preserved for
    # diagnostics but distance/fill are stored as null and no fill is shown.
    publish(publisher, data_topic(bin_id), valid_payload(bin_id, distance_cm=36.0))
    wait_until(lambda: get_bin(api, bin_id)["current_sensor_status"] == "OUT_OF_RANGE")
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "OFFLINE"
    assert detail["current_fill_percentage"] is None
    latest = detail["latest_reading"]
    assert latest["sensor_status"] == "OUT_OF_RANGE"
    assert latest["raw_distance_cm"] == 36.0
    assert latest["distance_cm"] is None
    assert latest["fill_percentage"] is None
    assert latest["status"] == "OFFLINE"
    # Still a single SENSOR_ERROR alert (partial unique index / ensure-once).
    assert sorted(alert["alert_type"] for alert in active_alerts(api, bin_id)) == [
        "MONITOR",
        "SENSOR_ERROR",
    ]

    # Recovery with a valid reading resolves connectivity alerts. The bin was
    # already in the MONITOR band, so no duplicate MONITOR alert is created.
    publish_fill(api, publisher, bin_id, 70.0)
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "MONITOR"
    assert detail["current_sensor_status"] == "OK"
    assert detail["current_fill_percentage"] == pytest.approx(70.0, abs=0.05)
    assert [alert["alert_type"] for alert in active_alerts(api, bin_id)] == ["MONITOR"]
    # The pre-fault MONITOR alert was kept, not replaced.
    sensor_errors = [
        alert
        for alert in all_alerts(api, bin_id)
        if alert["alert_type"] == "SENSOR_ERROR"
    ]
    assert len(sensor_errors) == 1
    assert sensor_errors[0]["resolved_at"] is not None


def test_manual_collection_and_device_alert_topic(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    bin_id = unique_bin_id("M")
    register_bin(api, bin_id)
    publish_fill(api, publisher, bin_id, 85.0)
    assert [alert["alert_type"] for alert in active_alerts(api, bin_id)] == ["ALMOST_FULL"]

    # Future collection timestamp is rejected by the service boundary check.
    future = api.post(
        f"/api/bins/{bin_id}/collections",
        json={"collected_at": iso(utcnow() + timedelta(hours=1)), "collected_by": "Future"},
    )
    assert future.status_code == 422

    # Manual collection: recorded with source=manual, resolves active alerts,
    # resets last_threshold_status, and deliberately leaves measured fill/status
    # untouched until the next sensor reading arrives.
    response = api.post(
        f"/api/bins/{bin_id}/collections",
        json={"collected_by": "System Test Crew", "notes": "Manual collection validation"},
    )
    assert response.status_code == 201, response.text
    record = response.json()
    assert record["source"] == "manual"
    assert record["collected_by"] == "System Test Crew"
    assert record["fill_before_percentage"] == pytest.approx(85.0, abs=0.05)
    assert record["fill_after_percentage"] == pytest.approx(0.0)

    detail = get_bin(api, bin_id)
    assert detail["active_alert_count"] == 0
    assert active_alerts(api, bin_id) == []
    assert detail["last_threshold_status"] == "NORMAL"
    assert detail["current_fill_percentage"] == pytest.approx(85.0, abs=0.05)
    assert detail["current_status"] == "ALMOST_FULL"
    assert detail["current_status"] != "OFFLINE"  # no reading was rejected by the POST
    collections = api.get(f"/api/bins/{bin_id}/collections").json()
    assert [row["id"] for row in collections] == [record["id"]]
    assert api.get(f"/api/bins/{bin_id}/collections", params={"limit": 0}).status_code == 422

    # Device alert topic is advisory only: the server owns alert state.
    #   * OFFLINE alerts are always server-managed -> ignored.
    #   * CRITICAL mismatches the server's ALMOST_FULL state -> ignored.
    #   * ALMOST_FULL mismatches last_threshold_status=NORMAL (manual reset) -> ignored.
    before_ignored = health_metric(api, "device_alert_ignored")
    for alert_type, fill in (("OFFLINE", None), ("CRITICAL", 95.0), ("ALMOST_FULL", 85.0)):
        payload = {
            "bin_id": bin_id,
            "alert_type": alert_type,
            "fill_percentage": fill,
            "sensor_status": "OK",
            "message": f"Device-reported {alert_type}",
            "timestamp": iso(utcnow()),
        }
        if alert_type == "OFFLINE":
            del payload["fill_percentage"]
        publish(publisher, alert_topic(bin_id), payload)
    wait_until(lambda: health_metric(api, "device_alert_ignored") >= before_ignored + 3)
    assert active_alerts(api, bin_id) == []
    # Only the original telemetry-created ALMOST_FULL alert exists (resolved).
    history = all_alerts(api, bin_id)
    assert len(history) == 1
    assert history[0]["alert_type"] == "ALMOST_FULL"
    assert history[0]["resolved_at"] is not None


def test_offline_monitor_marks_silent_bin_offline_and_valid_data_recovers(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    config = api.get("/api/config").json()
    offline_after = float(config["offline_after_seconds"])
    interval = float(api.get("/api/health").json()["offline_monitor"]["interval_seconds"])
    wait_budget = offline_after + interval + 25.0

    bin_id = unique_bin_id("O")
    register_bin(api, bin_id)
    publish_fill(api, publisher, bin_id, 30.0)
    assert get_bin(api, bin_id)["current_status"] == "NORMAL"

    def marked_offline() -> bool:
        detail = get_bin(api, bin_id)
        return detail["current_status"] == "OFFLINE"

    wait_until(marked_offline, timeout=wait_budget, interval=0.5)
    detail = get_bin(api, bin_id)
    assert detail["current_sensor_status"] == "NO_DATA"
    offline_alerts = [a for a in active_alerts(api, bin_id) if a["alert_type"] == "OFFLINE"]
    assert len(offline_alerts) == 1
    assert offline_alerts[0]["is_active"] is True
    assert detail["active_alert_count"] >= 1
    # The offline monitor marks the link stale without fabricating a fill and
    # preserves the last measured fill for context.
    assert detail["current_fill_percentage"] == pytest.approx(30.0, abs=0.05)
    assert detail["last_distance_cm"] == pytest.approx(28.0, abs=0.05)
    assert detail["latest_reading"]["fill_percentage"] == pytest.approx(30.0, abs=0.05)

    # A valid reading resolves the OFFLINE alert and restores the measured band.
    publish_fill(api, publisher, bin_id, 40.0)
    detail = get_bin(api, bin_id)
    assert detail["current_status"] == "NORMAL"
    assert detail["current_sensor_status"] == "OK"
    assert active_alerts(api, bin_id) == []
    offline_history = [a for a in all_alerts(api, bin_id) if a["alert_type"] == "OFFLINE"]
    assert len(offline_history) == 1
    assert offline_history[0]["resolved_at"] is not None


def test_analytics_overview_trends_and_predictions(
    api: httpx.Client, publisher: mqtt.Client
) -> None:
    bin_id = unique_bin_id("P")
    register_bin(api, bin_id, location="Analytics Test Site")

    # 27 minutes of steadily rising fill: 30% -> 50% -> 70%, 3 samples per
    # level. The rolling median dampens intermediate values, so assertions below
    # check direction and invariants rather than an exact regression slope.
    base = utcnow() - timedelta(minutes=27)
    schedule: list[tuple[timedelta, float]] = [
        (timedelta(0), 30.0),
        (timedelta(minutes=1), 30.0),
        (timedelta(minutes=2), 30.0),
        (timedelta(minutes=13), 50.0),
        (timedelta(minutes=14), 50.0),
        (timedelta(minutes=15), 50.0),
        (timedelta(minutes=25), 70.0),
        (timedelta(minutes=26), 70.0),
        (timedelta(minutes=27), 70.0),
    ]
    for offset, fill in schedule:
        publish(
            publisher,
            data_topic(bin_id),
            valid_payload(bin_id, fill=fill, timestamp=base + offset),
        )

    wait_until(
        lambda: readings_total(api, bin_id) == len(schedule),
        timeout=15,
    )
    detail = get_bin(api, bin_id)
    assert detail["current_fill_percentage"] == pytest.approx(70.0, abs=0.05)
    assert detail["current_status"] == "MONITOR"

    # Overview aggregates.
    overview = api.get("/api/analytics/overview").json()
    assert overview["total_bins"] >= 1
    assert overview["active_bins"] == overview["total_bins"]
    assert set(overview["by_status"]) == {
        "NORMAL",
        "MONITOR",
        "ALMOST_FULL",
        "CRITICAL",
        "OFFLINE",
    }
    assert sum(overview["by_status"].values()) == overview["total_bins"]
    assert overview["average_fill_percentage"] is not None
    assert overview["highest_fill_bin"] is not None
    assert overview["data_mode"] in ("simulation", "hardware", "mixed")

    # Fill trends for the single bin over 7 days.
    trends = api.get("/api/analytics/fill-trends", params={"days": 7, "bin_id": bin_id}).json()
    assert trends["period_days"] == 7
    assert trends["bin_id"] == bin_id
    assert len(trends["bin_series"]) == 1
    series = trends["bin_series"][0]
    assert series["bin_id"] == bin_id
    assert sum(point["average_fill_percentage"] > 0 for point in series["points"]) >= 1
    assert len(trends["bin_comparison"]) == 1
    comparison = trends["bin_comparison"][0]
    assert comparison["bin_id"] == bin_id
    assert comparison["latest_fill_percentage"] == pytest.approx(70.0, abs=0.05)
    assert comparison["max_fill_percentage"] == pytest.approx(70.0, abs=0.05)
    assert comparison["reading_count"] == len(schedule)
    assert comparison["current_status"] == "MONITOR"
    # Daily aggregates only include days that actually have valid readings.
    assert len(trends["daily_trends"]) >= 1
    assert len(trends["daily_waste_generation"]) == len(trends["daily_trends"])
    assert sum(point["reading_count"] for point in trends["daily_trends"]) == len(schedule)
    assert sum(
        point["estimated_waste_generated_pp"] for point in trends["daily_waste_generation"]
    ) == pytest.approx(40.0, abs=0.05)

    # Statistical predictions: robust linear regression on the 24h window.
    predictions = api.get(
        "/api/analytics/predictions", params={"window_hours": 24, "bin_id": bin_id}
    ).json()
    assert predictions["window_hours"] == 24
    assert predictions["method"] == "robust_linear_regression"
    assert "not machine learning" in predictions["methodology"]
    assert len(predictions["predictions"]) == 1
    prediction = predictions["predictions"][0]
    assert prediction["bin_id"] == bin_id
    assert prediction["is_prediction"] is True
    assert prediction["state"] == "PREDICTED"
    assert prediction["current_fill_percentage"] == pytest.approx(70.0, abs=0.05)
    assert prediction["remaining_capacity_percentage"] == pytest.approx(30.0, abs=0.05)
    rate = prediction["fill_rate_pp_per_hour"]
    assert rate is not None and 20.0 < rate < 200.0
    assert 0.1 < prediction["estimated_hours_to_full"] < 2.0
    assert prediction["estimated_full_at"] is not None
    assert 6 <= prediction["readings_used"] <= len(schedule)
    assert prediction["confidence"] in ("high", "medium", "low")
    assert prediction["reason"] is None

    # Insufficient history: a fresh bin without readings has no prediction.
    empty_bin = unique_bin_id("E")
    register_bin(api, empty_bin)
    empty_pred = api.get(
        "/api/analytics/predictions", params={"window_hours": 24, "bin_id": empty_bin}
    ).json()["predictions"][0]
    assert empty_pred["is_prediction"] is False
    assert empty_pred["state"] == "NO_DATA"
    assert empty_pred["estimated_hours_to_full"] is None
    assert empty_pred["reason"] == "no_valid_fill_reading"

    # Readings list filters & pagination shape.
    page = api.get(
        "/api/readings",
        params={"bin_id": bin_id, "valid_only": True, "page": 1, "page_size": 4},
    ).json()
    assert page["total"] == len(schedule)
    assert page["page"] == 1
    assert page["page_size"] == 4
    assert page["pages"] == 3
    assert len(page["items"]) == 4
    assert all(row["sensor_status"] == "OK" for row in page["items"])
    page3 = api.get(
        "/api/readings",
        params={"bin_id": bin_id, "valid_only": True, "page": 3, "page_size": 4},
    ).json()
    assert len(page3["items"]) == 1
