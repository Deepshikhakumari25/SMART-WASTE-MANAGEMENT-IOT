#!/usr/bin/env python3
"""Smart waste bin simulator.

Replays a declarative JSON scenario: each bin runs a sequence of timed phases
that describe how full it is (or which sensor fault it reports), converts fill
percentages to HC-SR04-style distances using the same sensor and classification
code as the backend, and publishes validated telemetry to MQTT topics

    smartwaste/bin/{bin_id}/data
    smartwaste/bin/{bin_id}/alert

Bins are automatically registered through ``POST /api/bins`` before publishing.
All scenario data is simulated and clearly labelled as such.

Usage (from the repository root, using the backend virtual environment):

    backend\\.venv\\Scripts\\python.exe simulator\\bin_simulator.py normal_operation
    backend\\.venv\\Scripts\\python.exe simulator\\bin_simulator.py --list
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv  # noqa: E402
from paho.mqtt import client as mqtt  # noqa: E402

# Local, gitignored configuration (e.g. API_BASE_URL for a non-default port).
load_dotenv(ROOT_DIR / ".env", override=False)
from paho.mqtt.enums import CallbackAPIVersion  # noqa: E402
from pydantic import ValidationError  # noqa: E402

from app.mqtt.topics import alert_topic, data_topic  # noqa: E402
from app.schemas.telemetry import (  # noqa: E402
    BIN_ID_PATTERN,
    AlertPayload,
    TelemetryPayload,
)
from app.utils.classification import (  # noqa: E402
    AlertType,
    BinStatus,
    SensorStatus,
    classify_fill,
)
from app.utils.sensor import (  # noqa: E402
    DEFAULT_SENSOR_MARGIN_CM,
    DEFAULT_SENSOR_MIN_CM,
    MAX_SENSOR_RANGE_CM,
    calculate_fill_percentage,
)

logger = logging.getLogger("smartwaste.simulator")

SCENARIOS_DIR = Path(__file__).resolve().parent / "scenarios"
# API_BASE_URL from the root .env is honoured so the CLI works out of the box
# when the backend runs on a non-default port.
DEFAULT_API_URL = os.environ.get("API_BASE_URL", "http://localhost:8000").rstrip("/")
DEFAULT_BROKER_HOST = os.environ.get("MQTT_BROKER_HOST", "localhost")
DEFAULT_BROKER_PORT = int(os.environ.get("MQTT_PORT", "1883"))
# The Phase 3 API is authenticated: bin registration needs a bearer token.
# Prefer the environment (.env is gitignored) over the command line.
DEFAULT_API_TOKEN = os.environ.get("SMARTWASTE_API_TOKEN") or os.environ.get("API_TOKEN") or None
DEFAULT_MQTT_USERNAME = os.environ.get("MQTT_USERNAME") or None
DEFAULT_MQTT_PASSWORD = os.environ.get("MQTT_PASSWORD") or None

# Fill percentage at or above which a device-side alert is published.
DEVICE_ALERT_STATUSES: dict[BinStatus, AlertType] = {
    BinStatus.MONITOR: AlertType.MONITOR,
    BinStatus.ALMOST_FULL: AlertType.ALMOST_FULL,
    BinStatus.CRITICAL: AlertType.CRITICAL,
}


class SimulatorError(RuntimeError):
    """Raised for configuration, API or broker problems shown to the user."""


# --------------------------------------------------------------------------- utils
def utc_now() -> datetime:
    return datetime.now(UTC)


def iso_utc(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def fill_to_distance(
    fill_percentage: float,
    bin_depth_cm: float,
    sensor_min_cm: float,
    sensor_max_cm: float,
) -> float:
    """Invert ``calculate_fill_percentage`` to get the distance for a target fill.

    The result is clamped to the configured sensor range, so a target fill that
    is unreachable for the bin geometry (for example 100 % with a 2 cm minimum
    sensor distance) maps to the closest measurable distance.
    """
    raw = bin_depth_cm * (1.0 - float(fill_percentage) / 100.0)
    return round(min(max(raw, sensor_min_cm), sensor_max_cm), 2)


def _require_number(value: Any, name: str, *, minimum: float | None = None, maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SimulatorError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise SimulatorError(f"{name} must be finite")
    if minimum is not None and number < minimum:
        raise SimulatorError(f"{name} must be >= {minimum}")
    if maximum is not None and number > maximum:
        raise SimulatorError(f"{name} must be <= {maximum}")
    return number


# --------------------------------------------------------------------------- model
@dataclass(frozen=True)
class Phase:
    """One timed phase of a bin's behaviour."""

    index: int
    start_seconds: float
    end_seconds: float
    interval_seconds: float
    start_fill: float | None
    end_fill: float | None
    sensor_status: SensorStatus
    silent: bool
    noise_cm: float
    temperature: float | None
    humidity: float | None
    note: str | None

    @property
    def duration_seconds(self) -> float:
        return self.end_seconds - self.start_seconds

    @property
    def sample_count(self) -> int:
        if self.silent:
            return 0
        return max(1, int(math.floor(self.duration_seconds / self.interval_seconds + 1e-9)))

    def local_time_for(self, sample_index: int) -> float:
        return sample_index * self.interval_seconds

    def fill_for(self, sample_index: int) -> float | None:
        if self.sensor_status != SensorStatus.OK or self.start_fill is None:
            return None
        end = self.end_fill if self.end_fill is not None else self.start_fill
        if self.sample_count <= 1:
            return self.start_fill
        progress = sample_index / (self.sample_count - 1)
        return self.start_fill + (end - self.start_fill) * progress

    def note_at(self, sample_index: int) -> str:
        base = self.note or ""
        return base


@dataclass(frozen=True)
class ScenarioBin:
    bin_id: str
    location: str
    latitude: float
    longitude: float
    installation_date: str | None
    bin_depth_cm: float
    sensor_min_cm: float
    sensor_max_cm: float
    is_simulated: bool
    noise_cm: float
    temperature: float | None
    humidity: float | None
    phases: tuple[Phase, ...]

    @property
    def max_achievable_fill_percentage(self) -> float:
        return calculate_fill_percentage(
            self.sensor_min_cm, self.bin_depth_cm, self.sensor_min_cm, self.sensor_max_cm
        )

    def phase_at(self, elapsed_seconds: float) -> Phase | None:
        for phase in self.phases:
            if phase.start_seconds <= elapsed_seconds < phase.end_seconds:
                return phase
        return None

    def registration_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "bin_id": self.bin_id,
            "location": self.location,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "active_status": True,
            "bin_depth_cm": self.bin_depth_cm,
            "sensor_min_cm": self.sensor_min_cm,
            "sensor_max_cm": self.sensor_max_cm,
            "is_simulated": self.is_simulated,
        }
        if self.installation_date:
            payload["installation_date"] = self.installation_date
        return payload


@dataclass(frozen=True)
class BrokerDisconnectWindow:
    at_seconds: float
    duration_seconds: float
    note: str | None = None

    @property
    def end_seconds(self) -> float:
        return self.at_seconds + self.duration_seconds


@dataclass
class Scenario:
    name: str
    description: str
    bins: tuple[ScenarioBin, ...]
    broker_disconnect_windows: tuple[BrokerDisconnectWindow, ...]
    default_interval_seconds: float
    source_path: Path | None = None

    @property
    def total_duration_seconds(self) -> float:
        return max((phase.end_seconds for bin_def in self.bins for phase in bin_def.phases), default=0.0)

    def bin_by_id(self, bin_id: str) -> ScenarioBin | None:
        for bin_def in self.bins:
            if bin_def.bin_id == bin_id:
                return bin_def
        return None


def _parse_phase(
    raw: dict[str, Any],
    *,
    index: int,
    start_seconds: float,
    context: str,
    defaults: dict[str, Any],
    default_interval: float,
) -> Phase:
    if not isinstance(raw, dict):
        raise SimulatorError(f"{context}: phase {index} must be an object")
    duration = _require_number(raw.get("duration_seconds"), f"{context}.duration_seconds", minimum=0.001, maximum=86_400)
    interval = _require_number(
        raw.get("interval_seconds", defaults.get("interval_seconds", default_interval)),
        f"{context}.interval_seconds",
        minimum=0.001,
        maximum=duration,
    )
    sensor_status_raw = raw.get("sensor_status", "OK")
    try:
        sensor_status = SensorStatus(str(sensor_status_raw).upper())
    except ValueError:
        raise SimulatorError(f"{context}: unknown sensor_status {sensor_status_raw!r}") from None

    silent = bool(raw.get("silent", False))
    start_raw = raw.get("fill_percentage", raw.get("start_fill_percentage"))
    if silent:
        start_fill = None
        end_fill = None
    elif sensor_status != SensorStatus.OK:
        start_fill = None
        end_fill = None
    elif start_raw is None:
        raise SimulatorError(
            f"{context}: phase {index} needs fill_percentage or start_fill_percentage"
        )
    else:
        start_fill = _require_number(start_raw, f"{context}.start_fill_percentage", minimum=0.0, maximum=100.0)
        end_raw = raw.get("end_fill_percentage", start_fill)
        end_fill = _require_number(end_raw, f"{context}.end_fill_percentage", minimum=0.0, maximum=100.0)
    if sensor_status != SensorStatus.OK and not silent and start_raw is not None:
        raise SimulatorError(f"{context}: phase {index} with sensor_status {sensor_status.value} must not define a fill level")

    noise = _require_number(
        raw.get("noise_cm", defaults.get("noise_cm", 0.0)),
        f"{context}.noise_cm",
        minimum=0.0,
        maximum=5.0,
    )
    temperature_raw = raw.get("temperature", defaults.get("temperature"))
    humidity_raw = raw.get("humidity", defaults.get("humidity"))
    temperature = None if temperature_raw is None else _require_number(temperature_raw, f"{context}.temperature", minimum=-50, maximum=125)
    humidity = None if humidity_raw is None else _require_number(humidity_raw, f"{context}.humidity", minimum=0, maximum=100)

    return Phase(
        index=index,
        start_seconds=round(start_seconds, 6),
        end_seconds=round(start_seconds + duration, 6),
        interval_seconds=interval,
        start_fill=start_fill,
        end_fill=end_fill,
        sensor_status=sensor_status,
        silent=silent,
        noise_cm=noise,
        temperature=temperature,
        humidity=humidity,
        note=str(raw["note"]) if raw.get("note") else None,
    )


def parse_scenario(data: dict[str, Any], *, source_path: Path | None = None) -> Scenario:
    """Validate and convert a scenario JSON document into dataclasses."""
    if not isinstance(data, dict):
        raise SimulatorError("scenario file must contain a JSON object")
    name = str(data.get("name", "")).strip()
    if not name:
        raise SimulatorError("scenario 'name' is required")
    description = str(data.get("description", "")).strip()
    default_interval = _require_number(
        data.get("default_interval_seconds", 1.0), "default_interval_seconds", minimum=0.001, maximum=3600
    )
    raw_bins = data.get("bins")
    if not isinstance(raw_bins, list) or not raw_bins:
        raise SimulatorError(f"scenario '{name}' must define a non-empty 'bins' list")

    bins: list[ScenarioBin] = []
    seen_ids: set[str] = set()
    for bin_position, raw_bin in enumerate(raw_bins):
        if not isinstance(raw_bin, dict):
            raise SimulatorError(f"scenario '{name}': bin {bin_position} must be an object")
        bin_id = str(raw_bin.get("bin_id", "")).strip()
        context = f"scenario '{name}' bin '{bin_id or bin_position}'"
        if not bin_id:
            raise SimulatorError(f"scenario '{name}': bin {bin_position} is missing bin_id")
        if bin_id in seen_ids:
            raise SimulatorError(f"{context}: duplicate bin_id")
        seen_ids.add(bin_id)
        if not re.fullmatch(BIN_ID_PATTERN, bin_id):
            raise SimulatorError(f"{context}: invalid bin_id")

        location = str(raw_bin.get("location", "")).strip()
        if len(location) < 2:
            raise SimulatorError(f"{context}: location is required")
        latitude = _require_number(raw_bin.get("latitude"), f"{context}.latitude", minimum=-90, maximum=90)
        longitude = _require_number(raw_bin.get("longitude"), f"{context}.longitude", minimum=-180, maximum=180)
        depth = _require_number(raw_bin.get("bin_depth_cm", 30.0), f"{context}.bin_depth_cm", minimum=0.1, maximum=MAX_SENSOR_RANGE_CM)
        sensor_min = _require_number(raw_bin.get("sensor_min_cm", DEFAULT_SENSOR_MIN_CM), f"{context}.sensor_min_cm", minimum=0.0, maximum=MAX_SENSOR_RANGE_CM)
        if sensor_min >= depth:
            raise SimulatorError(f"{context}: sensor_min_cm must be less than bin_depth_cm")
        sensor_max = _require_number(
            raw_bin.get("sensor_max_cm", min(MAX_SENSOR_RANGE_CM, depth + DEFAULT_SENSOR_MARGIN_CM)),
            f"{context}.sensor_max_cm",
            minimum=0.1,
            maximum=MAX_SENSOR_RANGE_CM,
        )
        if sensor_max <= sensor_min:
            raise SimulatorError(f"{context}: sensor_max_cm must be greater than sensor_min_cm")

        defaults: dict[str, Any] = {
            "interval_seconds": raw_bin.get("interval_seconds", default_interval),
            "noise_cm": raw_bin.get("noise_cm", 0.0),
            "temperature": raw_bin.get("temperature", 27.5),
            "humidity": raw_bin.get("humidity", 55.0),
        }
        raw_phases = raw_bin.get("phases")
        if not isinstance(raw_phases, list) or not raw_phases:
            raise SimulatorError(f"{context}: 'phases' must be a non-empty list")
        phases: list[Phase] = []
        cursor = 0.0
        for phase_index, raw_phase in enumerate(raw_phases):
            phase = _parse_phase(
                raw_phase,
                index=phase_index,
                start_seconds=cursor,
                context=context,
                defaults=defaults,
                default_interval=default_interval,
            )
            phases.append(phase)
            cursor = phase.end_seconds

        bin_def = ScenarioBin(
            bin_id=bin_id,
            location=location,
            latitude=latitude,
            longitude=longitude,
            installation_date=str(raw_bin["installation_date"]) if raw_bin.get("installation_date") else None,
            bin_depth_cm=depth,
            sensor_min_cm=sensor_min,
            sensor_max_cm=sensor_max,
            is_simulated=bool(raw_bin.get("is_simulated", True)),
            noise_cm=float(defaults["noise_cm"]),
            temperature=float(defaults["temperature"]) if defaults["temperature"] is not None else None,
            humidity=float(defaults["humidity"]) if defaults["humidity"] is not None else None,
            phases=tuple(phases),
        )
        # Fail early if the scenario asks for a fill the bin geometry cannot reach.
        for phase in phases:
            if phase.sensor_status == SensorStatus.OK and phase.start_fill is not None and phase.end_fill is not None:
                highest = max(phase.start_fill, phase.end_fill)
                if highest > bin_def.max_achievable_fill_percentage + 0.01:
                    raise SimulatorError(
                        f"{context}: phase {phase.index} requests {highest:.2f}% fill but the sensor "
                        f"range only allows up to {bin_def.max_achievable_fill_percentage:.2f}% "
                        f"(increase bin_depth_cm, lower sensor_min_cm or set sensor_max_cm)"
                    )
        bins.append(bin_def)

    windows: list[BrokerDisconnectWindow] = []
    raw_windows = data.get("broker_disconnect_windows", []) or []
    if not isinstance(raw_windows, list):
        raise SimulatorError(f"scenario '{name}': broker_disconnect_windows must be a list")
    for window_index, raw_window in enumerate(raw_windows):
        if not isinstance(raw_window, dict):
            raise SimulatorError(f"scenario '{name}': disconnect window {window_index} must be an object")
        at_seconds = _require_number(raw_window.get("at_seconds"), f"broker_disconnect_windows[{window_index}].at_seconds", minimum=0.0)
        duration_seconds = _require_number(raw_window.get("duration_seconds"), f"broker_disconnect_windows[{window_index}].duration_seconds", minimum=0.001)
        windows.append(
            BrokerDisconnectWindow(
                at_seconds=at_seconds,
                duration_seconds=duration_seconds,
                note=str(raw_window["note"]) if raw_window.get("note") else None,
            )
        )

    return Scenario(
        name=name,
        description=description,
        bins=tuple(bins),
        broker_disconnect_windows=tuple(windows),
        default_interval_seconds=default_interval,
        source_path=source_path,
    )


def load_scenario(name_or_path: str, scenarios_dir: Path | None = None) -> Scenario:
    directory = scenarios_dir or SCENARIOS_DIR
    candidate = Path(name_or_path)
    if candidate.is_file():
        path = candidate
    else:
        filename = name_or_path if name_or_path.endswith(".json") else f"{name_or_path}.json"
        path = directory / filename
    if not path.is_file():
        available = ", ".join(sorted(p.stem for p in directory.glob("*.json")))
        raise SimulatorError(f"scenario '{name_or_path}' not found under {directory}. Available: {available}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise SimulatorError(f"scenario file {path} is not valid JSON: {exc}") from None
    return parse_scenario(data, source_path=path)


def list_scenarios(scenarios_dir: Path | None = None) -> list[tuple[str, str]]:
    directory = scenarios_dir or SCENARIOS_DIR
    result: list[tuple[str, str]] = []
    for path in sorted(directory.glob("*.json")):
        try:
            scenario = load_scenario(str(path), directory)
        except SimulatorError as exc:
            result.append((path.stem, f"INVALID: {exc}"))
        else:
            result.append((scenario.name, f"{scenario.description} [{scenario.total_duration_seconds:.0f}s, {len(scenario.bins)} bins]"))
    return result


# ------------------------------------------------------------------ payload builders
@dataclass
class Sample:
    """A single simulated sensor observation ready to be published."""

    bin_def: ScenarioBin
    phase: Phase
    sample_index: int
    timestamp: datetime
    telemetry: dict[str, Any]
    telemetry_topic: str
    alert: dict[str, Any] | None = None
    alert_topic: str | None = None

    def telemetry_json(self) -> str:
        return json.dumps(self.telemetry, separators=(",", ":"))

    def alert_json(self) -> str | None:
        return None if self.alert is None else json.dumps(self.alert, separators=(",", ":"))


def build_telemetry_sample(
    bin_def: ScenarioBin,
    phase: Phase,
    sample_index: int,
    *,
    timestamp: datetime,
    message_id: str,
    rng: random.Random | None = None,
    previous_band: BinStatus | None = None,
    publish_device_alert: bool = True,
    alert_message_id: str | None = None,
) -> Sample:
    """Build and validate a telemetry payload (and optional device alert)."""
    if phase.sensor_status != SensorStatus.OK:
        raw_payload: dict[str, Any] = {
            "bin_id": bin_def.bin_id,
            "distance_cm": None,
            "fill_percentage": None,
            "status": BinStatus.OFFLINE.value,
            "sensor_status": phase.sensor_status.value,
            "timestamp": iso_utc(timestamp),
            "temperature": phase.temperature if phase.temperature is not None else bin_def.temperature,
            "humidity": phase.humidity if phase.humidity is not None else bin_def.humidity,
            "message_id": message_id,
        }
        telemetry = TelemetryPayload.model_validate(raw_payload).model_dump(mode="json")
        return Sample(
            bin_def=bin_def,
            phase=phase,
            sample_index=sample_index,
            timestamp=timestamp,
            telemetry=telemetry,
            telemetry_topic=data_topic(bin_def.bin_id),
        )

    target_fill = phase.fill_for(sample_index)
    assert target_fill is not None
    raw_distance = fill_to_distance(target_fill, bin_def.bin_depth_cm, bin_def.sensor_min_cm, bin_def.sensor_max_cm)
    noise = phase.noise_cm if phase.noise_cm else bin_def.noise_cm
    if rng is not None and noise > 0:
        distance = raw_distance + rng.gauss(0.0, noise)
    else:
        distance = raw_distance
    distance = round(min(max(distance, bin_def.sensor_min_cm), bin_def.sensor_max_cm), 2)
    fill = calculate_fill_percentage(distance, bin_def.bin_depth_cm, bin_def.sensor_min_cm, bin_def.sensor_max_cm)
    band = classify_fill(fill)
    raw_payload = {
        "bin_id": bin_def.bin_id,
        "distance_cm": distance,
        "fill_percentage": fill,
        "status": band.value,
        "sensor_status": SensorStatus.OK.value,
        "timestamp": iso_utc(timestamp),
        "temperature": phase.temperature if phase.temperature is not None else bin_def.temperature,
        "humidity": phase.humidity if phase.humidity is not None else bin_def.humidity,
        "message_id": message_id,
    }
    telemetry = TelemetryPayload.model_validate(raw_payload).model_dump(mode="json")

    alert: dict[str, Any] | None = None
    alert_topic_name: str | None = None
    if (
        publish_device_alert
        and band in DEVICE_ALERT_STATUSES
        and previous_band != band
    ):
        alert_type = DEVICE_ALERT_STATUSES[band]
        alert_raw = {
            "bin_id": bin_def.bin_id,
            "alert_type": alert_type.value,
            "fill_percentage": fill,
            "message": f"{bin_def.bin_id} {band.value} detected by simulated device at {fill:.2f}% fill",
            "sensor_status": SensorStatus.OK.value,
            "timestamp": iso_utc(timestamp),
            "message_id": alert_message_id or f"{message_id}-alert",
        }
        alert = AlertPayload.model_validate(alert_raw).model_dump(mode="json")
        alert_topic_name = alert_topic(bin_def.bin_id)

    return Sample(
        bin_def=bin_def,
        phase=phase,
        sample_index=sample_index,
        timestamp=timestamp,
        telemetry=telemetry,
        telemetry_topic=data_topic(bin_def.bin_id),
        alert=alert,
        alert_topic=alert_topic_name,
    )


# ------------------------------------------------------------------- REST client
def _http_json(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 5.0,
    token: str | None = None,
) -> tuple[int, Any]:
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers=headers,
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8") or "null"
            return response.status, json.loads(body)
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            body = json.loads(raw)
        except json.JSONDecodeError:
            body = raw
        return exc.code, body
    except urllib.error.URLError as exc:
        raise SimulatorError(f"cannot reach backend API at {url}: {exc.reason}") from None
    except TimeoutError:
        raise SimulatorError(f"backend API request timed out: {url}") from None


def register_bin(
    api_url: str, bin_def: ScenarioBin, *, timeout: float = 5.0, token: str | None = None
) -> str:
    """Register a bin through the REST API; returns 'registered' or 'already_registered'."""
    base = api_url.rstrip("/")
    code, body = _http_json(
        "POST",
        f"{base}/api/bins",
        bin_def.registration_payload(),
        timeout=timeout,
        token=token,
    )
    if code == 201:
        return "registered"
    if code == 409:
        code_get, existing = _http_json(
            "GET", f"{base}/api/bins/{bin_def.bin_id}", timeout=timeout, token=token
        )
        if code_get == 200:
            depth = existing.get("bin_depth_cm")
            if depth is not None and abs(float(depth) - bin_def.bin_depth_cm) > 0.01:
                logger.warning(
                    "Bin %s already registered with bin_depth_cm=%s (scenario expects %s); "
                    "simulated distances are computed with the scenario geometry",
                    bin_def.bin_id, depth, bin_def.bin_depth_cm,
                )
            return "already_registered"
        raise SimulatorError(f"bin {bin_def.bin_id} reported as duplicate (409) but could not be fetched: {existing}")
    raise SimulatorError(f"failed to register bin {bin_def.bin_id}: HTTP {code} {body}")


def register_scenario_bins(
    api_url: str, scenario: Scenario, *, timeout: float = 5.0, token: str | None = None
) -> dict[str, str]:
    results: dict[str, str] = {}
    for bin_def in scenario.bins:
        results[bin_def.bin_id] = register_bin(api_url, bin_def, timeout=timeout, token=token)
    return results


# -------------------------------------------------------------------- MQTT publisher
class MqttPublisher:
    """Small synchronous wrapper around paho-mqtt with reconnect support."""

    def __init__(
        self,
        host: str,
        port: int,
        *,
        client_id: str | None = None,
        keepalive: int = 30,
        username: str | None = None,
        password: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.keepalive = keepalive
        self.client_id = client_id or f"smartwaste-simulator-{uuid.uuid4().hex[:8]}"
        self._connected = threading.Event()
        self._disconnect_reason: str | None = None
        self._client = mqtt.Client(
            callback_api_version=CallbackAPIVersion.VERSION2,
            client_id=self.client_id,
            clean_session=True,
            protocol=mqtt.MQTTv311,
        )
        if username:
            self._client.username_pw_set(username, password or None)
        self._client.reconnect_delay_set(min_delay=1, max_delay=5)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._loop_started = False

    def _on_connect(self, client, userdata, flags, reason_code, properties=None) -> None:
        if getattr(reason_code, "is_failure", False):
            self._disconnect_reason = str(reason_code)
            self._connected.clear()
            return
        self._connected.set()
        logger.info("MQTT connected to %s:%s as %s", self.host, self.port, self.client_id)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties=None) -> None:
        self._connected.clear()
        if getattr(reason_code, "is_failure", False):
            self._disconnect_reason = str(reason_code)

    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    def connect(self, *, timeout: float = 8.0) -> None:
        self._disconnect_reason = None
        try:
            if not self._loop_started:
                self._client.connect_async(self.host, self.port, keepalive=self.keepalive)
                self._client.loop_start()
                self._loop_started = True
            elif self._client._thread is None:  # paho's thread exited after a disconnect
                self._loop_started = False
                self._client.connect_async(self.host, self.port, keepalive=self.keepalive)
                self._client.loop_start()
                self._loop_started = True
            else:
                self._client.reconnect()
        except Exception as exc:
            raise SimulatorError(f"failed to start MQTT connection to {self.host}:{self.port}: {exc}") from None
        if not self._connected.wait(timeout):
            raise SimulatorError(
                f"could not connect to MQTT broker {self.host}:{self.port} within {timeout:.1f}s "
                f"({self._disconnect_reason or 'no response'}). Is Mosquitto running?"
            )

    def disconnect(self) -> None:
        self._connected.clear()
        try:
            self._client.disconnect()
        except Exception:  # pragma: no cover - best effort
            pass
        # paho's network thread terminates after ``disconnect()``; stop and
        # join it so the next ``connect()`` starts a fresh loop thread.
        self._stop_loop()

    def _stop_loop(self) -> None:
        if self._loop_started:
            try:
                self._client.loop_stop()
            except Exception:  # pragma: no cover - best effort
                pass
            self._loop_started = False

    def close(self) -> None:
        self.disconnect()

    def publish(self, topic: str, payload: str, *, qos: int = 1, timeout: float = 5.0) -> bool:
        if not self.connected:
            return False
        try:
            info = self._client.publish(topic, payload.encode("utf-8"), qos=qos)
            info.wait_for_publish(timeout=timeout)
            return info.is_published()
        except Exception as exc:  # pragma: no cover - network edge
            logger.warning("MQTT publish failed for %s: %s", topic, exc)
            self._connected.clear()
            return False


# ----------------------------------------------------------------------- run loop
@dataclass
class RunStats:
    telemetry_published: int = 0
    alerts_published: int = 0
    dropped_disconnected: int = 0
    silent_samples: int = 0
    publish_failures: int = 0
    disconnect_windows_triggered: int = 0
    reconnects: int = 0
    iterations: int = 0
    per_bin_published: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "telemetry_published": self.telemetry_published,
            "alerts_published": self.alerts_published,
            "dropped_disconnected": self.dropped_disconnected,
            "silent_samples": self.silent_samples,
            "publish_failures": self.publish_failures,
            "disconnect_windows_triggered": self.disconnect_windows_triggered,
            "reconnects": self.reconnects,
            "iterations": self.iterations,
            "per_bin_published": dict(self.per_bin_published),
        }


def _window_at(scenario: Scenario, elapsed: float) -> BrokerDisconnectWindow | None:
    for window in scenario.broker_disconnect_windows:
        if window.at_seconds <= elapsed < window.end_seconds:
            return window
    return None


def run_scenario(
    scenario: Scenario,
    publisher: MqttPublisher,
    *,
    max_seconds: float | None = None,
    loop: bool = False,
    seed: int | None = None,
    publish_device_alert: bool = True,
    now_fn: Callable[[], datetime] = utc_now,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
    log_fn: Callable[[str], None] | None = None,
) -> RunStats:
    """Replay a scenario in real time against a connected publisher."""
    def log(message: str) -> None:
        if log_fn is not None:
            log_fn(message)
        else:
            logger.info("%s", message)

    stats = RunStats()
    rng = random.Random(seed) if seed is not None else random.Random()
    run_id = uuid.uuid4().hex[:10]
    total = scenario.total_duration_seconds
    if total <= 0:
        return stats

    iteration = 0
    sequence = 0
    run_started = monotonic_fn()
    started = run_started
    next_sample: dict[tuple[int, str], int] = {}
    last_band: dict[str, BinStatus | None] = {bin_def.bin_id: None for bin_def in scenario.bins}
    in_window: BrokerDisconnectWindow | None = None

    while True:
        now_monotonic = monotonic_fn()
        # Wall-clock budget for the whole run (across loop iterations).
        if max_seconds is not None and (now_monotonic - run_started) >= max_seconds:
            log(f"Reached max duration of {max_seconds:.1f}s; stopping")
            break
        elapsed = now_monotonic - started
        if elapsed >= total:
            if not loop:
                break
            iteration += 1
            stats.iterations = iteration
            started = monotonic_fn()
            elapsed = 0.0
            next_sample.clear()
            last_band = {bin_def.bin_id: None for bin_def in scenario.bins}
            in_window = None
            log(f"Looping scenario '{scenario.name}' (iteration {iteration + 1})")

        window = _window_at(scenario, elapsed)
        if window is not None and window is not in_window:
            in_window = window
            stats.disconnect_windows_triggered += 1
            log(f"[{elapsed:6.1f}s] Simulated MQTT disconnection for {window.duration_seconds:.1f}s"
                + (f": {window.note}" if window.note else ""))
            publisher.disconnect()
        elif window is None and in_window is not None:
            in_window = None
            try:
                publisher.connect(timeout=8.0)
            except SimulatorError as exc:
                raise SimulatorError(f"reconnect after simulated disconnection failed: {exc}") from None
            stats.reconnects += 1
            log(f"[{elapsed:6.1f}s] MQTT reconnected; resuming publishes")

        for bin_def in scenario.bins:
            phase = bin_def.phase_at(elapsed)
            if phase is None:
                continue
            local = elapsed - phase.start_seconds
            key = (iteration, f"{bin_def.bin_id}:{phase.index}")
            k = next_sample.get(key, 0)
            count = phase.sample_count
            if phase.silent:
                if k == 0:
                    next_sample[key] = 1
                    stats.silent_samples += 1
                    log(f"[{elapsed:6.1f}s] {bin_def.bin_id} silent for {phase.duration_seconds:.1f}s"
                        + (f": {phase.note}" if phase.note else ""))
                continue

            while k < count and local >= phase.local_time_for(k):
                sequence += 1
                message_id = f"{bin_def.bin_id}-{run_id}-{iteration}-{sequence:05d}"
                timestamp = now_fn().astimezone(UTC)
                sample = build_telemetry_sample(
                    bin_def,
                    phase,
                    k,
                    timestamp=timestamp,
                    message_id=message_id,
                    rng=rng,
                    previous_band=last_band.get(bin_def.bin_id),
                    publish_device_alert=publish_device_alert,
                    alert_message_id=f"{bin_def.bin_id}-{run_id}-{iteration}-{sequence:05d}-alert",
                )
                if not publisher.connected:
                    stats.dropped_disconnected += 1
                    log(f"[{elapsed:6.1f}s] {bin_def.bin_id} publish skipped (simulated client disconnect)")
                else:
                    ok = publisher.publish(sample.telemetry_topic, sample.telemetry_json())
                    if ok:
                        stats.telemetry_published += 1
                        stats.per_bin_published[bin_def.bin_id] = stats.per_bin_published.get(bin_def.bin_id, 0) + 1
                        payload = sample.telemetry
                        band = BinStatus(payload["status"])
                        if payload["sensor_status"] == SensorStatus.OK.value:
                            last_band[bin_def.bin_id] = band
                        summary = (
                            f"fill={payload['fill_percentage']:.2f}% status={payload['status']}"
                            if payload["sensor_status"] == "OK"
                            else f"sensor_status={payload['sensor_status']} status={payload['status']}"
                        )
                        log(f"[{elapsed:6.1f}s] {bin_def.bin_id} data  {summary}")
                        if sample.alert is not None and sample.alert_topic is not None:
                            if publisher.publish(sample.alert_topic, sample.alert_json() or "{}"):
                                stats.alerts_published += 1
                                log(f"[{elapsed:6.1f}s] {bin_def.bin_id} alert {sample.alert['alert_type']}")
                            else:
                                stats.publish_failures += 1
                    else:
                        stats.publish_failures += 1
                        log(f"[{elapsed:6.1f}s] {bin_def.bin_id} publish failed")
                k += 1
            next_sample[key] = k

        sleep_fn(0.03)

    stats.iterations = iteration + 1
    return stats


# ----------------------------------------------------------------------------- CLI
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Simulate smart waste bins publishing telemetry to MQTT via the documented wire format.",
    )
    parser.add_argument(
        "scenario",
        nargs="?",
        help="Scenario name under simulator/scenarios (e.g. normal_operation) or path to a scenario JSON file",
    )
    parser.add_argument("--list", action="store_true", help="List available scenarios and exit")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help=f"Backend base URL (default: {DEFAULT_API_URL})")
    parser.add_argument("--api-token", default=DEFAULT_API_TOKEN, help="Bearer token for bin registration (default: SMARTWASTE_API_TOKEN from the environment/.env)")
    parser.add_argument("--broker-host", default=DEFAULT_BROKER_HOST, help=f"MQTT broker host (default: {DEFAULT_BROKER_HOST})")
    parser.add_argument("--broker-port", type=int, default=DEFAULT_BROKER_PORT, help=f"MQTT broker port (default: {DEFAULT_BROKER_PORT})")
    parser.add_argument("--mqtt-username", default=DEFAULT_MQTT_USERNAME, help="MQTT username (default: MQTT_USERNAME from the environment/.env)")
    parser.add_argument("--mqtt-password", default=DEFAULT_MQTT_PASSWORD, help="MQTT password (prefer MQTT_PASSWORD in .env; CLI values are visible in process lists)")
    parser.add_argument("--client-id", default=None, help="MQTT client id (default: random per run)")
    parser.add_argument("--skip-registration", action="store_true", help="Do not call POST /api/bins before publishing")
    parser.add_argument("--duration", type=float, default=None, help="Stop after this many seconds (for demos/tests)")
    parser.add_argument("--loop", action="store_true", help="Repeat the scenario until interrupted")
    parser.add_argument("--seed", type=int, default=None, help="Random seed for sensor noise (reproducible runs)")
    parser.add_argument("--no-device-alerts", action="store_true", help="Do not publish to the /alert topic")
    parser.add_argument("--quiet", action="store_true", help="Only log warnings/errors and the final summary")
    return parser


def configure_logging(quiet: bool = False) -> None:
    logging.basicConfig(
        level=logging.WARNING if quiet else logging.INFO,
        format="%(asctime)s %(levelname)-7s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list:
        for name, description in list_scenarios():
            print(f"{name:24s} {description}")
        return 0
    if not args.scenario:
        parser.print_help()
        return 2

    configure_logging(args.quiet)
    try:
        scenario = load_scenario(args.scenario)
    except SimulatorError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    print(f"Scenario : {scenario.name}")
    print(f"About    : {scenario.description}")
    print(f"Bins     : {', '.join(b.bin_id for b in scenario.bins)}")
    print(f"Duration : {scenario.total_duration_seconds:.0f}s (simulated data)")

    try:
        if args.skip_registration:
            print("Skipping bin registration (--skip-registration)")
        else:
            results = register_scenario_bins(args.api_url, scenario, token=args.api_token)
            for bin_id, result in results.items():
                print(f"  bin {bin_id}: {result}")

        publisher = MqttPublisher(
            args.broker_host,
            args.broker_port,
            client_id=args.client_id,
            username=args.mqtt_username,
            password=args.mqtt_password,
        )
        publisher.connect(timeout=10.0)
        try:
            stats = run_scenario(
                scenario,
                publisher,
                max_seconds=args.duration,
                loop=args.loop,
                seed=args.seed,
                publish_device_alert=not args.no_device_alerts,
            )
        finally:
            publisher.close()
    except SimulatorError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped by user")
        return 130

    summary = stats.as_dict()
    print(
        "Done: telemetry_published={telemetry_published} alerts_published={alerts_published} "
        "dropped_disconnected={dropped_disconnected} publish_failures={publish_failures} "
        "iterations={iterations}".format(**summary)
    )
    print("Per-bin telemetry: " + json.dumps(summary["per_bin_published"], sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
