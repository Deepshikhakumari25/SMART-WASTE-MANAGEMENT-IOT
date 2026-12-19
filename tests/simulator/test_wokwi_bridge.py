"""Unit tests for the hardened Wokwi -> local MQTT bridge (no network)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SIMULATOR = ROOT / "simulator"
if str(SIMULATOR) not in sys.path:
    sys.path.insert(0, str(SIMULATOR))

import wokwi_mqtt_bridge as bridge  # noqa: E402

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
BIN = "BINWOKWI1"


def clock() -> datetime:
    return NOW


def config(**overrides) -> bridge.BridgeConfig:
    values = {
        "source_host": "broker.hivemq.com",
        "source_port": 1883,
        "target_host": "localhost",
        "target_port": 1883,
        "allowed_bins": frozenset({BIN}),
    }
    values.update(overrides)
    return bridge.BridgeConfig(**values)


def telemetry(bin_id: str = BIN, **overrides) -> bytes:
    payload = {
        "bin_id": bin_id,
        "distance_cm": 18.5,
        "fill_percentage": 53.75,
        "status": "MONITOR",
        "sensor_status": "OK",
        "timestamp": NOW.isoformat().replace("+00:00", "Z"),
        "message_id": f"wokwi-{bin_id}-1",
    }
    payload.update(overrides)
    return json.dumps(payload).encode()


def alert(bin_id: str = BIN, **overrides) -> bytes:
    payload = {
        "bin_id": bin_id,
        "alert_type": "MONITOR",
        "fill_percentage": 53.75,
        "message": f"{bin_id} reached MONITOR level at 53.75% fill",
        "sensor_status": "OK",
        "timestamp": NOW.isoformat().replace("+00:00", "Z"),
        "message_id": f"wokwi-alert-{bin_id}-1",
    }
    payload.update(overrides)
    return json.dumps(payload).encode()


def validator(**kwargs) -> bridge.BridgeValidator:
    options = {"clock": clock}
    options.update(kwargs)
    return bridge.BridgeValidator(frozenset({BIN}), **options)


class FakeInfo:
    def __init__(self, rc: int) -> None:
        self.rc = rc


class FakeTarget:
    def __init__(self, rc: int = 0) -> None:
        self.rc = rc
        self.published: list[tuple[str, bytes, int]] = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, payload, qos))
        return FakeInfo(self.rc)


class TestValidateConfig:
    def test_valid_config_is_returned(self):
        assert bridge.validate_config(config()).source_host == "broker.hivemq.com"

    def test_identical_source_and_target_are_rejected(self):
        with pytest.raises(ValueError, match="loop"):
            bridge.validate_config(
                config(source_host="localhost", source_port=1883, target_host="localhost", target_port=1883)
            )

    @pytest.mark.parametrize(
        "overrides",
        [
            {"source_port": 0},
            {"target_port": 70000},
            {"source_host": "  "},
            {"target_host": ""},
            {"allowed_bins": frozenset()},
            {"allowed_bins": frozenset({"bad bin"})},
        ],
    )
    def test_invalid_values_are_rejected(self, overrides):
        with pytest.raises(ValueError):
            bridge.validate_config(config(**overrides))

    def test_allowed_bins_are_parsed(self):
        assert bridge.parse_allowed_bins(" A, B ,, ") == frozenset({"A", "B"})
        assert bridge.parse_allowed_bins("") == frozenset()
        assert bridge.parse_allowed_bins(None) == frozenset()


class TestTopicFiltering:
    @pytest.mark.parametrize(
        "topic",
        ["smartwaste/bin/BIN001/data", "smartwaste/bin/BIN_WOKWI-1/alert"],
    )
    def test_project_topics_are_accepted(self, topic):
        assert bridge.is_smartwaste_topic(topic)

    @pytest.mark.parametrize(
        "topic",
        [
            "other/topic",
            "smartwaste/bin/BIN001/status",
            "smartwaste/bin//data",
            "smartwaste/bin/BIN 001/data",
            "smartwaste/bin/BIN001/data/extra",
            "",
            None,
        ],
    )
    def test_foreign_topics_are_rejected(self, topic):
        assert bridge.is_smartwaste_topic(topic) is False  # type: ignore[arg-type]


class TestBridgeValidator:
    def test_valid_telemetry_is_accepted(self):
        message, reason = validator().validate(f"smartwaste/bin/{BIN}/data", telemetry())
        assert reason == "ok"
        assert message is not None
        assert message.bin_id == BIN
        assert message.kind == "data"
        assert message.message_id == f"wokwi-{BIN}-1"

    def test_valid_alert_is_accepted(self):
        message, reason = validator().validate(f"smartwaste/bin/{BIN}/alert", alert())
        assert reason == "ok"
        assert message is not None and message.kind == "alert"

    @pytest.mark.parametrize(
        "topic,payload,expected",
        [
            ("other/topic", telemetry(), "invalid_topic"),
            ("smartwaste/bin/BIN999/data", telemetry(), "bin_not_allowed"),
            (f"smartwaste/bin/{BIN}/data", b"", "empty_payload"),
            (f"smartwaste/bin/{BIN}/data", b"x" * 2000, "payload_too_large"),
            (f"smartwaste/bin/{BIN}/data", b"{broken", "schema_invalid"),
            (f"smartwaste/bin/{BIN}/data", telemetry(unexpected_field=1), "schema_invalid"),
            (f"smartwaste/bin/{BIN}/data", telemetry(fill_percentage=150), "schema_invalid"),
            (
                f"smartwaste/bin/{BIN}/data",
                telemetry(sensor_status="NO_ECHO"),
                "schema_invalid",
            ),
            (f"smartwaste/bin/{BIN}/data", telemetry(bin_id="BIN001"), "bin_mismatch"),
            (f"smartwaste/bin/{BIN}/data", telemetry(message_id=None), "missing_message_id"),
            (
                f"smartwaste/bin/{BIN}/data",
                telemetry(timestamp=(NOW - timedelta(hours=2)).isoformat()),
                "timestamp_out_of_window",
            ),
            (
                f"smartwaste/bin/{BIN}/data",
                telemetry(timestamp=(NOW + timedelta(minutes=10)).isoformat()),
                "timestamp_out_of_window",
            ),
        ],
    )
    def test_invalid_messages_are_rejected(self, topic, payload, expected):
        message, reason = validator().validate(topic, payload)
        assert message is None
        assert reason == expected

    def test_duplicates_are_rejected(self):
        instance = validator()
        topic = f"smartwaste/bin/{BIN}/data"
        assert instance.validate(topic, telemetry())[1] == "ok"
        message, reason = instance.validate(topic, telemetry())
        assert message is None
        assert reason == "duplicate"

    def test_same_message_id_on_another_bin_is_a_separate_message(self):
        instance = validator()
        assert instance.validate(f"smartwaste/bin/{BIN}/data", telemetry())[1] == "ok"

    def test_rate_limit_is_per_bin(self):
        instance = validator(rate_limit_per_minute=2)
        topic = f"smartwaste/bin/{BIN}/data"
        for index in range(2):
            assert instance.validate(topic, telemetry(message_id=f"m-{index}"))[1] == "ok"
        message, reason = instance.validate(topic, telemetry(message_id="m-3"))
        assert message is None
        assert reason == "rate_limited"

    def test_seen_cache_is_bounded(self):
        instance = validator(seen_limit=2)
        topic = f"smartwaste/bin/{BIN}/data"
        for index in range(3):
            assert instance.validate(topic, telemetry(message_id=f"m-{index}"))[1] == "ok"
        # The oldest key was evicted, so it is not treated as a duplicate anymore.
        assert instance.validate(topic, telemetry(message_id="m-0"))[1] == "ok"

    @pytest.mark.parametrize(
        "kwargs",
        [
            {"max_age_seconds": 0},
            {"max_future_seconds": -1},
            {"rate_limit_per_minute": 0},
            {"seen_limit": 0},
        ],
    )
    def test_invalid_limits_are_rejected(self, kwargs):
        with pytest.raises(ValueError):
            validator(**kwargs)


class TestForwardMessage:
    def test_valid_message_is_republished(self):
        target = FakeTarget()
        forwarded, reason = bridge.forward_message(
            target, validator(), f"smartwaste/bin/{BIN}/data", telemetry()
        )
        assert (forwarded, reason) == (True, "ok")
        assert target.published[0][0] == f"smartwaste/bin/{BIN}/data"
        assert target.published[0][2] == 0

    def test_invalid_message_is_not_published(self):
        target = FakeTarget()
        forwarded, reason = bridge.forward_message(
            target, validator(), "smartwaste/bin/BIN999/data", telemetry()
        )
        assert (forwarded, reason) == (False, "bin_not_allowed")
        assert target.published == []

    def test_publish_failure_is_reported(self):
        target = FakeTarget(rc=4)  # MQTT_ERR_NO_CONN
        forwarded, reason = bridge.forward_message(
            target, validator(), f"smartwaste/bin/{BIN}/data", telemetry()
        )
        assert (forwarded, reason) == (False, "publish_failed")


class TestClientCredentials:
    def test_credentials_are_applied_when_configured(self, monkeypatch):
        captured = {}

        def fake_username_pw_set(self, username, password=None):
            captured["username"] = username
            captured["password"] = password

        monkeypatch.setattr(bridge.mqtt.Client, "username_pw_set", fake_username_pw_set)
        bridge.build_source_client(
            config(source_username="user", source_password="pw")
        )
        assert captured == {"username": "user", "password": "pw"}

    def test_no_credentials_means_no_auth_call(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            bridge.mqtt.Client, "username_pw_set", lambda *args, **kwargs: calls.append(args)
        )
        bridge.build_target_client(config())
        assert calls == []
