"""Live MQTT integration tests against the local Mosquitto broker.

These tests require the Docker Compose Mosquitto service on 127.0.0.1:1883 and a
running PostgreSQL test database. They use real paho clients, real QoS 1
publishing and the production ``MqttSubscriber`` + ``TelemetryIngestor`` stack.
"""

from __future__ import annotations

import json
import time
import uuid
from datetime import UTC, datetime
from typing import Callable

import paho.mqtt.client as mqtt
import pytest
from paho.mqtt.enums import CallbackAPIVersion
from sqlalchemy import func, select

from app.config import get_settings
from app.database import SessionLocal
from app.models import Alert, Bin, BinReading
from app.services.ingestion import TelemetryIngestor
from app.utils.classification import SensorStatus
from tests.helpers import create_bin, telemetry_payload

pytestmark = pytest.mark.integration

BROKER = "127.0.0.1"
PORT = 1883


def wait_until(predicate: Callable[[], bool], *, timeout: float = 10.0, interval: float = 0.05) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def scalar_count(model) -> int:
    with SessionLocal() as session:
        return int(session.scalar(select(func.count()).select_from(model)) or 0)


@pytest.fixture
def publisher():
    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=f"smartwaste-test-pub-{uuid.uuid4().hex[:8]}",
    )
    client.connect(BROKER, PORT, keepalive=30)
    client.loop_start()
    try:
        yield client
    finally:
        client.disconnect()
        client.loop_stop()


def test_broker_is_reachable_before_running_live_tests(publisher):
    published = publisher.publish("smartwaste/healthcheck", b"ok", qos=1)
    published.wait_for_publish(timeout=5)
    assert published.is_published()


def test_subscriber_end_to_end_ingests_data_and_alert_topics(db_session, publisher):
    settings = get_settings().model_copy(
        update={
            "mqtt_enabled": True,
            "mqtt_broker_host": BROKER,
            "mqtt_port": PORT,
            "mqtt_client_id": f"smartwaste-test-sub-{uuid.uuid4().hex[:8]}",
        }
    )
    create_bin(db_session, "BINMQTT1")
    ingestor = TelemetryIngestor(SessionLocal, settings)

    from app.mqtt.subscriber import MqttSubscriber

    subscriber = MqttSubscriber(settings, ingestor)
    subscriber.start()
    try:
        assert wait_until(lambda: subscriber.is_connected), "subscriber did not connect to broker"
        status = subscriber.status()
        assert status["enabled"] is True
        assert status["connected"] is True
        assert status["broker"] == BROKER and status["port"] == PORT
        assert status["topics"] == ["smartwaste/bin/+/data", "smartwaste/bin/+/alert"]
        assert status["last_connected_at"] is not None

        now = datetime.now(UTC)
        payload = telemetry_payload(
            "BINMQTT1",
            distance_cm=12.0,  # 60 % fill -> MONITOR
            timestamp=now,
            message_id="mqtt-live-data-1",
        )
        info = publisher.publish(
            "smartwaste/bin/BINMQTT1/data", json.dumps(payload).encode(), qos=1
        )
        info.wait_for_publish(timeout=5)

        assert wait_until(lambda: scalar_count(BinReading) == 1), "reading was not ingested"
        db_session.expire_all()
        bin_row = db_session.scalar(select(Bin).where(Bin.bin_id == "BINMQTT1"))
        assert bin_row is not None
        assert bin_row.current_status == "MONITOR"
        assert bin_row.current_fill_percentage == 60.0
        assert bin_row.current_sensor_status == "OK"
        assert wait_until(lambda: ingestor.metrics.snapshot()["accepted"] == 1)
        assert wait_until(lambda: scalar_count(Alert) == 1)

        # Redelivery of the same message_id must be idempotent.
        publisher.publish(
            "smartwaste/bin/BINMQTT1/data", json.dumps(payload).encode(), qos=1
        ).wait_for_publish(timeout=5)
        assert wait_until(lambda: ingestor.metrics.snapshot()["duplicate"] == 1)
        assert scalar_count(BinReading) == 1
        assert scalar_count(Alert) == 1

        # Invalid JSON on a subscribed topic is rejected without side effects.
        publisher.publish("smartwaste/bin/BINMQTT1/data", b"{broken", qos=1).wait_for_publish(timeout=5)
        assert wait_until(lambda: ingestor.metrics.snapshot()["rejected_invalid"] == 1)
        assert scalar_count(BinReading) == 1

        # Device alert topic: server owns state. After the server alert is
        # resolved, a matching device alert recreates it once.
        with SessionLocal() as session:
            alert = session.scalar(select(Alert))
            alert.resolved_at = now
            session.commit()
        alert_payload = {
            "bin_id": "BINMQTT1",
            "alert_type": "MONITOR",
            "fill_percentage": 60.0,
            "message": "BINMQTT1 reached MONITOR level",
            "sensor_status": "OK",
            "timestamp": datetime.now(UTC).isoformat(),
            "message_id": "mqtt-live-alert-1",
        }
        publisher.publish(
            "smartwaste/bin/BINMQTT1/alert", json.dumps(alert_payload).encode(), qos=1
        ).wait_for_publish(timeout=5)
        assert wait_until(lambda: scalar_count(Alert) == 2), "device alert was not reconciled"
        assert wait_until(lambda: ingestor.metrics.snapshot()["device_alert_created"] == 1)

        # Sensor error message published on the data topic.
        error_payload = telemetry_payload(
            "BINMQTT1",
            sensor_status=SensorStatus.NO_ECHO,
            timestamp=datetime.now(UTC),
            message_id="mqtt-live-error-1",
        )
        publisher.publish(
            "smartwaste/bin/BINMQTT1/data", json.dumps(error_payload).encode(), qos=1
        ).wait_for_publish(timeout=5)
        assert wait_until(lambda: scalar_count(BinReading) == 2), "error reading not ingested"
        db_session.expire_all()
        db_session.refresh(bin_row)
        assert bin_row.current_status == "OFFLINE"
        assert bin_row.current_sensor_status == "NO_ECHO"
        assert bin_row.current_fill_percentage is None
        assert wait_until(lambda: ingestor.metrics.snapshot()["received"] >= 5)

        final_status = subscriber.status()
        for key in (
            "accepted",
            "duplicate",
            "rejected_invalid",
            "device_alert_created",
            "received",
        ):
            assert key in final_status["metrics"]
        assert final_status["metrics"]["accepted"] == 2
        assert final_status["metrics"]["duplicate"] == 1
        assert final_status["metrics"]["rejected_invalid"] == 1
        assert subscriber.is_connected is True
    finally:
        subscriber.stop()

    stopped = subscriber.status()
    assert stopped["connected"] is False
    assert wait_until(lambda: subscriber.is_connected is False)


def test_subscriber_delivers_messages_published_by_another_client_only_for_its_topics(
    db_session, publisher
):
    """Messages on unrelated topics are not subscribed to and never counted."""
    settings = get_settings().model_copy(
        update={
            "mqtt_enabled": True,
            "mqtt_broker_host": BROKER,
            "mqtt_port": PORT,
            "mqtt_client_id": f"smartwaste-test-sub-{uuid.uuid4().hex[:8]}",
        }
    )
    create_bin(db_session, "BINMQTT2")
    ingestor = TelemetryIngestor(SessionLocal, settings)
    from app.mqtt.subscriber import MqttSubscriber

    subscriber = MqttSubscriber(settings, ingestor)
    subscriber.start()
    try:
        assert wait_until(lambda: subscriber.is_connected)
        publisher.publish("smartwaste/bin/BINMQTT2/status", b'{"ignored": true}', qos=1).wait_for_publish(
            timeout=5
        )
        publisher.publish("other/topic", b"ignored", qos=1).wait_for_publish(timeout=5)
        time.sleep(0.5)
        assert ingestor.metrics.snapshot()["received"] == 0
        assert scalar_count(BinReading) == 0
    finally:
        subscriber.stop()


def test_subscriber_start_is_non_blocking_when_broker_is_unavailable(session_factory):
    """An unavailable broker must never crash the API process at startup."""
    settings = get_settings().model_copy(
        update={
            "mqtt_enabled": True,
            "mqtt_broker_host": "127.0.0.1",
            "mqtt_port": 6399,  # no listener on this port
            "mqtt_client_id": f"smartwaste-test-down-{uuid.uuid4().hex[:8]}",
            "mqtt_keepalive": 5,
        }
    )
    ingestor = TelemetryIngestor(session_factory, settings)
    from app.mqtt.subscriber import MqttSubscriber

    subscriber = MqttSubscriber(settings, ingestor)
    started = time.monotonic()
    subscriber.start()
    assert time.monotonic() - started < 2.0  # start() is non-blocking
    try:
        assert wait_until(lambda: subscriber.status()["last_error"] is not None, timeout=12.0), (
            f"expected a connection error, got status {subscriber.status()}"
        )
        status = subscriber.status()
        assert status["connected"] is False
        assert "fail" in (status["last_error"] or "").lower() or "disconnect" in (
            status["last_error"] or ""
        ).lower() or "refused" in (status["last_error"] or "").lower()
    finally:
        subscriber.stop()
    assert subscriber.is_connected is False


def test_disabled_subscriber_does_not_connect(session_factory):
    settings = get_settings().model_copy(update={"mqtt_enabled": False})
    ingestor = TelemetryIngestor(session_factory, settings)
    from app.mqtt.subscriber import MqttSubscriber

    subscriber = MqttSubscriber(settings, ingestor)
    subscriber.start()
    time.sleep(0.3)
    status = subscriber.status()
    assert status["enabled"] is False
    assert status["connected"] is False
    assert subscriber.is_connected is False
    subscriber.stop()
    assert status["topics"] == ["smartwaste/bin/+/data", "smartwaste/bin/+/alert"]
