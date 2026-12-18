"""Unit tests for MQTT JSON payload validation and deduplication keys."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from app.schemas.telemetry import AlertPayload, TelemetryPayload
from app.services.ingestion import compute_message_key

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def valid_telemetry(**overrides):
    payload = {
        "bin_id": "BIN001",
        "distance_cm": 12.5,
        "fill_percentage": 58.33,
        "status": "MONITOR",
        "sensor_status": "OK",
        "timestamp": "2026-12-17T12:00:00Z",
        "temperature": 27.5,
        "humidity": 55.0,
        "message_id": "BIN001-msg-0001",
    }
    payload.update(overrides)
    return payload


def valid_alert(**overrides):
    payload = {
        "bin_id": "BIN001",
        "alert_type": "MONITOR",
        "fill_percentage": 58.33,
        "message": "BIN001 reached MONITOR level",
        "sensor_status": "OK",
        "timestamp": "2026-12-17T12:00:00Z",
        "message_id": "BIN001-alert-0001",
    }
    payload.update(overrides)
    return payload


class TestTelemetryPayload:
    def test_accepts_documented_ok_payload(self):
        payload = TelemetryPayload.model_validate(valid_telemetry())
        assert payload.bin_id == "BIN001"
        assert payload.timestamp == NOW
        assert payload.status.value == "MONITOR"

    def test_timestamp_is_normalised_to_utc(self):
        offset_time = "2026-12-17T17:30:00+05:30"
        payload = TelemetryPayload.model_validate(valid_telemetry(timestamp=offset_time))
        assert payload.timestamp == NOW
        assert payload.timestamp.tzinfo == UTC

    def test_derived_fields_may_be_omitted_for_ok_readings(self):
        raw = valid_telemetry()
        del raw["fill_percentage"]
        del raw["status"]
        payload = TelemetryPayload.model_validate(raw)
        assert payload.fill_percentage is None
        assert payload.status is None

    def test_sensor_error_payload_requires_null_measurement(self):
        payload = TelemetryPayload.model_validate(
            valid_telemetry(
                distance_cm=None,
                fill_percentage=None,
                status="OFFLINE",
                sensor_status="NO_ECHO",
            )
        )
        assert payload.sensor_status.value == "NO_ECHO"
        assert payload.distance_cm is None

    @pytest.mark.parametrize(
        "overrides",
        [
            {"distance_cm": None},  # OK status needs a distance
            {"status": "OFFLINE"},  # OK sensor cannot be OFFLINE
            {"timestamp": "2026-12-17T12:00:00"},  # naive timestamp
            {"timestamp": "not-a-timestamp"},
            {"bin_id": "bad id"},
            {"bin_id": ""},
            {"bin_id": "BIN001", "sensor_status": "MISSING"},
            {"fill_percentage": 100.01},
            {"fill_percentage": -0.1},
            {"distance_cm": -1},
            {"distance_cm": 401},
            {"temperature": 126},
            {"temperature": -51},
            {"humidity": 101},
            {"humidity": -1},
            {"message_id": "bad id!"},
            {"message_id": ""},
            {"message_id": "x" * 101},
            {"extra_field": "unexpected"},
        ],
    )
    def test_invalid_payloads_are_rejected(self, overrides):
        with pytest.raises(ValidationError):
            TelemetryPayload.model_validate(valid_telemetry(**overrides))

    def test_missing_required_fields_are_rejected(self):
        for field in ("bin_id", "sensor_status", "timestamp"):
            raw = valid_telemetry()
            del raw[field]
            with pytest.raises(ValidationError):
                TelemetryPayload.model_validate(raw)

    def test_non_ok_sensor_payload_with_distance_is_rejected(self):
        with pytest.raises(ValidationError):
            TelemetryPayload.model_validate(
                valid_telemetry(
                    sensor_status="ERROR", distance_cm=12.5, fill_percentage=None, status="OFFLINE"
                )
            )

    def test_non_ok_sensor_payload_with_threshold_status_is_rejected(self):
        with pytest.raises(ValidationError):
            TelemetryPayload.model_validate(
                valid_telemetry(
                    sensor_status="ERROR",
                    distance_cm=None,
                    fill_percentage=None,
                    status="CRITICAL",
                )
            )

    def test_non_ok_sensor_payload_may_omit_status(self):
        payload = TelemetryPayload.model_validate(
            valid_telemetry(
                sensor_status="ERROR", distance_cm=None, fill_percentage=None, status=None
            )
        )
        assert payload.status is None

    @pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
    def test_non_finite_json_numbers_are_rejected(self, value):
        raw = json.dumps(valid_telemetry()).replace("12.5", value)
        with pytest.raises(ValidationError):
            TelemetryPayload.model_validate(json.loads(raw))


class TestAlertPayload:
    def test_valid_threshold_alert(self):
        payload = AlertPayload.model_validate(valid_alert())
        assert payload.alert_type.value == "MONITOR"

    def test_valid_sensor_error_alert(self):
        payload = AlertPayload.model_validate(
            valid_alert(
                alert_type="SENSOR_ERROR",
                fill_percentage=None,
                sensor_status="NO_ECHO",
                message="Sensor unavailable",
            )
        )
        assert payload.alert_type.value == "SENSOR_ERROR"

    @pytest.mark.parametrize(
        "overrides",
        [
            {"alert_type": "NORMAL"},
            {"alert_type": "UNKNOWN"},
            {"fill_percentage": None},
            {"alert_type": "CRITICAL", "sensor_status": "ERROR"},
            {"alert_type": "OFFLINE", "fill_percentage": 10.0},
            {"message": ""},
            {"message": "x" * 501},
            {"timestamp": "2026-12-17T12:00:00"},
            {"bin_id": "bad id"},
            {"extra": 1},
        ],
    )
    def test_invalid_alert_payloads_are_rejected(self, overrides):
        with pytest.raises(ValidationError):
            AlertPayload.model_validate(valid_alert(**overrides))


class TestMessageKey:
    def test_explicit_message_id_is_deterministic(self):
        first = TelemetryPayload.model_validate(valid_telemetry())
        second = TelemetryPayload.model_validate(valid_telemetry())
        assert compute_message_key(first) == compute_message_key(second)
        assert len(compute_message_key(first)) == 64

    def test_same_message_id_on_different_bins_differs(self):
        first = TelemetryPayload.model_validate(valid_telemetry(bin_id="BIN001"))
        second = TelemetryPayload.model_validate(valid_telemetry(bin_id="BIN002"))
        assert compute_message_key(first) != compute_message_key(second)

    def test_payload_hash_fallback_is_stable_without_message_id(self):
        raw = valid_telemetry()
        del raw["message_id"]
        first = TelemetryPayload.model_validate(raw)
        second = TelemetryPayload.model_validate(raw)
        assert compute_message_key(first) == compute_message_key(second)

    def test_payload_hash_changes_when_measurement_changes(self):
        raw = valid_telemetry()
        del raw["message_id"]
        first = TelemetryPayload.model_validate(raw)
        changed = dict(raw, distance_cm=14.0, fill_percentage=53.33)
        second = TelemetryPayload.model_validate(changed)
        assert compute_message_key(first) != compute_message_key(second)

    def test_timezone_equivalent_timestamps_give_same_payload_hash(self):
        raw = valid_telemetry()
        del raw["message_id"]
        first = TelemetryPayload.model_validate(raw)
        shifted = dict(raw, timestamp="2026-12-17T17:30:00+05:30")
        second = TelemetryPayload.model_validate(shifted)
        assert compute_message_key(first) == compute_message_key(second)

    def test_timestamp_validation_against_now(self):
        future = (NOW + timedelta(seconds=301)).isoformat()
        payload = TelemetryPayload.model_validate(valid_telemetry(timestamp=future))
        assert payload.timestamp > NOW + timedelta(seconds=300)

    def test_aware_timezone_with_named_zone_is_accepted(self):
        ist = timezone(timedelta(hours=5, minutes=30))
        timestamp = datetime(2026, 12, 17, 17, 30, tzinfo=ist).isoformat()
        payload = TelemetryPayload.model_validate(valid_telemetry(timestamp=timestamp))
        assert payload.timestamp == NOW
