#!/usr/bin/env python3
"""Bridge Wokwi MQTT telemetry into the local Smart Waste broker - safely.

Wokwi's free public gateway gives the simulated ESP32 outbound internet access,
but it cannot reach this computer (local access requires Wokwi's paid Private
IoT Gateway). The free integration is therefore:

    Wokwi ESP32 ──► public MQTT broker ──► this bridge ──► local Mosquitto ──► backend

The local broker is never exposed, and the public broker is treated as
**untrusted input**:

- only ``smartwaste/bin/{bin_id}/{data|alert}`` topics for bin IDs passed with
  ``--allow-bin`` (or ``WOKWI_BRIDGE_ALLOWED_BINS``) are relayed;
- payloads must validate against the backend ``TelemetryPayload`` /
  ``AlertPayload`` schemas (unknown fields, bad ranges and non-null
  measurements on error payloads are rejected);
- the payload ``bin_id`` must match the topic;
- a ``message_id`` is required, timestamps must be close to the bridge clock,
  duplicates are dropped and per-bin rate limiting applies.

Use dedicated demo bin IDs and an isolated/demo backend database. Only
*simulated* data should ever cross the public broker - never real or sensitive
data.

Usage (from the repository root):

    backend\\.venv\\Scripts\\python.exe simulator\\wokwi_mqtt_bridge.py `
        --allow-bin BINWOKWI1

With the paid Wokwi Private IoT Gateway no bridge is needed: point the sketch
at ``host.wokwi.internal``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import signal
import sys
import threading
from collections import OrderedDict, defaultdict, deque
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv
from paho.mqtt import client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.schemas.telemetry import AlertPayload, TelemetryPayload  # noqa: E402
from app.utils.time import utc_now  # noqa: E402

load_dotenv(ROOT_DIR / ".env", override=False)

TOPIC_FILTERS = ("smartwaste/bin/+/data", "smartwaste/bin/+/alert")
TOPIC_PATTERN = re.compile(
    r"^smartwaste/bin/(?P<bin_id>[A-Za-z0-9][A-Za-z0-9_-]{0,31})/(?P<kind>data|alert)$"
)
BIN_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")

DEFAULT_SOURCE_HOST = os.environ.get("WOKWI_MQTT_SOURCE_HOST", "broker.hivemq.com")
DEFAULT_SOURCE_PORT = int(os.environ.get("WOKWI_MQTT_SOURCE_PORT", "1883"))
DEFAULT_TARGET_HOST = os.environ.get("MQTT_BROKER_HOST", "localhost")
DEFAULT_TARGET_PORT = int(os.environ.get("MQTT_PORT", "1883"))
DEFAULT_ALLOWED_BINS = os.environ.get("WOKWI_BRIDGE_ALLOWED_BINS", "")


@dataclass(frozen=True)
class BridgeConfig:
    source_host: str
    source_port: int
    target_host: str
    target_port: int
    allowed_bins: frozenset[str] = frozenset()
    source_username: str | None = None
    source_password: str | None = None
    target_username: str | None = None
    target_password: str | None = None


def validate_config(config: BridgeConfig) -> BridgeConfig:
    """Reject configurations that could loop, connect nowhere or relay everything."""
    if not config.source_host.strip() or not config.target_host.strip():
        raise ValueError("source and target hosts must not be empty")
    for port in (config.source_port, config.target_port):
        if not 1 <= port <= 65535:
            raise ValueError("ports must be between 1 and 65535")
    if (
        config.source_host.strip().lower() == config.target_host.strip().lower()
        and config.source_port == config.target_port
    ):
        raise ValueError(
            "source and target brokers must differ, otherwise republished messages loop"
        )
    if not config.allowed_bins:
        raise ValueError("at least one --allow-bin (demo bin id) is required")
    for bin_id in config.allowed_bins:
        if BIN_ID_PATTERN.fullmatch(bin_id) is None:
            raise ValueError("allowed bin ids must match ^[A-Za-z0-9][A-Za-z0-9_-]{0,31}$")
    return config


def is_smartwaste_topic(topic: str) -> bool:
    return isinstance(topic, str) and TOPIC_PATTERN.fullmatch(topic) is not None


@dataclass(frozen=True)
class ValidatedMessage:
    topic: str
    bin_id: str
    kind: str
    message_id: str
    payload: bytes
    dedupe_key: str


class BridgeValidator:
    """Strict, bounded validation of untrusted public-broker messages."""

    def __init__(
        self,
        allowed_bins: frozenset[str],
        *,
        clock=utc_now,
        max_age_seconds: float = 600.0,
        max_future_seconds: float = 300.0,
        rate_limit_per_minute: int = 20,
        seen_limit: int = 2000,
        max_payload_bytes: int = 1024,
    ) -> None:
        if not allowed_bins:
            raise ValueError("allowed_bins must not be empty")
        if max_age_seconds <= 0 or max_future_seconds < 0:
            raise ValueError("invalid timestamp window")
        if rate_limit_per_minute < 1 or seen_limit < 1 or max_payload_bytes < 1:
            raise ValueError("invalid limits")
        self.allowed_bins = frozenset(allowed_bins)
        self._clock = clock
        self._max_age = float(max_age_seconds)
        self._max_future = float(max_future_seconds)
        self._rate_limit = rate_limit_per_minute
        self._seen_limit = seen_limit
        self._max_payload = max_payload_bytes
        self._seen: OrderedDict[str, None] = OrderedDict()
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _check_timestamp(self, timestamp: datetime) -> bool:
        now = self._clock()
        age = (now - timestamp).total_seconds()
        return -self._max_future <= age <= self._max_age

    def _check_rate(self, bin_id: str) -> bool:
        now = self._clock().timestamp()
        hits = self._hits[bin_id]
        while hits and now - hits[0] > 60.0:
            hits.popleft()
        if len(hits) >= self._rate_limit:
            return False
        hits.append(now)
        return True

    def _remember(self, key: str) -> bool:
        if key in self._seen:
            return False
        self._seen[key] = None
        while len(self._seen) > self._seen_limit:
            self._seen.popitem(last=False)
        return True

    def validate(self, topic: str, payload: bytes) -> tuple[ValidatedMessage | None, str]:
        """Return ``(message, "ok")`` or ``(None, reason)``; records accepted messages."""
        if not isinstance(topic, str):
            return None, "invalid_topic"
        match = TOPIC_PATTERN.fullmatch(topic)
        if match is None:
            return None, "invalid_topic"
        bin_id, kind = match.group("bin_id"), match.group("kind")
        if bin_id not in self.allowed_bins:
            return None, "bin_not_allowed"
        if not isinstance(payload, (bytes, bytearray)) or not payload:
            return None, "empty_payload"
        if len(payload) > self._max_payload:
            return None, "payload_too_large"

        try:
            model = TelemetryPayload if kind == "data" else AlertPayload
            parsed = model.model_validate_json(bytes(payload))
        except Exception:
            return None, "schema_invalid"

        if parsed.bin_id != bin_id:
            return None, "bin_mismatch"
        message_id = parsed.message_id
        if not message_id:
            return None, "missing_message_id"
        if not self._check_timestamp(parsed.timestamp):
            return None, "timestamp_out_of_window"

        dedupe_key = hashlib.sha256(f"{topic}|{message_id}".encode()).hexdigest()
        if not self._remember(dedupe_key):
            return None, "duplicate"
        if not self._check_rate(bin_id):
            return None, "rate_limited"
        return (
            ValidatedMessage(
                topic=topic,
                bin_id=bin_id,
                kind=kind,
                message_id=message_id,
                payload=bytes(payload),
                dedupe_key=dedupe_key,
            ),
            "ok",
        )


def forward_message(target, validator: BridgeValidator, topic: str, payload: bytes) -> tuple[bool, str]:
    """Validate then republish; returns ``(forwarded, reason)``."""
    message, reason = validator.validate(topic, payload)
    if message is None:
        return False, reason
    info = target.publish(message.topic, message.payload, qos=0)
    if getattr(info, "rc", mqtt.MQTT_ERR_SUCCESS) != mqtt.MQTT_ERR_SUCCESS:
        return False, "publish_failed"
    return True, "ok"


def build_source_client(config: BridgeConfig) -> mqtt.Client:
    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=f"smartwaste-wokwi-bridge-src-{os.getpid()}",
        clean_session=True,
        protocol=mqtt.MQTTv311,
    )
    if config.source_username:
        client.username_pw_set(config.source_username, config.source_password or None)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def build_target_client(config: BridgeConfig) -> mqtt.Client:
    client = mqtt.Client(
        callback_api_version=CallbackAPIVersion.VERSION2,
        client_id=f"smartwaste-wokwi-bridge-dst-{os.getpid()}",
        clean_session=True,
        protocol=mqtt.MQTTv311,
    )
    if config.target_username:
        client.username_pw_set(config.target_username, config.target_password or None)
    client.reconnect_delay_set(min_delay=1, max_delay=30)
    return client


def parse_allowed_bins(raw: str | None) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Relay validated Wokwi MQTT telemetry from a public broker to the local "
            "Smart Waste broker. Only explicitly allowed demo bins are relayed."
        )
    )
    parser.add_argument("--source-host", default=DEFAULT_SOURCE_HOST)
    parser.add_argument("--source-port", type=int, default=DEFAULT_SOURCE_PORT)
    parser.add_argument("--source-username", default=os.environ.get("WOKWI_MQTT_USERNAME") or None)
    parser.add_argument("--source-password", default=os.environ.get("WOKWI_MQTT_PASSWORD") or None)
    parser.add_argument("--target-host", default=DEFAULT_TARGET_HOST)
    parser.add_argument("--target-port", type=int, default=DEFAULT_TARGET_PORT)
    parser.add_argument("--target-username", default=os.environ.get("MQTT_USERNAME") or None)
    parser.add_argument("--target-password", default=os.environ.get("MQTT_PASSWORD") or None)
    parser.add_argument(
        "--allow-bin",
        action="append",
        default=None,
        metavar="BIN_ID",
        help=(
            "Demo bin id allowed through the bridge (repeatable; default from "
            "WOKWI_BRIDGE_ALLOWED_BINS). Required."
        ),
    )
    parser.add_argument(
        "--max-age-seconds", type=float, default=600.0, help="Reject telemetry older than this (default 600)"
    )
    parser.add_argument(
        "--max-future-seconds", type=float, default=300.0, help="Reject telemetry from further in the future (default 300)"
    )
    parser.add_argument(
        "--rate-limit-per-minute", type=int, default=20, help="Per-bin messages per minute (default 20)"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    allowed = frozenset(args.allow_bin) if args.allow_bin else parse_allowed_bins(DEFAULT_ALLOWED_BINS)
    config = BridgeConfig(
        source_host=args.source_host,
        source_port=args.source_port,
        target_host=args.target_host,
        target_port=args.target_port,
        allowed_bins=allowed,
        source_username=args.source_username,
        source_password=args.source_password,
        target_username=args.target_username,
        target_password=args.target_password,
    )
    try:
        validate_config(config)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    validator = BridgeValidator(
        config.allowed_bins,
        max_age_seconds=args.max_age_seconds,
        max_future_seconds=args.max_future_seconds,
        rate_limit_per_minute=args.rate_limit_per_minute,
    )

    target = build_target_client(config)
    target.connect(config.target_host, config.target_port, keepalive=30)
    target.loop_start()

    source = build_source_client(config)

    def on_connect(client, userdata, flags, reason_code, properties=None) -> None:
        if reason_code.is_failure:
            print(f"[bridge] source connection failed: {reason_code}", file=sys.stderr)
            return
        client.subscribe([(topic, 0) for topic in TOPIC_FILTERS])
        print(f"[bridge] subscribed to {list(TOPIC_FILTERS)}", flush=True)

    def on_message(client, userdata, message) -> None:
        forwarded, reason = forward_message(target, validator, message.topic, message.payload)
        if forwarded:
            print(f"[bridge] forwarded {message.topic} ({len(message.payload)} bytes)", flush=True)
        else:
            print(f"[bridge] dropped {message.topic} reason={reason}", flush=True)

    source.on_connect = on_connect
    source.on_message = on_message
    source.connect(config.source_host, config.source_port, keepalive=30)
    source.loop_start()

    print(
        f"[bridge] source {config.source_host}:{config.source_port} -> "
        f"target {config.target_host}:{config.target_port}; allowed bins: {sorted(config.allowed_bins)}",
        flush=True,
    )
    stop = threading.Event()
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    try:
        while not stop.wait(1.0):
            pass
    finally:
        source.loop_stop()
        source.disconnect()
        target.loop_stop()
        target.disconnect()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
