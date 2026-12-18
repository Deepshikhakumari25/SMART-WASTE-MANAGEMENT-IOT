"""Telemetry ingestion pipeline.

Consumes MQTT payloads and performs, in order:
topic validation -> JSON/schema validation -> bin lookup -> freshness/dedup check
-> range validation -> rolling median filtering -> fill/status classification
-> persistence -> alert transitions -> collection auto-detection.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Bin, BinReading, CollectionRecord
from app.mqtt.topics import parse_topic
from app.schemas.telemetry import AlertPayload, TelemetryPayload
from app.services.alerts import (
    apply_sensor_error_alerts,
    apply_valid_reading_alerts,
    reconcile_device_alert,
)
from app.services.metrics import IngestionMetrics
from app.utils.classification import (
    BinStatus,
    CollectionSource,
    SensorStatus,
    classify_fill,
)
from app.utils.sensor import (
    OutOfRangeError,
    SensorReadingError,
    calculate_fill_percentage,
    median_filter,
)
from app.utils.time import utc_now

logger = logging.getLogger(__name__)

MAX_PAYLOAD_BYTES = 16_384
FILL_CONSISTENCY_TOLERANCE_PP = 1.0


@dataclass(frozen=True)
class IngestResult:
    outcome: str
    bin_id: str | None = None
    reading_id: int | None = None
    alert_id: int | None = None
    reason: str | None = None
    alerts_created: int = 0


class RollingMedianFilter:
    """Per-bin rolling median over the latest valid raw distance readings."""

    def __init__(self, window_size: int) -> None:
        if window_size < 1:
            raise ValueError("window_size must be at least 1")
        self.window_size = window_size
        self._windows: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def add(self, bin_id: str, value: float) -> float:
        with self._lock:
            window = self._windows.get(bin_id)
            if window is None:
                window = deque(maxlen=self.window_size)
                self._windows[bin_id] = window
            window.append(float(value))
            return median_filter(list(window))

    def reset(self, bin_id: str) -> None:
        with self._lock:
            self._windows.pop(bin_id, None)

    def clear(self) -> None:
        with self._lock:
            self._windows.clear()

    def snapshot(self, bin_id: str) -> list[float]:
        with self._lock:
            return list(self._windows.get(bin_id, ()))


def compute_message_key(payload: TelemetryPayload) -> str:
    """Deterministic deduplication key for a telemetry payload.

    Uses the explicit ``message_id`` when supplied, otherwise a canonical hash of
    the measurement fields so QoS 1 redelivery is idempotent even without IDs.
    """
    if payload.message_id:
        basis = f"id:{payload.bin_id}:{payload.message_id}"
    else:
        canonical = {
            "bin_id": payload.bin_id,
            "distance_cm": payload.distance_cm,
            "sensor_status": payload.sensor_status.value,
            "timestamp": payload.timestamp.astimezone(UTC).isoformat(),
            "temperature": payload.temperature,
            "humidity": payload.humidity,
        }
        basis = "payload:" + json.dumps(
            canonical, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()


def _decode_payload(raw: bytes | str) -> dict[str, Any]:
    if isinstance(raw, bytes):
        if len(raw) > MAX_PAYLOAD_BYTES:
            raise ValueError("payload exceeds maximum size")
        text = raw.decode("utf-8")
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValueError("payload exceeds maximum size")
        text = raw
    else:
        raise ValueError("payload must be bytes or str")
    if not text.strip():
        raise ValueError("payload is empty")
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("payload must be a JSON object")
    return data


def _validation_reason(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        parts: list[str] = []
        for error in exc.errors()[:4]:
            location = ".".join(str(item) for item in error.get("loc", ())) or "payload"
            parts.append(f"{location}: {error.get('msg', 'invalid value')}")
        return "; ".join(parts)
    return str(exc)


class TelemetryIngestor:
    """Validates and persists MQTT data and alert messages."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        settings: Settings,
        *,
        metrics: IngestionMetrics | None = None,
        now_fn: Callable[[], datetime] = utc_now,
        filters: RollingMedianFilter | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._metrics = metrics or IngestionMetrics()
        self._now = now_fn
        self._filters = filters or RollingMedianFilter(settings.sensor_median_window)

    @property
    def metrics(self) -> IngestionMetrics:
        return self._metrics

    @property
    def filters(self) -> RollingMedianFilter:
        return self._filters

    # ------------------------------------------------------------------ helpers
    def _result(
        self,
        outcome: str,
        *,
        bin_id: str | None = None,
        reading_id: int | None = None,
        alert_id: int | None = None,
        reason: str | None = None,
        alerts_created: int = 0,
    ) -> IngestResult:
        self._metrics.record_outcome(outcome)
        return IngestResult(
            outcome=outcome,
            bin_id=bin_id,
            reading_id=reading_id,
            alert_id=alert_id,
            reason=reason,
            alerts_created=alerts_created,
        )

    # ------------------------------------------------------------ public entry
    def handle_message(self, topic: str, raw_payload: bytes | str) -> IngestResult:
        """Handle a raw MQTT message received on a subscribed topic filter."""
        topic_info = parse_topic(topic)
        if topic_info is None:
            self._metrics.increment("received")
            logger.warning(
                "mqtt_message_invalid_topic",
                extra={"event": "mqtt_message_invalid_topic", "topic": str(topic)[:120]},
            )
            return self._result("invalid_topic", reason="topic_does_not_match_smartwaste_bin_schema")
        if topic_info.kind == "data":
            return self.ingest_data(raw_payload, topic_bin_id=topic_info.bin_id)
        return self.ingest_alert(raw_payload, topic_bin_id=topic_info.bin_id)

    def ingest_data(
        self, raw_payload: bytes | str, *, topic_bin_id: str | None = None
    ) -> IngestResult:
        self._metrics.increment("received")
        try:
            return self._ingest_data(raw_payload, topic_bin_id=topic_bin_id)
        except Exception as exc:  # pragma: no cover - defensive boundary
            logger.exception(
                "telemetry_processing_error",
                extra={"event": "telemetry_processing_error", "error": type(exc).__name__},
            )
            return self._result("processing_error", reason=type(exc).__name__)

    def ingest_alert(
        self, raw_payload: bytes | str, *, topic_bin_id: str | None = None
    ) -> IngestResult:
        self._metrics.increment("received")
        try:
            return self._ingest_alert(raw_payload, topic_bin_id=topic_bin_id)
        except Exception as exc:  # pragma: no cover - defensive boundary
            logger.exception(
                "device_alert_processing_error",
                extra={"event": "device_alert_processing_error", "error": type(exc).__name__},
            )
            return self._result("processing_error", reason=type(exc).__name__)

    # ------------------------------------------------------------- data ingest
    def _ingest_data(
        self, raw_payload: bytes | str, *, topic_bin_id: str | None
    ) -> IngestResult:
        try:
            data = _decode_payload(raw_payload)
            payload = TelemetryPayload.model_validate(data)
        except (ValueError, ValidationError, UnicodeDecodeError) as exc:
            reason = _validation_reason(exc)
            logger.warning(
                "telemetry_rejected_invalid",
                extra={"event": "telemetry_rejected_invalid", "reason": reason[:400]},
            )
            return self._result("rejected_invalid", reason=reason[:400])

        if topic_bin_id is not None and payload.bin_id != topic_bin_id:
            reason = "topic bin_id does not match payload bin_id"
            logger.warning(
                "telemetry_rejected_invalid",
                extra={
                    "event": "telemetry_rejected_invalid",
                    "bin_id": payload.bin_id,
                    "reason": reason,
                },
            )
            return self._result("rejected_invalid", bin_id=payload.bin_id, reason=reason)

        now = self._now().astimezone(UTC)
        if payload.timestamp > now + timedelta(seconds=self._settings.max_clock_skew_seconds):
            reason = "timestamp is too far in the future"
            logger.warning(
                "telemetry_rejected_future",
                extra={"event": "telemetry_rejected_future", "bin_id": payload.bin_id},
            )
            return self._result("rejected_future", bin_id=payload.bin_id, reason=reason)

        with self._session_factory() as session:
            bin_row = session.scalar(select(Bin).where(Bin.bin_id == payload.bin_id))
            if bin_row is None:
                logger.warning(
                    "telemetry_unknown_bin",
                    extra={"event": "telemetry_unknown_bin", "bin_id": payload.bin_id},
                )
                return self._result(
                    "unknown_bin", bin_id=payload.bin_id, reason="bin_not_registered"
                )
            if not bin_row.active_status:
                return self._result(
                    "rejected_invalid", bin_id=payload.bin_id, reason="bin_is_inactive"
                )

            message_key = compute_message_key(payload)
            duplicate_id = session.scalar(
                select(BinReading.id).where(BinReading.message_key == message_key)
            )
            if duplicate_id is not None:
                logger.info(
                    "telemetry_duplicate",
                    extra={
                        "event": "telemetry_duplicate",
                        "bin_id": payload.bin_id,
                        "existing_reading_id": duplicate_id,
                    },
                )
                return self._result("duplicate", bin_id=payload.bin_id, reason="duplicate_message")

            if payload.sensor_status != SensorStatus.OK:
                return self._store_error_reading(
                    session,
                    bin_row,
                    payload,
                    message_key,
                    now=now,
                    sensor_status=payload.sensor_status.value,
                    raw_distance_cm=None,
                    reason=f"sensor_reported_{payload.sensor_status.value.lower()}",
                )

            # sensor_status == OK, so schema validation guarantees distance_cm.
            assert payload.distance_cm is not None
            raw_distance = float(payload.distance_cm)
            try:
                raw_fill = calculate_fill_percentage(
                    raw_distance,
                    bin_row.bin_depth_cm,
                    bin_row.sensor_min_cm,
                    bin_row.sensor_max_cm,
                )
            except OutOfRangeError:
                # Rejected as a measurement; stored only as a sensor-error event
                # so it can never be interpreted as a full bin.
                logger.warning(
                    "telemetry_distance_out_of_range",
                    extra={
                        "event": "telemetry_distance_out_of_range",
                        "bin_id": bin_row.bin_id,
                        "raw_distance_cm": raw_distance,
                    },
                )
                return self._store_error_reading(
                    session,
                    bin_row,
                    payload,
                    message_key,
                    now=now,
                    sensor_status=SensorStatus.OUT_OF_RANGE.value,
                    raw_distance_cm=raw_distance,
                    reason="distance_out_of_range",
                )
            except ValueError as exc:
                logger.error(
                    "telemetry_bin_configuration_invalid",
                    extra={"event": "telemetry_bin_configuration_invalid", "bin_id": bin_row.bin_id},
                )
                return self._result(
                    "processing_error",
                    bin_id=bin_row.bin_id,
                    reason=f"invalid bin configuration: {exc}",
                )

            if (
                payload.fill_percentage is not None
                and abs(payload.fill_percentage - raw_fill) > FILL_CONSISTENCY_TOLERANCE_PP
            ):
                reason = "fill_percentage is inconsistent with distance_cm and bin depth"
                return self._result("rejected_invalid", bin_id=bin_row.bin_id, reason=reason)

            raw_status = classify_fill(raw_fill)
            if payload.status is not None and payload.status != raw_status:
                reason = "status is inconsistent with distance_cm and thresholds"
                return self._result("rejected_invalid", bin_id=bin_row.bin_id, reason=reason)

            # Late-arriving history is stored verbatim (unfiltered) and must not
            # touch the live median window, bin state or alert state.
            if bin_row.last_reading_at is not None and payload.timestamp < bin_row.last_reading_at:
                historical_status = classify_fill(raw_fill)
                reading = BinReading(
                    bin_id=bin_row.bin_id,
                    distance_cm=raw_distance,
                    raw_distance_cm=raw_distance,
                    fill_percentage=raw_fill,
                    temperature=payload.temperature,
                    humidity=payload.humidity,
                    sensor_status=SensorStatus.OK.value,
                    status=historical_status.value,
                    message_key=message_key,
                    recorded_at=payload.timestamp,
                )
                session.add(reading)
                try:
                    session.flush()
                except IntegrityError:
                    session.rollback()
                    return self._result(
                        "duplicate", bin_id=payload.bin_id, reason="duplicate_message"
                    )
                session.commit()
                logger.info(
                    "telemetry_historical_stored",
                    extra={
                        "event": "telemetry_historical_stored",
                        "bin_id": bin_row.bin_id,
                        "reading_id": reading.id,
                        "status": historical_status.value,
                        "fill_percentage": raw_fill,
                    },
                )
                return self._result(
                    "historical",
                    bin_id=bin_row.bin_id,
                    reading_id=reading.id,
                    reason="older_than_latest_reading",
                )

            try:
                filtered_distance = self._filters.add(bin_row.bin_id, raw_distance)
                filtered_fill = calculate_fill_percentage(
                    filtered_distance,
                    bin_row.bin_depth_cm,
                    bin_row.sensor_min_cm,
                    bin_row.sensor_max_cm,
                )
            except SensorReadingError as exc:  # pragma: no cover - defensive
                return self._result(
                    "processing_error", bin_id=bin_row.bin_id, reason=f"filtering_error: {exc}"
                )

            # A confirmed large drop in the filtered fill (typically a collection)
            # starts a fresh median window so old high samples do not delay the
            # alert reset. Because the median suppresses isolated low outliers, a
            # single bad echo can never empty a bin or clear its alerts on its own.
            drop_threshold = self._settings.collection_drop_threshold_percentage
            previous_filtered_fill = bin_row.current_fill_percentage
            confirmed_drop = (
                previous_filtered_fill is not None
                and (previous_filtered_fill - filtered_fill) >= drop_threshold
                and filtered_fill <= 20.0
            )
            if confirmed_drop:
                self._filters.reset(bin_row.bin_id)
                filtered_distance = self._filters.add(bin_row.bin_id, raw_distance)
                filtered_fill = calculate_fill_percentage(
                    filtered_distance,
                    bin_row.bin_depth_cm,
                    bin_row.sensor_min_cm,
                    bin_row.sensor_max_cm,
                )

            final_status = classify_fill(filtered_fill)

            reading = BinReading(
                bin_id=bin_row.bin_id,
                distance_cm=filtered_distance,
                raw_distance_cm=raw_distance,
                fill_percentage=filtered_fill,
                temperature=payload.temperature,
                humidity=payload.humidity,
                sensor_status=SensorStatus.OK.value,
                status=final_status.value,
                message_key=message_key,
                recorded_at=payload.timestamp,
            )
            session.add(reading)
            try:
                session.flush()
            except IntegrityError:
                session.rollback()
                return self._result("duplicate", bin_id=payload.bin_id, reason="duplicate_message")

            previous_fill = bin_row.current_fill_percentage
            collection_created = False
            if (
                previous_fill is not None
                and (previous_fill - filtered_fill) >= drop_threshold
                and filtered_fill <= 20.0
            ):
                session.add(
                    CollectionRecord(
                        bin_id=bin_row.bin_id,
                        collected_at=payload.timestamp,
                        fill_before_percentage=previous_fill,
                        fill_after_percentage=filtered_fill,
                        collected_by=None,
                        notes="Automatically detected from a telemetry fill drop",
                        source=CollectionSource.TELEMETRY_DETECTED.value,
                    )
                )
                collection_created = True

            created_alerts = apply_valid_reading_alerts(
                session, bin_row, final_status, filtered_fill, payload.timestamp
            )
            bin_row.current_fill_percentage = filtered_fill
            bin_row.current_status = final_status.value
            bin_row.current_sensor_status = SensorStatus.OK.value
            bin_row.last_distance_cm = filtered_distance
            bin_row.last_seen_at = now
            bin_row.last_reading_at = payload.timestamp
            session.commit()

            logger.info(
                "telemetry_accepted",
                extra={
                    "event": "telemetry_accepted",
                    "bin_id": bin_row.bin_id,
                    "reading_id": reading.id,
                    "raw_distance_cm": raw_distance,
                    "filtered_distance_cm": filtered_distance,
                    "fill_percentage": filtered_fill,
                    "status": final_status.value,
                    "alerts_created": len(created_alerts),
                    "collection_detected": collection_created,
                },
            )
            return self._result(
                "accepted",
                bin_id=bin_row.bin_id,
                reading_id=reading.id,
                alerts_created=len(created_alerts),
            )

    def _store_error_reading(
        self,
        session: Session,
        bin_row: Bin,
        payload: TelemetryPayload,
        message_key: str,
        *,
        now: datetime,
        sensor_status: str,
        raw_distance_cm: float | None,
        reason: str,
    ) -> IngestResult:
        is_historical = (
            bin_row.last_reading_at is not None and payload.timestamp < bin_row.last_reading_at
        )
        reading = BinReading(
            bin_id=bin_row.bin_id,
            distance_cm=None,
            raw_distance_cm=raw_distance_cm,
            fill_percentage=None,
            temperature=payload.temperature,
            humidity=payload.humidity,
            sensor_status=sensor_status,
            status=BinStatus.OFFLINE.value,
            message_key=message_key,
            recorded_at=payload.timestamp,
        )
        session.add(reading)
        try:
            session.flush()
        except IntegrityError:
            session.rollback()
            return self._result("duplicate", bin_id=payload.bin_id, reason="duplicate_message")

        if not is_historical:
            apply_sensor_error_alerts(session, bin_row, sensor_status, payload.timestamp)
            bin_row.current_status = BinStatus.OFFLINE.value
            bin_row.current_sensor_status = sensor_status
            bin_row.current_fill_percentage = None
            bin_row.last_distance_cm = None
            bin_row.last_seen_at = now
            bin_row.last_reading_at = payload.timestamp
            # A fresh window is required after recovery so a collection that
            # happened during the fault is not hidden by pre-fault samples.
            self._filters.reset(bin_row.bin_id)
        session.commit()

        logger.warning(
            "telemetry_sensor_error",
            extra={
                "event": "telemetry_sensor_error",
                "bin_id": bin_row.bin_id,
                "reading_id": reading.id,
                "sensor_status": sensor_status,
                "historical": is_historical,
            },
        )
        return self._result(
            "historical" if is_historical else "accepted",
            bin_id=payload.bin_id,
            reading_id=reading.id,
            reason=reason if not is_historical else "historical_error_reading",
        )

    # ------------------------------------------------------------- alert topic
    def _ingest_alert(
        self, raw_payload: bytes | str, *, topic_bin_id: str | None
    ) -> IngestResult:
        try:
            data = _decode_payload(raw_payload)
            payload = AlertPayload.model_validate(data)
        except (ValueError, ValidationError, UnicodeDecodeError) as exc:
            reason = _validation_reason(exc)
            logger.warning(
                "device_alert_rejected_invalid",
                extra={"event": "device_alert_rejected_invalid", "reason": reason[:400]},
            )
            return self._result("rejected_invalid", reason=reason[:400])

        if topic_bin_id is not None and payload.bin_id != topic_bin_id:
            return self._result(
                "rejected_invalid",
                bin_id=payload.bin_id,
                reason="topic bin_id does not match payload bin_id",
            )

        now = self._now().astimezone(UTC)
        if payload.timestamp > now + timedelta(seconds=self._settings.max_clock_skew_seconds):
            return self._result(
                "rejected_future", bin_id=payload.bin_id, reason="timestamp is too far in the future"
            )

        with self._session_factory() as session:
            bin_row = session.scalar(select(Bin).where(Bin.bin_id == payload.bin_id))
            if bin_row is None:
                return self._result(
                    "unknown_bin", bin_id=payload.bin_id, reason="bin_not_registered"
                )
            if not bin_row.active_status:
                return self._result(
                    "rejected_invalid", bin_id=payload.bin_id, reason="bin_is_inactive"
                )

            outcome, alert, reason = reconcile_device_alert(session, bin_row, payload, now=now)
            if outcome == "ignored":
                logger.info(
                    "device_alert_ignored",
                    extra={
                        "event": "device_alert_ignored",
                        "bin_id": payload.bin_id,
                        "alert_type": payload.alert_type.value,
                        "reason": reason,
                    },
                )
                return self._result(
                    "device_alert_ignored", bin_id=payload.bin_id, reason=reason
                )

            session.commit()
            if outcome == "created":
                logger.info(
                    "device_alert_created",
                    extra={
                        "event": "device_alert_created",
                        "bin_id": payload.bin_id,
                        "alert_type": payload.alert_type.value,
                        "alert_id": alert.id if alert else None,
                    },
                )
                return self._result(
                    "device_alert_created",
                    bin_id=payload.bin_id,
                    alert_id=alert.id if alert else None,
                )
            return self._result(
                "device_alert_deduplicated",
                bin_id=payload.bin_id,
                alert_id=alert.id if alert else None,
            )
