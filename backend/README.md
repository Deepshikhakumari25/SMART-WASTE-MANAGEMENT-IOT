# Backend — Smart Waste Management API

FastAPI service that ingests MQTT telemetry from smart bins, stores bin state
and history in PostgreSQL, automates alerts, detects collections and serves the
REST API used by the dashboard.

## Layout

```
backend/
  app/
    main.py                 FastAPI app factory, CORS, lifespan (MQTT subscriber + offline monitor)
    config.py               pydantic-settings configuration (loads root .env)
    database.py             SQLAlchemy engine/session, connectivity check
    logging_config.py       JSON structured logging
    models/                 SQLAlchemy ORM: bins, bin_readings, alerts, collection_records
    schemas/                Pydantic request/response + MQTT wire schemas
    mqtt/
      topics.py             Topic construction/parsing/validation
      subscriber.py         paho-mqtt subscriber with auto-reconnect and metrics
    services/
      ingestion.py          TelemetryIngestor: validation, dedupe, filtering, persistence
      alerts.py             Alert state machine + device alert reconciliation
      offline_monitor.py    Background sweep that marks silent bins OFFLINE
      collections.py        Manual collection recording/reset logic
      metrics.py            Thread-safe counters exposed via /api/health
    analytics/
      trends.py             Pandas daily aggregation, waste estimate, comparisons
      predictions.py        Robust linear regression time-to-full estimation
    routes/                 health, bins, readings, alerts, analytics
    utils/
      sensor.py             HC-SR04 echo→distance, fill formula, range checks, median filter
      classification.py     Enums and fill-band classification
      time.py               UTC helpers
  alembic/                  Migration environment + 0001_initial_schema.py
  tests/                    unit, api, integration (incl. live MQTT), 351 tests
  alembic.ini
  requirements.txt          Runtime pins
  requirements-dev.txt      Runtime + pytest + httpx
```

## Environment

Copy the repository root `.env.example` to `.env` and adjust values. The
backend loads the root `.env` (or `backend/.env` if present); real environment
variables take precedence. Never commit a real `.env`.

| Variable | Default | Notes |
| --- | --- | --- |
| `DATABASE_URL` | **required** | PostgreSQL URL. `postgresql+pg8000://user:pass@host:5432/smartwaste` is recommended (pure-Python driver). |
| `TEST_DATABASE_URL` | – | Used by pytest; database name must end in `_test` (created/reset automatically). |
| `ENVIRONMENT` / `LOG_LEVEL` | `development` / `INFO` | Runtime metadata and logging level. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated browser origins. |
| `BIN_OFFLINE_AFTER_SECONDS` | `30` | Silence after which the offline monitor marks a bin OFFLINE. |
| `OFFLINE_CHECK_INTERVAL_SECONDS` | `5` | Offline monitor sweep period. |
| `MAX_CLOCK_SKEW_SECONDS` | `300` | Future timestamps beyond this are rejected. |
| `SENSOR_MEDIAN_WINDOW` | `5` | Rolling median window per bin. |
| `COLLECTION_DROP_THRESHOLD_PERCENTAGE` | `25` | Fill drop (pp) that triggers telemetry collection detection. |
| `MQTT_ENABLED` | `true` | Set `false` to run the API without a broker. |
| `MQTT_BROKER_HOST` / `MQTT_PORT` | `localhost` / `1883` | Broker address. |
| `MQTT_CLIENT_ID` | `smartwaste-backend` | MQTT client id. |
| `MQTT_USERNAME` / `MQTT_PASSWORD` | empty | Optional broker credentials. |
| `MQTT_DATA_TOPIC` / `MQTT_ALERT_TOPIC` | `smartwaste/bin/+/data` / `smartwaste/bin/+/alert` | Subscription filters. |

## Running

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
```

- Default documented port is `8000`; this workspace's local `.env` uses
  `8010` because port 8000 was already occupied on the host. Choose any free
  port and keep `API_BASE_URL` / `VITE_API_PROXY_TARGET` in sync.
- Swagger UI: `/docs`; ReDoc: `/redoc`; OpenAPI JSON: `/openapi.json`.
- Health: `GET /api/health` — verifies the database, MQTT connection status and
  ingestion/alert/offline-monitor metrics.

### Dependency notes

- `SQLAlchemy==2.0.43` is pinned: SQLAlchemy 2.1.x failed on Python 3.14 with a
  C-extension import error in this environment. Do not upgrade casually.
- `pg8000==1.31.8` is a pure-Python PostgreSQL driver; `psycopg` wheels were
  not usable here. `DATABASE_URL` also accepts `postgresql://` and
  `postgresql+psycopg://` (the latter requires installing psycopg yourself).
- Other pins: FastAPI 0.168.2, Uvicorn 0.58.0, Alembic 1.20.1,
  pydantic-settings 2.16.4, paho-mqtt 2.2.0, pandas 3.1.2, numpy 2.5.5,
  python-dotenv 1.2.4; dev: pytest 9.2.0, httpx 0.29.0.

## Database

Four tables, created by Alembic revision `0001_initial_schema` (reversible):

| Table | Key columns / constraints |
| --- | --- |
| `bins` | `bin_id` unique (1–32 chars, `^[A-Za-z0-9][A-Za-z0-9_-]*$`), location, latitude/longitude range checks, installation_date, active_status, geometry (`bin_depth_cm` 0–400, `sensor_min_cm` ≥ 0, `sensor_max_cm > sensor_min_cm`, `sensor_min_cm < bin_depth_cm`), `is_simulated`, current state (`current_fill_percentage`, `current_status`, `current_sensor_status`, `last_threshold_status`, `last_distance_cm`, `last_seen_at`, `last_reading_at`). |
| `bin_readings` | FK `bin_id → bins.bin_id` (cascade delete); `distance_cm` (filtered), `raw_distance_cm`, `fill_percentage`, temperature/humidity, `sensor_status`, `status`, `recorded_at`, `received_at`, unique `message_key` for deduplication; indexes on `(bin_id, recorded_at DESC)`, `recorded_at`, `(bin_id, sensor_status)`; numeric check constraints. |
| `alerts` | FK `bin_id → bins.bin_id`; `alert_type` (MONITOR/ALMOST_FULL/CRITICAL/OFFLINE/SENSOR_ERROR), `fill_percentage`, `message`, `acknowledged`, `acknowledged_at`, `resolved_at`, timestamps; partial unique index prevents more than one active alert per `(bin_id, alert_type)`. |
| `collection_records` | FK `bin_id → bins.bin_id`; `collected_at`, `fill_before_percentage`, `fill_after_percentage`, `collected_by`, `notes`, `source` (`manual` or `telemetry_detected`). |

Migration commands (from `backend/`):

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current      # 0001_initial_schema (head)
.\.venv\Scripts\python.exe -m alembic downgrade base
.\.venv\Scripts\python.exe -m alembic check        # no new upgrade operations
```

## Ingestion pipeline

`TelemetryIngestor.handle_message(topic, payload)` (`app/services/ingestion.py`)
runs inside the MQTT callback thread. Every message resolves to an outcome and
is counted in the health metrics:

1. Parse topic (`smartwaste/bin/{bin_id}/{data|alert}`) — invalid topics are
   counted as `invalid_topic`.
2. `/alert` messages go to `reconcile_device_alert` (advisory only). `/data`
   messages continue below.
3. Decode JSON and validate against `TelemetryPayload`/`AlertPayload`
   (`extra="forbid"`). Invalid payloads → `rejected_invalid`.
4. Topic vs payload `bin_id` mismatch → `rejected_invalid`.
5. Timestamp in the future by more than `MAX_CLOCK_SKEW_SECONDS` →
   `rejected_future`.
6. Unknown bin → `unknown_bin`; inactive bin readings are not applied.
7. Deduplicate via deterministic `message_key` (SHA-256 of bin id + message id
   or canonical payload) → duplicates counted and not re-stored.
8. Non-OK `sensor_status` payloads are stored as error events with null
   distance/fill; server-side `calculate_fill_percentage` validates distance
   against the bin's sensor range. `OutOfRangeError` is stored as an error
   reading (`sensor_status=OUT_OF_RANGE`, raw distance kept, null distance/fill).
9. A client-supplied `fill_percentage`/`status` that disagrees with the
   server-calculated fill (tolerance 1.0 pp) or band is rejected.
10. Timestamps older than the bin's `last_reading_at` are stored verbatim as
    historical readings without changing state or alerts (counted as
    `historical`).
11. Valid live readings pass through the per-bin rolling median filter, then
    collection detection: a filtered drop of ≥ 25 pp that lands at ≤ 20 % fill
    resets the window and creates a `telemetry_detected` collection record.
12. Alert automation, bin state update, and commit. `last_seen_at` uses the
    server clock; `last_reading_at` uses the payload timestamp.

Exact transition rules are documented in `docs/architecture/architecture.md`.

## Tests

From `backend/`:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -o addopts="" -q -p no:cacheprovider -p no:warnings
```

Last recorded run: **351 passed**. Coverage by file:

| Area | Tests |
| --- | --- |
| Unit: sensor (56), classification (30), telemetry validation (49), topics (18), alerts (16), offline monitor (10), predictions (14), trends (6) | 199 |
| API: bins, readings/alerts, analytics, system endpoints | 102 |
| Integration: ingestion pipeline, live MQTT (compose Mosquitto + PostgreSQL) | 50 |

Notes:

- `pytest.ini` sets `addopts = -q`; pass `-o addopts=""` if you want verbose
  output without double-quiet summaries.
- `tests/conftest.py` resets and migrates the database named in
  `TEST_DATABASE_URL` (must end in `_test`), disables MQTT/offline monitor for
  the API/ingestion suites, and the live MQTT tests start an actual subscriber
  against `localhost:1883`. PostgreSQL and Mosquitto must be running
  (`docker compose up -d`).

## Related docs

- [Architecture](../docs/architecture/architecture.md)
- [API reference](../docs/api/api_reference.md)
- [Deployment guide](../docs/deployment/deployment_guide.md)
- [Test plan](../docs/testing/test_plan.md) · [Test results](../docs/testing/test_results.md) · [Integration report](../docs/testing/integration_report.md)
