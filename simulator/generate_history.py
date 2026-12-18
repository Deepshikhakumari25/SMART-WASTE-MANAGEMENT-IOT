#!/usr/bin/env python3
"""Generate realistic *simulated* historical readings and publish them via MQTT.

The backend's analytics endpoints (fill trends, overview and time-to-full
predictions) need history. This script generates deterministic sawtooth fill
curves for the five demonstration bins, converts every point to an HC-SR04
distance with the same sensor code the backend uses, validates it with the
shared MQTT wire schema and writes a CSV sample.

When publishing is enabled, readings are sent for each bin newest-first so the
newest point is accepted as the bin's current state and every older point is
stored verbatim as historical telemetry (no alert noise, no median-filter
effects). All generated data is simulated and must be labelled as such.

Usage (from the repository root):

    backend\\.venv\\Scripts\\python.exe simulator\\generate_history.py --hours 72
    backend\\.venv\\Scripts\\python.exe simulator\\generate_history.py --no-publish
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import random
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

SIMULATOR_DIR = Path(__file__).resolve().parent
if str(SIMULATOR_DIR) not in sys.path:
    sys.path.insert(0, str(SIMULATOR_DIR))

import bin_simulator as sim  # noqa: E402
from app.schemas.telemetry import TelemetryPayload  # noqa: E402
from app.utils.classification import BinStatus, SensorStatus, classify_fill  # noqa: E402
from app.utils.sensor import calculate_fill_percentage  # noqa: E402

ROOT_DIR = SIMULATOR_DIR.parent
DEFAULT_CSV_PATH = ROOT_DIR / "data" / "sample_historical_readings.csv"
CSV_COLUMNS = [
    "bin_id",
    "location",
    "timestamp",
    "distance_cm",
    "fill_percentage",
    "status",
    "sensor_status",
    "temperature",
    "humidity",
    "message_id",
    "source",
]

# Per-bin behaviour for the generated sawtooth curve. Quantities are in
# percentage points (pp) and hours.
BIN_PROFILES: dict[str, dict[str, float]] = {
    "BIN001": {"start_fill": 14.0, "growth_pp_per_hour": 4.6, "collection_period_h": 18.0, "first_collection_h": 9.0},
    "BIN002": {"start_fill": 26.0, "growth_pp_per_hour": 5.1, "collection_period_h": 15.0, "first_collection_h": 5.0},
    "BIN003": {"start_fill": 8.0, "growth_pp_per_hour": 3.7, "collection_period_h": 22.0, "first_collection_h": 14.0},
    "BIN004": {"start_fill": 35.0, "growth_pp_per_hour": 5.9, "collection_period_h": 13.0, "first_collection_h": 7.0},
    "BIN005": {"start_fill": 20.0, "growth_pp_per_hour": 4.1, "collection_period_h": 20.0, "first_collection_h": 11.0},
}
RESIDUAL_FILL_PP = 4.0
MAX_SIMULATED_FILL_PP = 93.0


@dataclass(frozen=True)
class HistoryPoint:
    bin_id: str
    location: str
    timestamp: datetime
    distance_cm: float
    fill_percentage: float
    status: str
    sensor_status: str
    temperature: float
    humidity: float
    message_id: str
    source: str = "simulated_history"

    def as_row(self) -> dict[str, Any]:
        return {
            "bin_id": self.bin_id,
            "location": self.location,
            "timestamp": sim.iso_utc(self.timestamp),
            "distance_cm": f"{self.distance_cm:.2f}",
            "fill_percentage": f"{self.fill_percentage:.2f}",
            "status": self.status,
            "sensor_status": self.sensor_status,
            "temperature": f"{self.temperature:.1f}",
            "humidity": f"{self.humidity:.1f}",
            "message_id": self.message_id,
            "source": self.source,
        }

    def payload(self) -> dict[str, Any]:
        raw = {
            "bin_id": self.bin_id,
            "distance_cm": self.distance_cm,
            "fill_percentage": self.fill_percentage,
            "status": self.status,
            "sensor_status": self.sensor_status,
            "timestamp": sim.iso_utc(self.timestamp),
            "temperature": self.temperature,
            "humidity": self.humidity,
            "message_id": self.message_id,
        }
        return TelemetryPayload.model_validate(raw).model_dump(mode="json")


def _target_fill_curve(
    profile: dict[str, float],
    *,
    hours_elapsed: float,
    hour_of_day: float,
    collections: list[float],
) -> float:
    """Fill level at ``hours_elapsed`` after the start of the backfill window.

    The curve rises steadily from the profile's starting fill, drops to a small
    residual at each scheduled collection, and then rises again. Growth is
    slightly faster during daytime hours (07:00-21:00 UTC).
    """
    daytime_boost = 1.15 if 7.0 <= hour_of_day < 21.0 else 0.8
    completed = [moment for moment in collections if moment <= hours_elapsed]
    if not completed:
        base_fill = profile["start_fill"]
        elapsed_since_reset = hours_elapsed
    else:
        base_fill = RESIDUAL_FILL_PP
        elapsed_since_reset = hours_elapsed - max(completed)
    fill = base_fill + profile["growth_pp_per_hour"] * daytime_boost * elapsed_since_reset
    return min(MAX_SIMULATED_FILL_PP, fill)


def generate_history(
    bin_defs: list[sim.ScenarioBin],
    *,
    hours: float = 72.0,
    interval_minutes: float = 30.0,
    end_time: datetime | None = None,
    seed: int = 42,
) -> list[HistoryPoint]:
    """Return simulated history points sorted oldest-first."""
    if hours <= 0 or hours > 24 * 30:
        raise sim.SimulatorError("hours must be between 0 and 720")
    if interval_minutes <= 0 or interval_minutes > 24 * 60:
        raise sim.SimulatorError("interval_minutes must be between 0 and 1440")

    end = (end_time or sim.utc_now()).astimezone(UTC).replace(second=0, microsecond=0) - timedelta(minutes=2)
    interval = timedelta(minutes=interval_minutes)
    start = end - timedelta(hours=hours)
    step_count = int(hours * 60 / interval_minutes) + 1
    rng = random.Random(seed)

    points: list[HistoryPoint] = []
    for bin_def in bin_defs:
        profile = BIN_PROFILES.get(bin_def.bin_id)
        if profile is None:
            profile = {
                "start_fill": 15.0,
                "growth_pp_per_hour": 4.0,
                "collection_period_h": 18.0,
                "first_collection_h": 9.0,
            }
        collections: list[float] = []
        moment = profile["first_collection_h"]
        while moment < hours + profile["collection_period_h"]:
            collections.append(round(moment, 6))
            moment += profile["collection_period_h"]
        rng_bin = random.Random(f"{seed}:{bin_def.bin_id}")
        for index in range(step_count):
            stamp = start + interval * index
            hours_elapsed = (stamp - start).total_seconds() / 3600.0
            hour_of_day = stamp.hour + stamp.minute / 60.0
            target_fill = _target_fill_curve(
                profile,
                hours_elapsed=hours_elapsed,
                hour_of_day=hour_of_day,
                collections=collections,
            )
            if 0 < index < step_count - 1 and any(
                abs(hours_elapsed - collection_moment) < interval_minutes / 60.0 / 2
                for collection_moment in collections
            ):
                target_fill = RESIDUAL_FILL_PP
            base_distance = sim.fill_to_distance(
                target_fill,
                bin_def.bin_depth_cm,
                bin_def.sensor_min_cm,
                bin_def.sensor_max_cm,
            )
            noisy_distance = round(
                min(
                    max(base_distance + rng_bin.gauss(0.0, 0.18), bin_def.sensor_min_cm),
                    bin_def.sensor_max_cm,
                ),
                2,
            )
            fill = calculate_fill_percentage(
                noisy_distance,
                bin_def.bin_depth_cm,
                bin_def.sensor_min_cm,
                bin_def.sensor_max_cm,
            )
            band = classify_fill(fill)
            temperature = round(24.0 + 5.0 * math.sin(2 * math.pi * (hour_of_day - 8.0) / 24.0) + 2.5, 1)
            humidity = round(58.0 - 9.0 * math.sin(2 * math.pi * (hour_of_day - 8.0) / 24.0), 1)
            points.append(
                HistoryPoint(
                    bin_id=bin_def.bin_id,
                    location=bin_def.location,
                    timestamp=stamp,
                    distance_cm=noisy_distance,
                    fill_percentage=fill,
                    status=band.value,
                    sensor_status=SensorStatus.OK.value,
                    temperature=temperature,
                    humidity=humidity,
                    message_id=f"{bin_def.bin_id}-hist-{stamp.strftime('%Y%m%d%H%M')}",
                )
            )
    points.sort(key=lambda point: (point.timestamp, point.bin_id))
    return points


def write_csv(points: list[HistoryPoint], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for point in points:
            writer.writerow(point.as_row())


def publish_history(
    points: list[HistoryPoint],
    publisher: sim.MqttPublisher,
    *,
    delay_seconds: float = 0.01,
    log_fn=print,
) -> dict[str, int]:
    """Publish newest-first per bin; returns published/failed counts."""
    published = 0
    failed = 0
    by_bin: dict[str, list[HistoryPoint]] = {}
    for point in points:
        by_bin.setdefault(point.bin_id, []).append(point)
    for bin_id in sorted(by_bin):
        newest_first = sorted(by_bin[bin_id], key=lambda point: point.timestamp, reverse=True)
        for point in newest_first:
            payload = point.payload()
            ok = publisher.publish(sim.data_topic(point.bin_id), json.dumps(payload, separators=(",", ":")))
            if ok:
                published += 1
            else:
                failed += 1
            if delay_seconds > 0:
                time.sleep(delay_seconds)
        log_fn(
            f"  {bin_id}: {len(newest_first)} historical readings published "
            f"({sim.iso_utc(newest_first[-1].timestamp)} .. {sim.iso_utc(newest_first[0].timestamp)})"
        )
    return {"published": published, "failed": failed}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate and publish simulated historical bin telemetry (clearly labelled simulated data)."
    )
    parser.add_argument("--hours", type=float, default=72.0, help="History window in hours (default: 72)")
    parser.add_argument(
        "--interval-minutes", type=float, default=30.0, help="Minutes between generated readings (default: 30)"
    )
    parser.add_argument("--seed", type=int, default=42, help="Random seed for reproducible data (default: 42)")
    parser.add_argument("--api-url", default=sim.DEFAULT_API_URL, help="Backend base URL for bin registration")
    parser.add_argument("--api-token", default=sim.DEFAULT_API_TOKEN, help="Bearer token for bin registration (default: SMARTWASTE_API_TOKEN from the environment/.env)")
    parser.add_argument("--broker-host", default=sim.DEFAULT_BROKER_HOST)
    parser.add_argument("--broker-port", type=int, default=sim.DEFAULT_BROKER_PORT)
    parser.add_argument("--mqtt-username", default=sim.DEFAULT_MQTT_USERNAME, help="MQTT username (default: MQTT_USERNAME from the environment/.env)")
    parser.add_argument("--mqtt-password", default=sim.DEFAULT_MQTT_PASSWORD, help="MQTT password (prefer MQTT_PASSWORD in .env)")
    parser.add_argument(
        "--csv-out",
        default=str(DEFAULT_CSV_PATH),
        help=f"CSV output path (default: {DEFAULT_CSV_PATH})",
    )
    parser.add_argument("--no-publish", action="store_true", help="Only generate the CSV; do not contact backend or broker")
    parser.add_argument("--skip-registration", action="store_true", help="Do not call POST /api/bins")
    parser.add_argument("--publish-delay", type=float, default=0.01, help="Delay between MQTT publishes in seconds")
    parser.add_argument(
        "--scenario-file",
        default="normal_operation",
        help="Scenario whose bin definitions (IDs, locations, geometry) are used",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
    try:
        scenario = sim.load_scenario(args.scenario_file)
        points = generate_history(
            list(scenario.bins),
            hours=args.hours,
            interval_minutes=args.interval_minutes,
            seed=args.seed,
        )
    except sim.SimulatorError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    csv_path = Path(args.csv_out)
    write_csv(points, csv_path)
    first = min(point.timestamp for point in points)
    last = max(point.timestamp for point in points)
    print(
        f"Generated {len(points)} simulated historical readings for "
        f"{len({point.bin_id for point in points})} bins ({sim.iso_utc(first)} .. {sim.iso_utc(last)})"
    )
    print(f"CSV sample written to: {csv_path}")

    if args.no_publish:
        print("--no-publish set: backend and MQTT broker were not contacted")
        return 0

    try:
        if not args.skip_registration:
            results = sim.register_scenario_bins(args.api_url, scenario, token=args.api_token)
            for bin_id, result in results.items():
                print(f"  bin {bin_id}: {result}")
        publisher = sim.MqttPublisher(
            args.broker_host,
            args.broker_port,
            username=args.mqtt_username,
            password=args.mqtt_password,
        )
        publisher.connect(timeout=10.0)
        try:
            result = publish_history(points, publisher, delay_seconds=args.publish_delay)
        finally:
            publisher.close()
    except sim.SimulatorError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(f"Published {result['published']} messages, {result['failed']} failures (newest-first per bin)")
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
