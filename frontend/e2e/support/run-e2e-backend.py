"""Prepare and run the isolated Smart Waste E2E backend.

- Database: ``smartwaste_e2e`` on the compose PostgreSQL (never the dev DB).
- Port: 8012 (the dev backend stays on 8011, the energy project on 8010).
- Resets only the E2E database, applies Alembic migrations and seeds
  realistic demo data. No credentials or .env values are printed.

Invoked by Playwright's webServer as:
    backend\\.venv\\Scripts\\python.exe frontend/e2e/support/run-e2e-backend.py
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
E2E_DB_NAME = "smartwaste_e2e"
E2E_PORT = 8012
E2E_JWT_SECRET = "e2e-only-jwt-secret-not-for-deployment"


def _e2e_database_url() -> str:
    from dotenv import dotenv_values
    from sqlalchemy.engine import make_url

    values = dotenv_values(ROOT / ".env")
    base = values.get("TEST_DATABASE_URL") or values.get("DATABASE_URL")
    if not base:
        raise SystemExit("TEST_DATABASE_URL is not configured in .env")
    url = make_url(base).set(database=E2E_DB_NAME)
    if url.database != E2E_DB_NAME or not E2E_DB_NAME.endswith("_e2e"):
        raise SystemExit("Refusing to use a database that is not the isolated E2E database")
    return url.render_as_string(hide_password=False)


def _ensure_database(url: str) -> None:
    import pg8000.dbapi
    from sqlalchemy.engine import make_url

    parsed = make_url(url)
    connection = pg8000.dbapi.connect(
        user=parsed.username,
        password=parsed.password,
        host=parsed.host or "localhost",
        port=parsed.port or 5432,
        database="postgres",
    )
    connection.autocommit = True
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (E2E_DB_NAME,))
        if cursor.fetchone() is None:
            cursor.execute(f'CREATE DATABASE "{E2E_DB_NAME}"')
        cursor.close()
    finally:
        connection.close()


def _migrate() -> None:
    from alembic import command
    from alembic.config import Config

    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    command.upgrade(config, "head")


def _seed() -> None:
    from sqlalchemy import text

    from app.config import get_settings
    from app.database import SessionLocal, engine
    from app.models import (
        Alert,
        Bin,
        BinReading,
        CollectionRecord,
        CollectionSchedule,
        Crew,
        Vehicle,
    )
    from app.schemas.collection_planning import RouteCreate
    from app.services.collection_planning import create_route
    from app.utils.classification import classify_fill

    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE TABLE refresh_tokens, users, route_stops, collection_routes, "
                "collection_schedules, vehicles, crews, collection_records, alerts, "
                "bin_readings, bins RESTART IDENTITY CASCADE"
            )
        )

    scenario = json.loads(
        (ROOT / "simulator" / "scenarios" / "normal_operation.json").read_text(encoding="utf-8")
    )
    fills = [92.4, 84.2, 63.5, 27.8, 41.3]
    rng = random.Random(42)
    now = datetime.now(UTC)

    with SessionLocal() as session:
        bins: list[Bin] = []
        for definition, fill in zip(scenario["bins"], fills):
            depth = float(definition["bin_depth_cm"])
            distance = round(depth * (1.0 - fill / 100.0), 2)
            status = classify_fill(fill)
            bin_row = Bin(
                bin_id=definition["bin_id"],
                location=definition["location"],
                latitude=float(definition["latitude"]),
                longitude=float(definition["longitude"]),
                installation_date=date.fromisoformat(definition["installation_date"]),
                active_status=True,
                bin_depth_cm=depth,
                sensor_min_cm=float(definition["sensor_min_cm"]),
                sensor_max_cm=float(definition["sensor_max_cm"]),
                is_simulated=True,
                current_fill_percentage=fill,
                current_status=status.value,
                current_sensor_status="OK",
                last_threshold_status=status.value,
                last_distance_cm=distance,
                last_seen_at=now,
                last_reading_at=now,
            )
            session.add(bin_row)
            bins.append(bin_row)

        # Inactive bin for lifecycle/UI tests.
        session.add(
            Bin(
                bin_id="BIN006",
                location="Old depot - retired bay (simulated)",
                latitude=12.95,
                longitude=77.57,
                installation_date=date(2025, 6, 1),
                active_status=False,
                bin_depth_cm=40.0,
                sensor_min_cm=2.0,
                sensor_max_cm=45.0,
                is_simulated=True,
                current_status="OFFLINE",
                current_sensor_status="NO_DATA",
            )
        )
        session.flush()

        # 48 h of readings (2 h interval) trending towards the current fill.
        for bin_row in bins:
            current = float(bin_row.current_fill_percentage or 0.0)
            for index in range(24):
                recorded_at = now - timedelta(hours=2 * (23 - index))
                fill = max(
                    0.0,
                    min(100.0, current - (23 - index) * 0.8 + rng.uniform(-0.6, 0.6)),
                )
                distance = round(bin_row.bin_depth_cm * (1.0 - fill / 100.0), 2)
                session.add(
                    BinReading(
                        bin_id=bin_row.bin_id,
                        distance_cm=distance,
                        raw_distance_cm=distance,
                        fill_percentage=round(fill, 2),
                        temperature=27.5,
                        humidity=55.0,
                        sensor_status="OK",
                        status=classify_fill(fill).value,
                        message_key=hashlib.sha256(
                            f"e2e-{bin_row.bin_id}-{index}".encode()
                        ).hexdigest(),
                        recorded_at=recorded_at,
                    )
                )

        alert_specs = [
            ("BIN001", "CRITICAL", 92.4, "BIN001 is CRITICAL at 92.40% fill (90-100%). Collect immediately."),
            ("BIN002", "ALMOST_FULL", 84.2, "BIN002 reached ALMOST_FULL level at 84.20% fill (80-89%). Schedule a collection."),
            ("BIN003", "MONITOR", 63.5, "BIN003 reached MONITOR level at 63.50% fill (50-79%). Plan a collection."),
        ]
        for bin_id, alert_type, fill, message in alert_specs:
            session.add(
                Alert(
                    bin_id=bin_id,
                    alert_type=alert_type,
                    fill_percentage=fill,
                    message=message,
                )
            )
        session.add(
            Alert(
                bin_id="BIN004",
                alert_type="MONITOR",
                fill_percentage=55.0,
                message="BIN004 reached MONITOR level at 55.00% fill (50-79%).",
                acknowledged=True,
                acknowledged_at=now - timedelta(hours=5),
                resolved_at=now - timedelta(hours=4),
            )
        )
        session.add_all(
            [
                CollectionRecord(
                    bin_id="BIN004",
                    collected_at=now - timedelta(days=1),
                    fill_before_percentage=70.0,
                    fill_after_percentage=5.0,
                    collected_by="Crew North",
                    notes="Morning pickup",
                    source="manual",
                ),
                CollectionRecord(
                    bin_id="BIN005",
                    collected_at=now - timedelta(days=3),
                    fill_before_percentage=88.0,
                    fill_after_percentage=8.0,
                    collected_by="Telemetry",
                    notes="Detected fill drop",
                    source="telemetry_detected",
                ),
            ]
        )

        truck1 = Vehicle(
            vehicle_code="TRUCK-1",
            name="Compactor 12",
            capacity_kg=8000,
            status="AVAILABLE",
            depot_latitude=12.9716,
            depot_longitude=77.5946,
        )
        truck2 = Vehicle(
            vehicle_code="TRUCK-2",
            name="Tipper 4",
            capacity_kg=5000,
            status="MAINTENANCE",
            depot_latitude=12.9352,
            depot_longitude=77.6245,
        )
        crew1 = Crew(crew_code="CREW-1", name="North zone crew", lead_name="A. Kumar")
        crew2 = Crew(crew_code="CREW-2", name="South zone crew", lead_name="S. Rao")
        session.add_all([truck1, truck2, crew1, crew2])
        session.commit()

        session.add_all(
            [
                CollectionSchedule(
                    name="Monday morning run",
                    day_of_week=0,
                    departure_time=time(7, 0),
                    vehicle_id=truck1.id,
                    crew_id=crew1.id,
                ),
                CollectionSchedule(
                    name="Thursday afternoon run",
                    day_of_week=3,
                    departure_time=time(14, 30),
                    vehicle_id=truck2.id,
                    crew_id=crew2.id,
                ),
            ]
        )
        session.commit()

        settings = get_settings()
        create_route(
            session,
            RouteCreate(name="Morning city-centre route", vehicle_id=truck1.id, crew_id=crew1.id),
            settings,
        )
        second = create_route(
            session,
            RouteCreate(
                name="Library and park route",
                vehicle_id=truck1.id,
                crew_id=crew2.id,
                bin_ids=["BIN002", "BIN003"],
            ),
            settings,
        )
        second.status = "CANCELLED"
        session.commit()

    print("E2E database prepared (isolated smartwaste_e2e, seeded demo data).")


def main() -> None:
    url = _e2e_database_url()
    _ensure_database(url)
    os.environ["DATABASE_URL"] = url
    os.environ["JWT_SECRET"] = E2E_JWT_SECRET
    os.environ.setdefault("MQTT_ENABLED", "false")
    os.environ.setdefault("OFFLINE_MONITOR_ENABLED", "false")
    os.environ["MQTT_CLIENT_ID"] = "smartwaste-e2e"
    os.environ["AUTH_RATE_LIMIT_MAX"] = "1000"
    os.environ["LOG_LEVEL"] = "WARNING"
    os.environ["CORS_ORIGINS"] = "http://127.0.0.1:5181,http://localhost:5181"

    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
    _migrate()
    _seed()

    os.chdir(BACKEND)
    # The venv python.exe on Windows is a launcher that spawns the base
    # interpreter as a child. Running the base interpreter directly (with the
    # venv's site-packages on PYTHONPATH) keeps the E2E backend a single
    # process, so Playwright can terminate it promptly at the end of a run.
    base_executable = getattr(sys, "_base_executable", sys.executable)
    site_packages = str(BACKEND / ".venv" / "Lib" / "site-packages")
    existing_path = os.environ.get("PYTHONPATH")
    os.environ["PYTHONPATH"] = os.pathsep.join(
        [entry for entry in (site_packages, existing_path) if entry]
    )
    os.execv(
        base_executable,
        [
            base_executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(E2E_PORT),
            "--log-level",
            "warning",
        ],
    )


if __name__ == "__main__":
    main()
