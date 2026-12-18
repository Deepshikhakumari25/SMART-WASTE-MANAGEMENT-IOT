"""Paho MQTT subscriber with automatic reconnect and status tracking."""

from __future__ import annotations

import logging
import threading
from datetime import UTC, datetime
from typing import Any

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from app.config import Settings
from app.services.ingestion import TelemetryIngestor
from app.utils.time import utc_now

logger = logging.getLogger(__name__)


class MqttSubscriber:
    """Background MQTT client subscribing to data and alert topic filters.

    Paho's network loop runs in its own daemon thread. ``connect_async`` +
    ``loop_start`` retries the connection automatically when the broker is
    unavailable at startup or restarts later.
    """

    def __init__(self, settings: Settings, ingestor: TelemetryIngestor) -> None:
        self._settings = settings
        self._ingestor = ingestor
        self._lock = threading.Lock()
        self._connected = False
        self._started = False
        self._last_connected_at: datetime | None = None
        self._last_disconnected_at: datetime | None = None
        self._last_error: str | None = None
        self._client: mqtt.Client | None = None

    @property
    def topics(self) -> list[str]:
        return [self._settings.mqtt_data_topic, self._settings.mqtt_alert_topic]

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._connected

    def _build_client(self) -> mqtt.Client:
        client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=self._settings.mqtt_client_id,
            clean_session=True,
            protocol=mqtt.MQTTv311,
        )
        if self._settings.mqtt_username:
            client.username_pw_set(
                self._settings.mqtt_username, self._settings.mqtt_password or None
            )
        client.reconnect_delay_set(min_delay=1, max_delay=30)
        client.on_connect = self._on_connect
        client.on_connect_fail = self._on_connect_fail
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        return client

    def start(self) -> None:
        """Start the background network loop (non-blocking if broker is down)."""
        if not self._settings.mqtt_enabled:
            logger.info("mqtt_disabled", extra={"event": "mqtt_disabled"})
            return
        with self._lock:
            if self._started:
                return
            self._started = True
        client = self._build_client()
        self._client = client
        logger.info(
            "mqtt_connecting",
            extra={
                "event": "mqtt_connecting",
                "broker": self._settings.mqtt_broker_host,
                "port": self._settings.mqtt_port,
                "client_id": self._settings.mqtt_client_id,
                "topics": self.topics,
            },
        )
        try:
            client.connect_async(
                self._settings.mqtt_broker_host,
                self._settings.mqtt_port,
                keepalive=self._settings.mqtt_keepalive,
            )
            client.loop_start()
        except Exception as exc:  # pragma: no cover - paho validation errors
            with self._lock:
                self._last_error = f"start_failed: {type(exc).__name__}"
            logger.error(
                "mqtt_start_failed",
                extra={"event": "mqtt_start_failed", "error": type(exc).__name__},
            )

    def stop(self) -> None:
        with self._lock:
            if not self._started:
                return
            self._started = False
            client = self._client
        if client is not None:
            try:
                client.disconnect()
            except Exception:  # pragma: no cover - shutdown best effort
                pass
            try:
                client.loop_stop()
            except Exception:  # pragma: no cover
                pass
        with self._lock:
            self._connected = False
        self._client = None
        logger.info("mqtt_stopped", extra={"event": "mqtt_stopped"})

    # ------------------------------------------------------------- callbacks
    def _on_connect(
        self,
        client: mqtt.Client,
        userdata: Any,
        flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        if getattr(reason_code, "is_failure", False):
            with self._lock:
                self._connected = False
                self._last_error = f"connect_refused: {reason_code}"
            logger.warning(
                "mqtt_connect_refused",
                extra={"event": "mqtt_connect_refused", "reason": str(reason_code)},
            )
            return

        subscriptions = [(topic, 1) for topic in self.topics]
        result, mid = client.subscribe(subscriptions)
        with self._lock:
            self._connected = True
            self._last_connected_at = utc_now()
            self._last_error = None if result == mqtt.MQTT_ERR_SUCCESS else f"subscribe_rc={result}"
        logger.info(
            "mqtt_connected",
            extra={
                "event": "mqtt_connected",
                "broker": self._settings.mqtt_broker_host,
                "port": self._settings.mqtt_port,
                "subscriptions": self.topics,
                "subscribe_mid": mid,
                "subscribe_result": int(result),
            },
        )

    def _on_connect_fail(self, client: mqtt.Client, userdata: Any) -> None:
        with self._lock:
            self._connected = False
            self._last_error = "connection_failed"
        logger.warning("mqtt_connect_failed", extra={"event": "mqtt_connect_failed"})

    def _on_disconnect(
        self,
        client: mqtt.Client,
        userdata: Any,
        disconnect_flags: Any,
        reason_code: Any,
        properties: Any = None,
    ) -> None:
        with self._lock:
            was_connected = self._connected
            self._connected = False
            self._last_disconnected_at = utc_now()
            if getattr(reason_code, "is_failure", False):
                self._last_error = f"disconnected: {reason_code}"
        if was_connected:
            logger.warning(
                "mqtt_disconnected",
                extra={"event": "mqtt_disconnected", "reason": str(reason_code)},
            )

    def _on_message(self, client: mqtt.Client, userdata: Any, message: mqtt.MQTTMessage) -> None:
        try:
            result = self._ingestor.handle_message(message.topic, message.payload)
            logger.debug(
                "mqtt_message_handled",
                extra={
                    "event": "mqtt_message_handled",
                    "topic": message.topic,
                    "outcome": result.outcome,
                    "reason": result.reason,
                },
            )
        except Exception as exc:  # pragma: no cover - handler has its own boundary
            logger.exception(
                "mqtt_message_handler_crashed",
                extra={"event": "mqtt_message_handler_crashed", "error": type(exc).__name__},
            )

    # ---------------------------------------------------------------- status
    def status(self) -> dict[str, Any]:
        with self._lock:
            connected = self._connected
            last_connected = self._last_connected_at
            last_disconnected = self._last_disconnected_at
            last_error = self._last_error
        return {
            "enabled": self._settings.mqtt_enabled,
            "connected": connected,
            "broker": self._settings.mqtt_broker_host,
            "port": self._settings.mqtt_port,
            "client_id": self._settings.mqtt_client_id,
            "topics": self.topics,
            "last_connected_at": last_connected,
            "last_disconnected_at": last_disconnected,
            "last_error": last_error,
            "metrics": self._ingestor.metrics.snapshot(),
        }
