# Deployment & Operations Guide

This guide covers running the system locally (the verified configuration), the
full-stack test procedure and considerations for deploying beyond a trusted
machine.

## 1. Verified environment

The recorded verification runs used Windows 11 / PowerShell 5.1 with:

| Tool | Version observed |
| --- | --- |
| Python (backend venv + simulator) | 3.14.6 |
| Node.js / npm | 26.14.0 / 11.21.3 |
| Docker Engine / Docker Compose | 29.10.1 / v5.8.1 |
| PostgreSQL image | `postgres:17-alpine` (container `smartwaste-postgres`) |
| Mosquitto image | `eclipse-mosquitto:2` (container `smartwaste-mosquitto`) |
| Backend Python pins | FastAPI 0.168.2, Uvicorn 0.58.0, SQLAlchemy 2.0.43, Alembic 1.20.1, pydantic-settings 2.16.4, paho-mqtt 2.2.0, pg8000 1.31.8, pandas 3.1.2, numpy 2.5.5 |
| Frontend pins | React 19.3.1, Vite 8.4.4, TypeScript ~5.9.3, React Router 7.18.8, Recharts 3.11.3, Leaflet 1.9.4, react-leaflet 5.0.0 |

### Dependency notes (important on Python 3.14)

- `SQLAlchemy==2.0.43` is pinned deliberately. SQLAlchemy 2.1.x failed to import
  its C extension on Python 3.14 in this environment; avoid casual upgrades.
- `pg8000==1.31.8` is a pure-Python PostgreSQL driver chosen because
  `psycopg` wheels were not usable here. `DATABASE_URL` accepts
  `postgresql://`, `postgresql+pg8000://` (recommended) or
  `postgresql+psycopg://` (requires installing psycopg yourself).

## 2. Ports and configuration

`.env.example` documents defaults; the real `.env` lives at the repository root
and is gitignored (`.env.*` is ignored except `.env.example`). Never commit it
or paste secrets into tickets/logs.

| Service | Default | This workspace's `.env` | Notes |
| --- | --- | --- | --- |
| Backend API | `8000` | `8010` | Port 8000 was already occupied on the host (Docker Desktop commonly uses it). |
| Vite dev server | `5173` | `5180` | Port 5173 was occupied. |
| Vite preview | `4173` | `4173` | Fixed in `frontend/vite.config.ts`. |
| PostgreSQL | `5432` | `5432` | Bound to `127.0.0.1` by compose. |
| Mosquitto MQTT | `1883` | `1883` | Bound to `127.0.0.1` by compose. |

If you change the backend port, keep these three in sync:

```dotenv
API_BASE_URL=http://localhost:8010
VITE_API_PROXY_TARGET=http://127.0.0.1:8010
VITE_DEV_PORT=5180
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173,http://localhost:5174,http://127.0.0.1:5174,http://localhost:5180,http://127.0.0.1:5180
```

Configuration is read by `backend/app/config.py` (root `.env`, with real
environment variables taking precedence). Frontend env vars must start with
`VITE_` to reach browser code; the simulator reads `API_BASE_URL`,
`MQTT_BROKER_HOST` and `MQTT_PORT` from the same root `.env`.

Full variable list with defaults: [`README.md`](../../README.md#4-run-the-simulator-and-seed-history),
[`backend/README.md`](../../backend/README.md#environment),
[`frontend/README.md`](../../frontend/README.md#environment-variables-root-env).

## 3. Local runbook

All commands are PowerShell from the repository root unless noted.

### 3.1 One-time setup

```powershell
# 1. Configuration
Copy-Item .env.example .env
notepad .env          # set strong POSTGRES_PASSWORD everywhere; pick ports; never commit

# 2. Infrastructure (PostgreSQL + Mosquitto in Docker, loopback-only)
docker compose up -d
docker compose ps     # wait for both services to report healthy

# 3. Backend virtual environment + schema
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m alembic current     # -> 0001_initial_schema (head)
cd ..

# 4. Frontend dependencies
cd frontend
npm install
cd ..
```

### 3.2 Start the services (separate terminals)

```powershell
# Terminal A — backend (use the port from .env)
cd backend
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010

# Terminal B — dashboard
cd frontend
npm run dev        # http://127.0.0.1:5180

# Terminal C — simulated telemetry (registers BIN001-BIN005 and streams 60 s)
backend\.venv\Scripts\python.exe simulator\bin_simulator.py normal_operation

# Optional — seed 72 h of analytics history through MQTT
backend\.venv\Scripts\python.exe simulator\generate_history.py --hours 72
```

Verify:

```powershell
Invoke-RestMethod http://127.0.0.1:8010/api/health | ConvertTo-Json -Depth 4
# expect status = "ok", database.connected = true, mqtt.connected = true
```

Swagger UI is at `http://127.0.0.1:8010/docs`.

### 3.2.1 Accounts, roles and JWT configuration

- Set `JWT_SECRET` in `.env` (long random value) before starting the backend;
  without it an ephemeral per-process secret is used and sessions end on
  restart.
- The **first account** registered at `/register` (or `POST /api/auth/register`)
  becomes `ADMIN`; later accounts start as `VIEWER`. An administrator assigns
  roles with `PATCH /api/auth/users/{id}` (role or active status; the last active
  administrator and self-changes are protected).
- Every route except `/api/health`, registration, login, refresh and logout
  requires `Authorization: Bearer <access token>` from
  `POST /api/auth/login` (15 min default). Refresh tokens rotate on
  `/api/auth/refresh`; logout revokes the family.
- The simulator/history generator need an ADMIN access token in
  `SMARTWASTE_API_TOKEN` to register bins.

### 3.3 Reset demo data

The database is disposable in development. With the backend stopped:

```powershell
docker exec smartwaste-postgres psql -U smartwaste -d smartwaste -c "TRUNCATE alerts, collection_records, bin_readings, bins RESTART IDENTITY CASCADE;"
```

Restart the backend afterwards so in-memory median-filter windows and health
metrics are also cleared. Production-style rebuild from scratch (destructive to
all volumes):

```powershell
docker compose down -v
docker compose up -d
cd backend; .\.venv\Scripts\python.exe -m alembic upgrade head
```

### 3.4 Stop everything

`Ctrl+C` in the backend/frontend terminals, then `docker compose stop` (keeps
data volumes) or `docker compose down` (keeps named volumes).

## 4. Migrations

Alembic runs against `DATABASE_URL` from `backend/`:

| Command | Purpose |
| --- | --- |
| `alembic upgrade head` | Apply schema (`0001_initial_schema`). |
| `alembic current` | Show applied revision. |
| `alembic downgrade base` | Drop all four tables (reversible migration). |
| `alembic check` | Verify ORM metadata matches migrations. |

The schema is a single initial revision; future schema changes should add new
revisions rather than editing `0001_initial_schema.py` once deployed.

## 5. Tests and verification

Recorded results are in [`docs/testing/test_results.md`](../testing/test_results.md).
Commands (from repository root unless noted):

```powershell
# Backend — 351 tests (uses TEST_DATABASE_URL; database must end in _test)
cd backend
.\.venv\Scripts\python.exe -m pytest tests -o addopts="" -q -p no:cacheprovider -p no:warnings
cd ..

# Simulator — 63 tests
backend\.venv\Scripts\python.exe -m pytest tests\simulator -q -p no:cacheprovider

# Frontend — 82 tests + production build
cd frontend
npm test
npm run build
cd ..

# Live full-stack system tests — 8 tests
# Requires: backend running on API_BASE_URL -> 127.0.0.1:8010 (or your port),
# PostgreSQL and Mosquitto running. The suite talks to 127.0.0.1:8010 directly.
backend\.venv\Scripts\python.exe -m pytest tests\system -o addopts="" -q -p no:cacheprovider

# Browser E2E (Playwright + Edge) - starts its own isolated stack on 8012/5181
# with the disposable smartwaste_e2e database; see docs/testing/e2e_testing.md.
cd frontend
npm run test:e2e
```

Notes:

- Backend tests create/reset the database named in `TEST_DATABASE_URL` (name
  must end in `_test`), run migrations, and include live MQTT tests against
  `localhost:1883`.
- The system tests register extra bins (`SYS…`) in the **development**
  database and add readings; they take ~45 s and rely on the offline monitor's
  30 s timeout. Reset the database afterwards as in Section 3.3 if you want a
  pristine demo.
- The system tests assume fixed settings: 30 s offline timeout, 5 s offline
  check interval, 300 s clock skew, 25 pp collection drop. Change those env
  values and the live timing tests will need adjusting.

## 6. Operational tasks

### Health and logs

- `GET /api/health` reports database connectivity, MQTT connection state,
  ingestion counters (`mqtt.metrics`) and offline-monitor activity
  (`offline_monitor`). HTTP `503` means the database is down; `status:
  "degraded"` means MQTT is enabled but not connected.
- Backend logs are JSON lines on stdout (uvicorn output). Useful events:
  `telemetry_accepted`, `telemetry_sensor_error`, `telemetry_historical_stored`,
  `telemetry_duplicate`, `telemetry_rejected_*`, `telemetry_unknown_bin`,
  `device_alert_*`, `bins_marked_offline`, `mqtt_connected`, `mqtt_disconnected`.
- `docker logs smartwaste-mosquitto --tail 50` shows client connects and
  disconnects.

### Backup and restore

```powershell
# Backup (custom format)
docker exec smartwaste-postgres pg_dump -U smartwaste -d smartwaste -Fc -f /tmp/smartwaste.dump
docker cp smartwaste-postgres:/tmp/smartwaste.dump .\smartwaste.dump

# Restore into an empty database
docker cp .\smartwaste.dump smartwaste-postgres:/tmp/smartwaste.dump
docker exec smartwaste-postgres pg_restore -U smartwaste -d smartwaste --clean --if-exists /tmp/smartwaste.dump
```

Volumes `smartwaste_pgdata` and `smartwaste_mosquitto_data` hold persistent
state (Mosquitto persistence is enabled in its config).

### Broker restart / outage

The backend's paho-mqtt client reconnects automatically; the simulator's
publisher reconnects on real connection loss or its planned
`mqtt_disconnection` scenario. Messages published while disconnected are lost
(at-most-once for the device link); after reconnection telemetry resumes and
duplicate protection is provided by `message_key` for redeliveries. If a bin
stays silent longer than `BIN_OFFLINE_AFTER_SECONDS` it is marked `OFFLINE`
and raises an alert; the next valid reading resolves it.

## 7. Production considerations (not implemented/tested)

The repository is a local-demonstration-grade system. Before exposing it
beyond a trusted network:

1. **Authentication/authorisation:** the API and dashboard have no login, roles
   or rate limiting. Put an authenticating reverse proxy or API gateway in
   front of both, or add auth to the backend; restrict CORS to the real origin.
2. **TLS everywhere:** terminate HTTPS at a reverse proxy for the dashboard/API
   and enable TLS on Mosquitto (port 8883) for device traffic.
3. **Broker security:** disable `allow_anonymous`, use `password_file` and ACLs
   per client, and expose the broker only to the device network (see
   `infrastructure/mosquitto/README.md`). Docker compose binds MQTT and
   Postgres to `127.0.0.1` only — keep that for local use.
4. **Secrets:** use a secret manager or host-injected environment variables;
   keep `.env` and `firmware/esp32/include/config.h` out of version control.
5. **Process topology:** the median filter and ingestion metrics are
   process-local, so run **one** uvicorn worker per backend instance. Multiple
   API replicas would each need MQTT ingestion or a shared filter/queue.
6. **Database:** use a dedicated non-superuser role, least privilege, managed
   backups, monitoring and connection limits; run `alembic upgrade head` as a
   deploy step.
7. **Frontend delivery:** `npm run build` emits static assets in
   `frontend/dist/`. Serve them with a static server/reverse proxy that routes
   `/api` to the backend (the Vite `preview` server is only for local smoke
   tests). Pages use client-side routing, so configure a fallback to
   `index.html`.
8. **Observability:** ship JSON logs, alert on `/api/health` status != ok,
   offline bins, MQTT disconnect/reconnect loops and database pool exhaustion.
9. **Physical nodes:** complete the bench checklist in
   `docs/hardware/hardware_guide.md`; the firmware has not been built or
   validated on hardware.
10. **Reverse-proxy example (not tested):**

    ```nginx
    server {
        listen 443 ssl;
        server_name waste.example.org;
        # ssl_certificate ...;
        root /srv/smartwaste/dist;
        location /api/ { proxy_pass http://127.0.0.1:8010; }
        location / { try_files $uri /index.html; }
    }
    ```

## 8. Troubleshooting

| Symptom | Check |
| --- | --- |
| `docker compose up` complains missing variables | `.env` not created or `POSTGRES_*` unset. |
| Port 5432/1883 already bound | Another Postgres/Mosquitto is running; stop it or change `POSTGRES_PORT`/`MQTT_PORT` (update `DATABASE_URL`/`MQTT_PORT` accordingly). |
| Backend start fails binding port | Use a free port (e.g. `--port 8010`) and update `API_BASE_URL` / `VITE_API_PROXY_TARGET`. |
| `/api/health` shows `mqtt.connected: false` | Mosquitto not running (`docker compose ps`), wrong `MQTT_BROKER_HOST`/`MQTT_PORT`, or credentials mismatch. |
| `/api/health` shows `database.connected: false` | Postgres down or `DATABASE_URL` wrong; check `docker logs smartwaste-postgres`. |
| Simulator: `cannot reach backend API` | Backend not running or `--api-url` / `API_BASE_URL` wrong. |
| Simulator: `409` on registration | Bin already exists — the simulator tolerates this and continues with the stored bin; reset the DB for clean runs. |
| Simulator: `could not connect to MQTT broker` | Broker unreachable on `--broker-host`/`--broker-port` (127.0.0.1:1883 by default). |
| Analytics charts empty | No readings in the selected window; run `generate_history.py` or a scenario first and choose a period matching the data. |
| All bins offline after stopping simulator | Expected after ~30 s; restart telemetry or reset the DB. |
| Frontend can't load API / CORS error | Dev server not proxying (`VITE_API_PROXY_TARGET`) or calling the backend directly from another origin (add origin to `CORS_ORIGINS`). |
