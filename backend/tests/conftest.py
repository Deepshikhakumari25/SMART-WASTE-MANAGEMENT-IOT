"""Pytest fixtures.

Backend tests run against a dedicated PostgreSQL database (``TEST_DATABASE_URL``,
defaulting to the ``smartwaste_test`` database on the compose PostgreSQL). The
database is created if missing, its public schema is reset and Alembic
migrations are applied once per test session. MQTT and the offline monitor are
disabled for the FastAPI test app; they are exercised in dedicated tests.
"""

from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from dotenv import dotenv_values
from sqlalchemy import text
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_file_env = dotenv_values(ROOT_DIR / ".env")


def _env(name: str, default: str | None = None) -> str | None:
    return os.environ.get(name) or _file_env.get(name) or default


TEST_DATABASE_URL = _env("TEST_DATABASE_URL")
if not TEST_DATABASE_URL:
    raise RuntimeError(
        "TEST_DATABASE_URL is not configured. Copy .env.example to .env and start "
        "PostgreSQL with `docker compose up -d` before running backend tests."
    )


def _prepare_test_database() -> None:
    """Create the test DB if needed and reset its schema for a clean migration run."""
    import pg8000.dbapi

    parsed = make_url(TEST_DATABASE_URL)
    database = parsed.database or "smartwaste_test"
    if not database.endswith("_test"):
        raise RuntimeError(
            f"Refusing to reset non-test database '{database}'; TEST_DATABASE_URL must end with '_test'"
        )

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
        cursor.execute("SELECT 1 FROM pg_database WHERE datname = %s", (database,))
        if cursor.fetchone() is None:
            cursor.execute(f'CREATE DATABASE "{database}"')
        cursor.close()
    finally:
        connection.close()

    connection = pg8000.dbapi.connect(
        user=parsed.username,
        password=parsed.password,
        host=parsed.host or "localhost",
        port=parsed.port or 5432,
        database=database,
    )
    connection.autocommit = True
    try:
        cursor = connection.cursor()
        cursor.execute("DROP SCHEMA IF EXISTS public CASCADE")
        cursor.execute("CREATE SCHEMA public")
        cursor.close()
    finally:
        connection.close()


_prepare_test_database()
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ["MQTT_ENABLED"] = "false"
os.environ["OFFLINE_MONITOR_ENABLED"] = "false"
os.environ["LOG_LEVEL"] = "WARNING"
os.environ.setdefault("JWT_SECRET", "pytest-only-jwt-secret-not-for-deployment")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402

_alembic_config = Config(str(BACKEND_DIR / "alembic.ini"))
_alembic_config.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
command.upgrade(_alembic_config, "head")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.security.passwords import hash_password  # noqa: E402
from app.security.settings import jwt_secret  # noqa: E402
from app.security.tokens import create_access_token  # noqa: E402
from app.utils.classification import UserRole  # noqa: E402
from app.utils.time import utc_now  # noqa: E402

# Test-only credentials: the shared client authenticates as an ADMIN so the
# existing behavioural tests exercise the real authentication/authorization
# path. Role-restriction tests use tokens for other roles explicitly.
_ADMIN_HASH = hash_password("test-admin-password")
_ADMIN_TOKEN = create_access_token(
    subject=1,
    username="test-admin",
    role=UserRole.ADMIN.value,
    secret=jwt_secret(),
    now=utc_now(),
    expires_delta=timedelta(hours=4),
)


@pytest.fixture(scope="session")
def _app_client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def client(_app_client):
    with SessionLocal() as session:
        session.add(
            User(
                username="test-admin",
                password_hash=_ADMIN_HASH,
                role=UserRole.ADMIN.value,
                is_active=True,
            )
        )
        session.commit()
    _app_client.headers["Authorization"] = f"Bearer {_ADMIN_TOKEN}"
    return _app_client


@pytest.fixture(autouse=True)
def _clean_database():
    with engine.begin() as connection:
        connection.execute(
            text(
                "TRUNCATE TABLE refresh_tokens, users, route_stops, collection_routes, "
                "collection_schedules, vehicles, crews, collection_records, alerts, "
                "bin_readings, bins RESTART IDENTITY CASCADE"
            )
        )
    yield


@pytest.fixture
def db_session():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture
def session_factory():
    return SessionLocal


@pytest.fixture
def settings():
    return get_settings()
