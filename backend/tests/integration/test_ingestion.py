"""Integration tests for TelemetryIngestor with a real PostgreSQL database."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select

from app.models import Alert, Bin, BinReading, CollectionRecord
from app.services.ingestion import TelemetryIngestor
from app.utils.classification import BinStatus, SensorStatus
from app.utils.sensor import calculate_fill_percentage
from tests.helpers import create_bin, telemetry_payload


class Clock:
    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> datetime:
        self.now = self.now + timedelta(**kwargs)
        return self.now


@pytest.fixture
def clock():
    return Clock(datetime(2026, 12, 17, 12, 0, tzinfo=UTC))


@pytest.fixture
def ingestor(session_factory, settings, clock):
    return TelemetryIngestor(session_factory, settings, now_fn=clock)


def distance_for_fill(fill: float) -> float:
    # fill = ((depth - distance) / depth) * 100  with depth=30, sensor_min=2.
    return round(30.0 * (1.0 - fill / 100.0), 2)


def send_data(
    ingestor: TelemetryIngestor,
    bin_id: str,
    fill: float | None,
    timestamp: datetime,
    *,
    message_id: str | None = None,
    sensor_status: SensorStatus = SensorStatus.OK,
    distance_cm: float | None = None,
):
    if sensor_status == SensorStatus.OK:
        if distance_cm is None:
            assert fill is not None
            distance_cm = distance_for_fill(fill)
        payload = telemetry_payload(
            bin_id,
            distance_cm=distance_cm,
            timestamp=timestamp,
            message_id=message_id,
            sensor_status=SensorStatus.OK,
        )
    else:
        payload = telemetry_payload(
            bin_id,
            sensor_status=sensor_status,
            timestamp=timestamp,
            message_id=message_id,
        )
    topic = f"smartwaste/bin/{bin_id}/data"
    return ingestor.handle_message(topic, json.dumps(payload).encode())


def send_alert(ingestor: TelemetryIngestor, bin_id: str, payload: dict, topic: str | None = None):
    return ingestor.handle_message(
        topic or f"smartwaste/bin/{bin_id}/alert", json.dumps(payload).encode()
    )


def refresh(db_session, bin_id: str = "BIN001") -> Bin:
    db_session.expire_all()
    row = db_session.scalar(select(Bin).where(Bin.bin_id == bin_id))
    assert row is not None
    return row


def alerts_for(session_factory, bin_id: str = "BIN001") -> list[Alert]:
    with session_factory() as session:
        return list(
            session.scalars(
                select(Alert).where(Alert.bin_id == bin_id).order_by(Alert.id)
            ).all()
        )


def active_alert_types(session_factory, bin_id: str = "BIN001") -> list[str]:
    return [alert.alert_type for alert in alerts_for(session_factory, bin_id) if alert.resolved_at is None]


class TestAcceptedReadings:
    def test_valid_reading_is_stored_and_updates_bin_state(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        result = send_data(ingestor, "BIN001", 55.0, clock.now, message_id="msg-1")

        assert result.outcome == "accepted"
        assert result.bin_id == "BIN001"
        assert result.reading_id is not None
        assert result.alerts_created == 1

        reading = db_session.get(BinReading, result.reading_id)
        assert reading.distance_cm == pytest.approx(13.5, abs=0.01)
        assert reading.raw_distance_cm == pytest.approx(13.5, abs=0.01)
        assert reading.fill_percentage == pytest.approx(55.0, abs=0.01)
        assert reading.sensor_status == "OK"
        assert reading.status == "MONITOR"
        assert reading.temperature == 27.5
        assert reading.recorded_at == clock.now

        bin_row = refresh(db_session)
        assert bin_row.current_fill_percentage == pytest.approx(55.0, abs=0.01)
        assert bin_row.current_status == "MONITOR"
        assert bin_row.current_sensor_status == "OK"
        assert bin_row.last_distance_cm == pytest.approx(13.5, abs=0.01)
        assert bin_row.last_seen_at == clock.now
        assert bin_row.last_reading_at == clock.now
        assert bin_row.last_threshold_status == "MONITOR"

        alerts = alerts_for(session_factory)
        assert [alert.alert_type for alert in alerts] == ["MONITOR"]
        assert alerts[0].acknowledged is False

        metrics = ingestor.metrics.snapshot()
        assert metrics["received"] == 1
        assert metrics["accepted"] == 1

    def test_payload_without_derived_fields_is_accepted(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = telemetry_payload(
            "BIN001", distance_cm=15.0, timestamp=clock.now, include_derived=False
        )
        assert "fill_percentage" not in payload and "status" not in payload
        result = ingestor.ingest_data(json.dumps(payload))
        assert result.outcome == "accepted"
        bin_row = refresh(db_session)
        assert bin_row.current_fill_percentage == pytest.approx(50.0, abs=0.01)
        assert bin_row.current_status == "MONITOR"

    def test_fill_within_one_point_tolerance_is_accepted_and_larger_deviation_rejected(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        payload = telemetry_payload("BIN001", distance_cm=15.0, timestamp=clock.now)
        payload["fill_percentage"] = payload["fill_percentage"] + 0.9
        assert ingestor.ingest_data(json.dumps(payload)).outcome == "accepted"

        clock.advance(seconds=10)
        payload = telemetry_payload("BIN001", distance_cm=14.0, timestamp=clock.now)
        payload["fill_percentage"] = payload["fill_percentage"] + 1.1
        result = ingestor.ingest_data(json.dumps(payload))
        assert result.outcome == "rejected_invalid"
        assert "inconsistent" in (result.reason or "")

    def test_status_inconsistent_with_thresholds_is_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = telemetry_payload(
            "BIN001", distance_cm=15.0, timestamp=clock.now, status=BinStatus.NORMAL
        )
        result = ingestor.ingest_data(json.dumps(payload))
        assert result.outcome == "rejected_invalid"
        assert "status" in (result.reason or "")
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 0
            assert session.scalar(select(func.count(Alert.id))) == 0


class TestRejectedMessages:
    @pytest.mark.parametrize(
        "raw",
        [
            b"",
            b"   ",
            b"not json",
            b"[]",
            b'"text"',
            b"{invalid",
            json.dumps({"bin_id": "BIN001"}).encode(),
            b"x" * 20_000,
        ],
    )
    def test_malformed_payloads_are_rejected_without_side_effects(
        self, ingestor, db_session, session_factory, raw
    ):
        create_bin(db_session)
        result = ingestor.handle_message("smartwaste/bin/BIN001/data", raw)
        assert result.outcome == "rejected_invalid"
        assert result.reason
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 0

    def test_invalid_json_is_rejected_for_str_payload(self, ingestor, db_session, session_factory):
        create_bin(db_session)
        assert ingestor.handle_message("smartwaste/bin/BIN001/data", "{oops").outcome == "rejected_invalid"

    def test_bad_json_values_are_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = telemetry_payload("BIN001", timestamp=clock.now)
        payload["distance_cm"] = "fifteen"
        assert ingestor.ingest_data(json.dumps(payload)).outcome == "rejected_invalid"

    def test_topic_bin_mismatch_is_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = telemetry_payload("BIN002", distance_cm=15.0, timestamp=clock.now)
        result = ingestor.handle_message("smartwaste/bin/BIN001/data", json.dumps(payload))
        assert result.outcome == "rejected_invalid"
        assert "topic" in (result.reason or "")

    def test_topic_outside_schema_is_rejected(self, ingestor):
        result = ingestor.handle_message("smartwaste/bin/BIN001/status", b"{}")
        assert result.outcome == "invalid_topic"
        metrics = ingestor.metrics.snapshot()
        assert metrics["received"] == 1 and metrics["invalid_topic"] == 1

    def test_unknown_bin_is_reported(self, ingestor, clock):
        payload = telemetry_payload("UNKNOWN1", timestamp=clock.now)
        result = ingestor.ingest_data(json.dumps(payload))
        assert result.outcome == "unknown_bin"
        assert ingestor.metrics.snapshot()["unknown_bin"] == 1

    def test_inactive_bin_is_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session, active_status=False)
        result = send_data(ingestor, "BIN001", 50.0, clock.now)
        assert result.outcome == "rejected_invalid"
        assert result.reason == "bin_is_inactive"
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 0

    def test_future_timestamp_beyond_clock_skew_is_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        future = clock.now + timedelta(seconds=301)
        result = send_data(ingestor, "BIN001", 50.0, future)
        assert result.outcome == "rejected_future"
        assert ingestor.metrics.snapshot()["rejected_future"] == 1
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 0
            assert session.scalar(select(func.count(Alert.id))) == 0

    def test_timestamp_within_clock_skew_is_accepted(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        slightly_future = clock.now + timedelta(seconds=300)
        assert send_data(ingestor, "BIN001", 50.0, slightly_future).outcome == "accepted"


class TestDeduplication:
    def test_same_message_id_is_processed_once(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        first = send_data(ingestor, "BIN001", 55.0, clock.now, message_id="dup-1")
        assert first.outcome == "accepted"
        second = send_data(ingestor, "BIN001", 55.0, clock.now, message_id="dup-1")
        assert second.outcome == "duplicate"
        assert second.reason == "duplicate_message"

        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 1
            assert session.scalar(select(func.count(Alert.id))) == 1
        metrics = ingestor.metrics.snapshot()
        assert metrics["received"] == 2
        assert metrics["accepted"] == 1
        assert metrics["duplicate"] == 1

    def test_payload_hash_deduplicates_when_message_id_is_absent(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = telemetry_payload("BIN001", distance_cm=15.0, timestamp=clock.now)
        first = ingestor.ingest_data(json.dumps(payload))
        second = ingestor.ingest_data(json.dumps(payload))
        assert first.outcome == "accepted"
        assert second.outcome == "duplicate"
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 1

    def test_identical_measurement_with_new_message_id_is_a_new_reading(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 55.0, clock.now, message_id="m-1")
        send_data(ingestor, "BIN001", 55.0, clock.now + timedelta(seconds=5), message_id="m-2")
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 2

    def test_concurrent_duplicate_insert_is_mapped_to_duplicate(self, ingestor, db_session, clock, session_factory):
        """A racing duplicate that passes the pre-check hits the unique constraint."""
        import hashlib

        create_bin(db_session)
        payload = telemetry_payload("BIN001", distance_cm=15.0, timestamp=clock.now, message_id="race-1")
        duplicate_key = hashlib.sha256(f"id:BIN001:race-1".encode()).hexdigest()

        original_add = ingestor.filters.add
        raced = {"done": False}

        def racing_add(bin_id: str, value: float) -> float:
            # Simulate a competing consumer committing the same message after this
            # consumer's pre-check but before its INSERT.
            if not raced["done"]:
                raced["done"] = True
                with session_factory() as other:
                    other.add(
                        BinReading(
                            bin_id="BIN001",
                            distance_cm=15.0,
                            raw_distance_cm=15.0,
                            fill_percentage=50.0,
                            sensor_status="OK",
                            status="MONITOR",
                            message_key=duplicate_key,
                            recorded_at=clock.now,
                        )
                    )
                    other.commit()
            return original_add(bin_id, value)

        ingestor.filters.add = racing_add  # type: ignore[method-assign]
        try:
            result = ingestor.ingest_data(json.dumps(payload))
        finally:
            ingestor.filters.add = original_add  # type: ignore[method-assign]
        assert result.outcome == "duplicate"
        assert result.reason == "duplicate_message"
        with session_factory() as session:
            assert session.scalar(select(func.count(BinReading.id))) == 1


class TestFilteringAndClassification:
    def test_isolated_low_fill_outlier_is_suppressed_and_does_not_clear_alerts(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        # Establish a CRITICAL bin (92 % fill -> 2.4 cm distance, inside the
        # configured [2, 35] cm sensor range).
        for index in range(5):
            result = send_data(
                ingestor, "BIN001", 92.0, clock.now + timedelta(seconds=index), message_id=f"crit-{index}"
            )
            assert result.outcome == "accepted"
        clock.advance(seconds=10)
        assert active_alert_types(session_factory) == ["CRITICAL"]
        assert refresh(db_session).current_status == "CRITICAL"

        # One bad echo far from the waste surface (raw fill 0 %).
        outlier_time = clock.now + timedelta(seconds=1)
        outlier = send_data(ingestor, "BIN001", 0.0, outlier_time, message_id="outlier-1")
        assert outlier.outcome == "accepted"

        bin_row = refresh(db_session)
        assert bin_row.current_status == "CRITICAL"
        assert bin_row.current_fill_percentage == pytest.approx(92.0, abs=0.5)
        assert active_alert_types(session_factory) == ["CRITICAL"]
        reading = db_session.get(BinReading, outlier.reading_id)
        assert reading.raw_distance_cm == pytest.approx(30.0, abs=0.01)
        assert reading.distance_cm == pytest.approx(2.4, abs=0.01)  # raw outlier filtered out
        assert reading.fill_percentage > 90.0

    def test_median_filter_smoothes_alternating_noise(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        raw_distances = [16.0, 15.0, 16.0, 15.0, 16.0]
        readings = []
        for index, distance in enumerate(raw_distances):
            timestamp = clock.now + timedelta(seconds=index)
            payload = telemetry_payload("BIN001", distance_cm=distance, timestamp=timestamp, message_id=f"n-{index}")
            result = ingestor.ingest_data(json.dumps(payload))
            assert result.outcome == "accepted"
            readings.append(result.reading_id)
        last = db_session.get(BinReading, readings[-1])
        # median of [16, 15, 16, 15, 16] = 16 -> fill (30-16)/28*100 = 50.0
        assert last.distance_cm == 16.0
        assert last.fill_percentage == pytest.approx(
            calculate_fill_percentage(16.0, 30.0, 2.0, 35.0), abs=0.01
        )
        assert last.raw_distance_cm == 16.0

    def test_filter_window_is_per_bin(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session, "BIN001")
        create_bin(db_session, "BIN002")
        send_data(ingestor, "BIN001", 90.0, clock.now, message_id="a-1")
        send_data(ingestor, "BIN002", 5.0, clock.now, message_id="b-1")
        send_data(ingestor, "BIN002", 5.0, clock.now + timedelta(seconds=1), message_id="b-2")
        assert refresh(db_session, "BIN001").current_fill_percentage == pytest.approx(90.0, abs=0.2)
        assert refresh(db_session, "BIN002").current_fill_percentage == pytest.approx(5.0, abs=0.2)

    def test_threshold_boundaries_create_and_resolve_alerts_through_ingestion(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        counter = 0

        def feed(fill: float):
            nonlocal counter
            # Three readings per band guarantee the 5-sample rolling median moves.
            for _ in range(3):
                counter += 1
                result = send_data(
                    ingestor,
                    "BIN001",
                    fill,
                    clock.now + timedelta(seconds=counter),
                    message_id=f"band-{counter}",
                )
                assert result.outcome == "accepted"

        feed(49.0)
        assert refresh(db_session).current_status == "NORMAL" or refresh(db_session).current_fill_percentage < 50

        feed(55.0)
        assert refresh(db_session).current_fill_percentage == pytest.approx(55.0, abs=0.2)
        assert refresh(db_session).current_status == "MONITOR"
        assert active_alert_types(session_factory) == ["MONITOR"]

        feed(82.0)
        assert refresh(db_session).current_fill_percentage == pytest.approx(82.0, abs=1.5)
        assert refresh(db_session).current_status in ("ALMOST_FULL", "CRITICAL")
        assert "ALMOST_FULL" in active_alert_types(session_factory)

        feed(92.0)
        assert refresh(db_session).current_status == "CRITICAL"
        assert active_alert_types(session_factory) == ["CRITICAL"]

        feed(5.0)
        bin_row = refresh(db_session)
        assert bin_row.current_fill_percentage == pytest.approx(5.0, abs=0.2)
        assert bin_row.current_status == "NORMAL"
        assert active_alert_types(session_factory) == []


class TestSensorErrors:
    def test_sensor_error_reading_is_stored_as_error_not_full_bin(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        result = send_data(
            ingestor, "BIN001", None, clock.now, sensor_status=SensorStatus.NO_ECHO, message_id="err-1"
        )
        assert result.outcome == "accepted"
        reading = db_session.get(BinReading, result.reading_id)
        assert reading.distance_cm is None
        assert reading.raw_distance_cm is None
        assert reading.fill_percentage is None
        assert reading.sensor_status == "NO_ECHO"
        assert reading.status == "OFFLINE"

        bin_row = refresh(db_session)
        assert bin_row.current_status == "OFFLINE"
        assert bin_row.current_sensor_status == "NO_ECHO"
        assert bin_row.current_fill_percentage is None
        assert bin_row.last_distance_cm is None
        assert bin_row.last_threshold_status is None
        assert active_alert_types(session_factory) == ["SENSOR_ERROR"]

        # A second error does not duplicate the alert.
        send_data(
            ingestor,
            "BIN001",
            None,
            clock.now + timedelta(seconds=10),
            sensor_status=SensorStatus.TIMEOUT,
            message_id="err-2",
        )
        assert active_alert_types(session_factory) == ["SENSOR_ERROR"]

    def test_out_of_range_distance_is_recorded_as_error_never_as_full_bin(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        payload = telemetry_payload("BIN001", distance_cm=1.0, timestamp=clock.now, include_derived=False)
        payload["fill_percentage"] = 100.0  # would look full if interpreted
        payload["status"] = "CRITICAL"
        result = ingestor.ingest_data(json.dumps(payload))
        assert result.outcome == "accepted"

        reading = db_session.get(BinReading, result.reading_id)
        assert reading.sensor_status == "OUT_OF_RANGE"
        assert reading.raw_distance_cm == 1.0
        assert reading.distance_cm is None
        assert reading.fill_percentage is None
        assert reading.status == "OFFLINE"

        bin_row = refresh(db_session)
        assert bin_row.current_status == "OFFLINE"
        assert bin_row.current_sensor_status == "OUT_OF_RANGE"
        assert bin_row.current_fill_percentage is None
        assert active_alert_types(session_factory) == ["SENSOR_ERROR"]
        assert all(alert.alert_type != "CRITICAL" for alert in alerts_for(session_factory))

    def test_out_of_range_above_max_is_stored_as_error(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = {
            "bin_id": "BIN001",
            "distance_cm": 35.5,
            "sensor_status": "OK",
            "timestamp": clock.now.isoformat(),
            "message_id": "oor-high",
        }
        result = ingestor.ingest_data(json.dumps(payload))
        assert result.outcome == "accepted"
        reading = db_session.get(BinReading, result.reading_id)
        assert reading.sensor_status == "OUT_OF_RANGE"
        assert reading.raw_distance_cm == 35.5
        assert reading.fill_percentage is None

    def test_error_reading_keeps_threshold_alert_and_recovery_does_not_duplicate(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 92.0, clock.now, message_id="c-1")
        assert active_alert_types(session_factory) == ["CRITICAL"]

        send_data(
            ingestor,
            "BIN001",
            None,
            clock.now + timedelta(seconds=5),
            sensor_status=SensorStatus.TIMEOUT,
            message_id="e-1",
        )
        assert sorted(active_alert_types(session_factory)) == ["CRITICAL", "SENSOR_ERROR"]
        assert refresh(db_session).last_threshold_status == "CRITICAL"

        recovery_time = clock.now + timedelta(seconds=10)
        result = send_data(ingestor, "BIN001", 93.0, recovery_time, message_id="c-2")
        assert result.outcome == "accepted"
        assert active_alert_types(session_factory) == ["CRITICAL"]
        bin_row = refresh(db_session)
        assert bin_row.current_status == "CRITICAL"
        assert bin_row.current_fill_percentage == pytest.approx(93.0, abs=0.2)
        assert result.alerts_created == 0

    def test_historical_error_reading_does_not_change_state(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 60.0, clock.now, message_id="live-1")
        result = send_data(
            ingestor,
            "BIN001",
            None,
            clock.now - timedelta(minutes=5),
            sensor_status=SensorStatus.ERROR,
            message_id="old-err",
        )
        assert result.outcome == "historical"
        reading = db_session.get(BinReading, result.reading_id)
        assert reading.sensor_status == "ERROR"
        assert reading.status == "OFFLINE"
        bin_row = refresh(db_session)
        assert bin_row.current_status == "MONITOR"
        assert bin_row.current_fill_percentage == pytest.approx(60.0, abs=0.2)
        assert active_alert_types(session_factory) == ["MONITOR"]


class TestHistoricalReadings:
    def test_older_reading_is_stored_unfiltered_without_touching_state(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 60.0, clock.now, message_id="live-1")
        send_data(ingestor, "BIN001", 60.0, clock.now + timedelta(seconds=1), message_id="live-2")

        older_time = clock.now - timedelta(minutes=10)
        result = send_data(ingestor, "BIN001", 20.0, older_time, message_id="historical-1")
        assert result.outcome == "historical"
        assert result.reason == "older_than_latest_reading"

        reading = db_session.get(BinReading, result.reading_id)
        assert reading.recorded_at == older_time
        assert reading.fill_percentage == pytest.approx(20.0, abs=0.2)
        assert reading.status == "NORMAL"

        bin_row = refresh(db_session)
        assert bin_row.current_fill_percentage == pytest.approx(60.0, abs=0.2)
        assert bin_row.current_status == "MONITOR"
        assert bin_row.last_reading_at == clock.now + timedelta(seconds=1)
        assert active_alert_types(session_factory) == ["MONITOR"]
        with session_factory() as session:
            assert session.scalar(select(func.count(CollectionRecord.id))) == 0
        # The live median window was not polluted by the old low reading.
        assert ingestor.filters.snapshot("BIN001") == [
            distance_for_fill(60.0),
            distance_for_fill(60.0),
        ]

    def test_historical_reading_can_be_deduplicated(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 60.0, clock.now, message_id="live-1")
        old = clock.now - timedelta(minutes=1)
        assert send_data(ingestor, "BIN001", 20.0, old, message_id="hist-1").outcome == "historical"
        assert send_data(ingestor, "BIN001", 20.0, old, message_id="hist-1").outcome == "duplicate"


class TestCollectionDetection:
    def _fill_bin_to_critical(self, ingestor, clock):
        for index in range(5):
            result = send_data(
                ingestor,
                "BIN001",
                90.0,
                clock.now + timedelta(seconds=index),
                message_id=f"fill-{index}",
            )
            assert result.outcome == "accepted"
        clock.advance(seconds=10)

    def test_collection_drop_records_collection_resolves_alerts_and_resets_filter(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        self._fill_bin_to_critical(ingestor, clock)
        assert active_alert_types(session_factory) == ["CRITICAL"]
        binned = refresh(db_session)
        assert binned.current_fill_percentage == pytest.approx(90.0, abs=0.2)

        outcomes = []
        for index in range(4):
            timestamp = clock.now + timedelta(seconds=index + 1)
            # New fill 10 % after collection.
            result = send_data(ingestor, "BIN001", 10.0, timestamp, message_id=f"low-{index}")
            outcomes.append(result)
            assert result.outcome == "accepted"

        bin_row = refresh(db_session)
        assert bin_row.current_fill_percentage == pytest.approx(10.0, abs=0.2)
        assert bin_row.current_status == "NORMAL"
        assert bin_row.last_threshold_status == "NORMAL"
        assert active_alert_types(session_factory) == []

        with session_factory() as session:
            records = list(session.scalars(select(CollectionRecord)).all())
        assert len(records) == 1
        record = records[0]
        assert record.source == "telemetry_detected"
        assert record.fill_before_percentage == pytest.approx(90.0, abs=0.2)
        assert record.fill_after_percentage == pytest.approx(10.0, abs=0.2)
        assert record.collected_at == clock.now + timedelta(seconds=3)

        # The first two low readings are absorbed by the rolling median; the third
        # flips it and is the reading that reset alerts and created the collection.
        resolved_alerts = alerts_for(session_factory)
        assert len(resolved_alerts) == 1
        assert resolved_alerts[0].resolved_at == clock.now + timedelta(seconds=3)

    def test_small_drop_does_not_create_collection_record_or_resolve_alert(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        for index in range(3):
            send_data(ingestor, "BIN001", 56.0, clock.now + timedelta(seconds=index), message_id=f"m-{index}")
        assert active_alert_types(session_factory) == ["MONITOR"]
        clock.advance(seconds=5)
        # Drop from 56 % to 40 % is 16 pp (< 25 pp threshold): NORMAL would resolve
        # the MONITOR alert via the band transition, but no collection is recorded.
        for index in range(3):
            send_data(ingestor, "BIN001", 40.0, clock.now + timedelta(seconds=index + 1), message_id=f"low-{index}")
        with session_factory() as session:
            assert session.scalar(select(func.count(CollectionRecord.id))) == 0
        assert active_alert_types(session_factory) == []

    def test_drop_to_above_twenty_percent_is_not_treated_as_collection(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        # 80 % (ALMOST_FULL) then drop to 30 % (26 pp? 80-30=50 >=25, but 30 > 20):
        # the alert resolves through the band transition, yet no collection record
        # is fabricated because the bin is clearly not empty.
        for index in range(3):
            send_data(ingestor, "BIN001", 80.0, clock.now + timedelta(seconds=index), message_id=f"hi-{index}")
        clock.advance(seconds=5)
        send_data(ingestor, "BIN001", 30.0, clock.now + timedelta(seconds=1), message_id="mid-1")
        assert ingestor.filters.snapshot("BIN001")[-1] == pytest.approx(
            distance_for_fill(30.0), abs=0.01
        )
        with session_factory() as session:
            assert session.scalar(select(func.count(CollectionRecord.id))) == 0


class TestDeviceAlertTopic:
    def _base(self, clock, **overrides):
        payload = {
            "bin_id": "BIN001",
            "alert_type": "MONITOR",
            "fill_percentage": 60.0,
            "message": "BIN001 reached MONITOR level",
            "sensor_status": "OK",
            "timestamp": clock.now.isoformat(),
            "message_id": "alert-1",
        }
        payload.update(overrides)
        return payload

    def test_matching_device_alert_is_created_once(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 60.0, clock.now, message_id="m-1")
        assert active_alert_types(session_factory) == ["MONITOR"]

        result = send_alert(ingestor, "BIN001", self._base(clock))
        assert result.outcome == "device_alert_deduplicated"

        # Resolve the server alert, then a matching device alert can restore it.
        with session_factory() as session:
            alert = session.scalar(select(Alert))
            alert.resolved_at = clock.now
            session.commit()
        created = send_alert(ingestor, "BIN001", self._base(clock, message_id="alert-2"))
        assert created.outcome == "device_alert_created"
        assert created.alert_id is not None
        assert active_alert_types(session_factory) == ["MONITOR"]

    def test_mismatched_device_alert_is_ignored(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        send_data(ingestor, "BIN001", 60.0, clock.now, message_id="m-1")
        result = send_alert(
            ingestor,
            "BIN001",
            self._base(clock, alert_type="CRITICAL", fill_percentage=95.0, message_id="alert-bad"),
        )
        assert result.outcome == "device_alert_ignored"
        assert active_alert_types(session_factory) == ["MONITOR"]

    def test_offline_device_alert_always_ignored(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        result = send_alert(
            ingestor,
            "BIN001",
            self._base(
                clock,
                alert_type="OFFLINE",
                fill_percentage=None,
                sensor_status="ERROR",
                message="Device offline",
            ),
        )
        assert result.outcome == "device_alert_ignored"
        assert result.reason == "offline_detection_is_server_managed"
        assert alerts_for(session_factory) == []

    def test_invalid_device_alert_messages_are_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        assert ingestor.handle_message("smartwaste/bin/BIN001/alert", b"{}").outcome == "rejected_invalid"
        assert ingestor.handle_message("smartwaste/bin/BIN001/alert", b"not json").outcome == "rejected_invalid"
        payload = self._base(clock)
        payload["alert_type"] = "NORMAL"
        assert send_alert(ingestor, "BIN001", payload).outcome == "rejected_invalid"

    def test_device_alert_topic_mismatch_and_future_timestamp_rejected(self, ingestor, db_session, clock, session_factory):
        create_bin(db_session)
        payload = self._base(clock)
        assert send_alert(ingestor, "BIN001", payload, topic="smartwaste/bin/BIN002/alert").outcome == "rejected_invalid"
        future = (clock.now + timedelta(minutes=10)).isoformat()
        assert send_alert(ingestor, "BIN001", self._base(clock, timestamp=future)).outcome == "rejected_future"

    def test_device_alert_for_unknown_bin_is_ignored(self, ingestor, clock):
        result = send_alert(ingestor, "GHOST01", self._base(clock, bin_id="GHOST01"))
        assert result.outcome == "unknown_bin"

    def test_device_sensor_error_alert_is_created_after_matching_data_error(
        self, ingestor, db_session, clock, session_factory
    ):
        create_bin(db_session)
        send_data(
            ingestor, "BIN001", None, clock.now, sensor_status=SensorStatus.NO_ECHO, message_id="e-1"
        )
        payload = self._base(
            clock,
            alert_type="SENSOR_ERROR",
            fill_percentage=None,
            sensor_status="NO_ECHO",
            message="No echo from sensor",
        )
        result = send_alert(ingestor, "BIN001", payload)
        assert result.outcome == "device_alert_deduplicated"
        assert active_alert_types(session_factory) == ["SENSOR_ERROR"]
