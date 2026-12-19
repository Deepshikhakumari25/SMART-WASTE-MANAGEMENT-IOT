# Smart Waste Management & Bin Level Detection System

An end-to-end IoT platform for monitoring public smart bins: ultrasonic level
sensing on an ESP32 node, MQTT telemetry through Mosquitto, a FastAPI +
PostgreSQL backend with alerting, analytics and collection planning, and a
React operations dashboard with a Leaflet smart-city map.

**Data flow:** `HC-SR04 → ESP32 → Wi-Fi/MQTT (Mosquitto) → FastAPI → PostgreSQL → React dashboard`

The system runs fully in **simulation mode** (a software simulator publishes
the same MQTT payloads a physical node emits) and includes reference ESP32
firmware for physical deployment. Simulated bins are clearly labelled in the UI.

> **Honest status:** the simulation → MQTT → backend → database → HTTP API →
> dashboard path, authentication/RBAC, collection planning, migrations and the
> backend/simulator/frontend/browser test suites are implemented and verified.
> The ESP32 firmware is a statically reviewed reference implementation that was
> **not** compiled, flashed or validated on hardware (no toolchain or
> ESP32/HC-SR04 was available). Details:
> [`reports/final_implementation_report.md`](reports/final_implementation_report.md).

## Problem statement

Municipal waste collection is usually reactive: bins overflow because nobody
knows they are full until a complaint arrives, while trucks still drive fixed
routes to half-empty bins. Sensor data alone is not enough either - operators
need trustworthy fill levels, alerts, history and a way to turn them into
collection plans.

## Solution

This project closes that loop:

1. An ultrasonic sensor measures the distance from the bin lid to the waste
   surface and a node publishes telemetry over MQTT.
2. The backend validates and de-duplicates every message, filters sensor
   noise, derives fill percentage and status, stores history and raises or
   resolves alerts.
3. Analytics estimate fill trends and time-to-full, and collection planning
   builds prioritised, optimised routes for vehicles and crews.
4. A React dashboard shows live state, alerts, history, the map and planning
   tools, with role-based access.

## Features

- **Telemetry ingestion** with strict validation, deduplication, clock-skew
  rejection, rolling-median filtering and offline detection.
- **Four-level status classification:** `NORMAL` 0–<50 %, `MONITOR` 50–<80 %,
  `ALMOST_FULL` 80–<90 %, `CRITICAL` 90–100 %, plus `OFFLINE`.
- **Alert automation:** threshold, sensor-error and offline alerts with
  acknowledge, automatic resolution and device-alert reconciliation.
- **Analytics:** overview KPIs, daily fill trends, waste-generation estimate,
  bin comparison and statistical time-to-full predictions (robust linear
  regression - explicitly not machine learning).
- **Collection planning:** vehicles, crews, weekly schedules, priority-scored
  routes, nearest-neighbour + 2-opt ordering, Haversine or optional OSRM
  distances, stop collection tracking and history.
- **Bin lifecycle management:** metadata updates, activation/deactivation and
  a safe deletion policy that preserves history.
- **Authentication and RBAC:** scrypt password hashes, JWT access tokens,
  rotating refresh tokens, ADMIN/OPERATOR/VIEWER roles enforced server-side.
- **Dashboard:** Overview, All Bins, Bin Detail, Live Monitoring, Alerts,
  Collection Planning, Analytics, Smart City Map and Settings pages.
- **Simulation:** five bins (`BIN001`–`BIN005`), six scenarios and a 72-hour
  history generator.

## Architecture

![Architecture diagram](images/diagrams/architecture.svg)

See [`docs/architecture/architecture.md`](docs/architecture/architecture.md) for
components, data flow, the ingestion pipeline, alert state machine, offline
detection, collection detection, planning and analytics methodology.

### Components

| Layer | Technology | Location |
| --- | --- | --- |
| Sensor node (physical) | ESP32 + HC-SR04, PlatformIO/Arduino C++ | `firmware/esp32/` |
| Sensor node (simulation) | Python 3.14 scenario simulator + history generator | `simulator/` |
| Message broker | Eclipse Mosquitto 2 (Docker) | `infrastructure/mosquitto/` |
| Database | PostgreSQL 17 (Docker), SQLAlchemy 2 + Alembic, pg8000 driver | `backend/alembic/`, `backend/app/models/` |
| Backend / API | FastAPI, paho-mqtt, pandas/numpy | `backend/app/` |
| Dashboard | React 19, TypeScript, Vite 8, React Router 7, Recharts, Leaflet/OSM | `frontend/` |
| Tests | pytest (backend, simulator, system, MQTT security), Vitest + Testing Library, Playwright + Edge | `backend/tests/`, `tests/`, `frontend/src/test/`, `frontend/e2e/` |

### Simulation levels

| Level | What it is | Where |
| --- | --- | --- |
| A. Python software simulation | Five bins, six scenarios and a 72-hour history generator publishing the device wire format. Fully tested here. | `simulator/` |
| B. Wokwi virtual hardware | ESP32 DevKit + HC-SR04 circuit with real firmware logic (median filter, fill formula, MQTT) on Wokwi's virtual Wi-Fi. Compiled and run in the online simulator on 2026-12-19. | `firmware/wokwi/` |
| C. Physical ESP32 hardware | The same firmware on a real board and sensor. | `firmware/esp32/` |

Levels A and B are exercised in this repository (B in the Wokwi online
simulator); level C has **not** been validated on hardware. Wokwi does not prove
sensor accuracy, power behaviour or enclosure survival. See
[`firmware/wokwi/README.md`](firmware/wokwi/README.md) for the circuit, GPIO
mapping, launch instructions and MQTT options.

## MQTT data flow

```
ESP32 / simulator ──► smartwaste/bin/{bin_id}/data  ──┐
                  ──► smartwaste/bin/{bin_id}/alert ──┤ Mosquitto (1883)
                                                       ▼
                        FastAPI subscriber (paho) ──► ingestion pipeline ──► PostgreSQL
```

- **Telemetry topic** `smartwaste/bin/{bin_id}/data`: JSON with `bin_id`,
  `distance_cm`, optional `fill_percentage`/`status`, `sensor_status`,
  `timestamp`, optional `temperature`, `humidity`, `message_id`.
- **Device alert topic** `smartwaste/bin/{bin_id}/alert`: advisory only. The
  backend reconciles it with server-owned state and always ignores device
  `OFFLINE` alerts.
- The backend subscribes to `smartwaste/bin/+/data` and
  `smartwaste/bin/+/alert`.
- The local broker is anonymous and loopback-bound for development. An
  authenticated profile with topic ACLs is provided
  (`infrastructure/mosquitto/mosquitto.secure.conf` + `acl` +
  `setup_auth.ps1`); TLS is not configured.

## Database architecture

PostgreSQL, managed by Alembic (`backend/alembic/versions/`, current head
`0003_authentication_and_users`):

| Table | Purpose | Key relationships |
| --- | --- | --- |
| `bins` | Bin registry and latest known state (fill, status, sensor, lifecycle) | Parent of readings, alerts, collections, route stops |
| `bin_readings` | Accepted telemetry (valid measurements and sensor-error events) | `bin_id → bins.bin_id` (CASCADE), unique `message_key` |
| `alerts` | Alert lifecycle (active when `resolved_at` is null) | `bin_id → bins` (CASCADE), partial unique index on active `(bin_id, alert_type)` |
| `collection_records` | Manual and telemetry-detected collections | `bin_id → bins` (CASCADE) |
| `users` | Accounts with scrypt hashes and roles | Parent of refresh tokens |
| `refresh_tokens` | Hashed rotating refresh tokens grouped by family | `user_id → users` (CASCADE) |
| `vehicles`, `crews` | Collection fleet resources | Referenced by schedules/routes |
| `collection_schedules` | Recurring weekly planning templates | Optional vehicle/crew references |
| `collection_routes` | Planned runs with status, distance method and totals | Vehicle/crew/schedule references |
| `route_stops` | Ordered bins with priority snapshot and collection state | `route_id → collection_routes` (CASCADE), `bin_id → bins` (RESTRICT) |

Constraints, indexes and check constraints are defined in the models and
mirrored by the migrations (`alembic check` reports no drift).

## Dashboard pages

| Route | Page |
| --- | --- |
| `/` | Overview - KPI cards, status mix, attention list, alerts, predictions |
| `/bins` | All Bins - search, status/source filters, inactive filter, registration, detail links |
| `/bins/:binId` | Bin Detail - state, readings, alerts, collection history, prediction, edit/lifecycle |
| `/live` | Live Monitoring - auto-refreshing telemetry feed and per-bin tiles |
| `/alerts` | Alerts - active/resolved/all, acknowledge, pagination |
| `/planning` | Collection Planning - Routes, Schedules and Fleet tabs |
| `/analytics` | Analytics - fill trends, waste generation, comparison, predictions |
| `/map` | Smart City Map - Leaflet/OSM markers, route overlay (`?route=<id>`) |
| `/settings` | Settings - refresh interval, runtime configuration and health |
| `/login`, `/register` | Authentication - all other routes are protected |

All pages have loading, empty and error states; polling pauses in hidden tabs.
Simulated data is labelled, and controls are shown according to role while the
backend enforces the same permissions.

## Screenshots

| Dashboard | Smart city map |
| --- | --- |
| ![Dashboard](docs/screenshots/phase-4/03-dashboard.png) | ![Map](docs/screenshots/phase-4/07-map.png) |

| Collection planning | Bin detail |
| --- | --- |
| ![Collection planning](docs/screenshots/phase-4/08-collection-planning.png) | ![Bin detail](docs/screenshots/phase-4/05-bin-detail.png) |

All 12 captures (login, registration, dashboard, bins, bin detail, alerts, map,
planning, route detail, schedules, fleet, mobile dashboard) are in
[`docs/screenshots/phase-4/`](docs/screenshots/phase-4/).

## Wokwi Simulation Gallery

Virtual-hardware runs in the Wokwi online simulator (ESP32 DevKit C V4 +
HC-SR04). This is **not** physical hardware validation.

| Wokwi simulation (circuit + serial) | Dashboard with the Wokwi-generated reading |
| --- | --- |
| ![Wokwi simulation](docs/screenshots/wokwi/wokwi-simulation.png) | ![Dashboard](docs/screenshots/wokwi/wokwi-dashboard.png) |

| Configured distance | Published fill | Band |
| --- | --- | --- |
| 35 cm | 11.72 % | NORMAL |
| 18 cm | 54.68 % | MONITOR |
| 7 cm | 82.33 % | ALMOST_FULL |
| 3 cm | 92.68 % | CRITICAL |
| 50 cm | error event | OUT_OF_RANGE |
| 600 cm | error event | NO_ECHO |

The full chain was verified once with a Wokwi-generated reading:
Wokwi → public MQTT broker → hardened bridge → local Mosquitto → isolated
backend → PostgreSQL → React dashboard.

## Technology stack

- **Backend:** Python 3.14, FastAPI 0.168, SQLAlchemy 2.0.43, Alembic 1.20,
  pydantic-settings, paho-mqtt 2.2, pandas/numpy, pg8000 (pure-Python driver).
- **Frontend:** React 19.3, TypeScript 5.9, Vite 8.4, React Router 7.18,
  Recharts 3.11, Leaflet 1.9 + react-leaflet 5, lucide-react.
- **Data & messaging:** PostgreSQL 17 (Docker), Eclipse Mosquitto 2 (Docker).
- **Testing:** pytest 9.2, httpx, Vitest 5.1 + Testing Library + jsdom,
  Playwright 1.66 (Microsoft Edge).
- **Tooling:** Docker Compose, PowerShell scripts, PlatformIO reference firmware.

## API endpoints

Base path `/api` (interactive docs at `/docs`). All routes except
`/api/health`, registration, login, refresh and logout require a bearer token;
mutations require OPERATOR or ADMIN as appropriate.

| Method & path | Purpose |
| --- | --- |
| `GET /health` | Service, database, MQTT and offline-monitor health (public) |
| `GET /config` | Runtime thresholds and dashboard configuration |
| `GET /bins` · `POST /bins` | List/filter/search bins · register (ADMIN) |
| `GET /bins/{bin_id}` · `PATCH` · `DELETE` | Detail · update metadata/lifecycle · safe delete policy |
| `GET/POST /bins/{bin_id}/collections` | Collection history · record a manual collection |
| `GET /readings` | Paginated reading history with filters |
| `GET /alerts` · `POST /alerts/{id}/acknowledge` | Alert list · acknowledge |
| `GET /analytics/overview` · `/fill-trends` · `/predictions` | KPI, trends and time-to-full estimates |
| `POST /auth/register` · `/login` · `/refresh` · `/logout` | Accounts and token lifecycle |
| `GET /auth/me` · `GET/PATCH /auth/users` | Profile · user administration (ADMIN) |
| `GET/POST/PATCH /vehicles`, `/crews` | Fleet management (writes ADMIN) |
| `GET/POST/PATCH /collection-schedules` | Weekly schedules (writes ADMIN) |
| `POST /collection-schedules/{id}/routes` | Materialise a schedule into a route (ADMIN) |
| `GET/POST /collection-routes`, `GET/PATCH /collection-routes/{id}` | Route planning and status (writes OPERATOR+) |
| `POST /collection-routes/{id}/stops/{stop_id}/collect` · `/skip` | Stop workflow (OPERATOR+) |

Full request/response schemas:
[`docs/api/api_reference.md`](docs/api/api_reference.md).

## Repository layout

```
backend/                 FastAPI app, SQLAlchemy models, Alembic migrations, pytest suite
frontend/                React + Vite + TypeScript dashboard, Vitest tests, Playwright E2E
simulator/               MQTT scenario simulator, scenarios/, history generator, README
firmware/esp32/          ESP32/HC-SR04 PlatformIO firmware (unverified on hardware)
firmware/wokwi/          Wokwi ESP32 + HC-SR04 virtual hardware project (diagram, sketch)
infrastructure/          Mosquitto configs, ACL, auth setup script
tests/simulator/         Simulator unit/integration tests
tests/system/            Live full-stack end-to-end pytest suite
data/                    sample_historical_readings.csv (simulated sample data)
docs/                    architecture, API, hardware, deployment, testing, screenshots, social media
images/diagrams/         Hand-authored architecture diagram (SVG)
reports/                 Final implementation report
docker-compose.yml       PostgreSQL + Mosquitto services
.env.example             Configuration template (real .env is gitignored)
```

## Installation

Prerequisites: Docker Desktop, Python 3.14 (or compatible 3.12+), Node.js 20+
(developed with Node 26 / npm 11). Commands are run from the repository root
in Windows PowerShell.

### 1. Configure environment

```powershell
Copy-Item .env.example .env
# Edit .env: set a strong POSTGRES_PASSWORD (same value in DATABASE_URL and
# TEST_DATABASE_URL) and a long random JWT_SECRET. Never commit .env.
```

Port note: `.env.example` documents backend port `8000` and frontend `5173`.
When those are taken, use another pair (for example `8011`/`5180`) and keep
`API_BASE_URL`, `VITE_API_PROXY_TARGET`, `VITE_DEV_PORT` and `CORS_ORIGINS`
consistent.

### 2. Start PostgreSQL and Mosquitto

```powershell
docker compose up -d
docker compose ps
```

PostgreSQL is published on `127.0.0.1:5432` and Mosquitto on `127.0.0.1:1883`.

### 3. Backend

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

`GET http://127.0.0.1:8011/api/health` should report `status: "ok"`. Register
the first account at `/register` (it becomes ADMIN) or via
`POST /api/auth/register`.

> Dependencies are pinned. `SQLAlchemy==2.0.43` and pure-Python
> `pg8000==1.31.8` are used because newer SQLAlchemy 2.1 builds and native
> psycopg wheels failed on Python 3.14 in this environment.

### 4. Simulator

```powershell
# Register BIN001-BIN005 and stream 60 s of simulated telemetry
backend\.venv\Scripts\python.exe simulator\bin_simulator.py normal_operation

# Generate and publish 72 h of simulated history
backend\.venv\Scripts\python.exe simulator\generate_history.py --hours 72
```

Registration needs an ADMIN access token in `SMARTWASTE_API_TOKEN` (or use
`--skip-registration` when the bins exist). Other scenarios:
`critical_bin`, `collection_and_reset`, `mqtt_disconnection`, `offline_sensor`,
`rapid_filling` (`--list` shows them). See [`simulator/README.md`](simulator/README.md).

### 5. Dashboard

```powershell
cd frontend
npm install
npm run dev
```

Open `http://127.0.0.1:5180` (or the port in `.env`). The Vite server proxies
`/api` to `VITE_API_PROXY_TARGET`. Production bundle: `npm run build` then
`npm run preview`.

## Testing

Recorded results are in [`docs/testing/test_results.md`](docs/testing/test_results.md).

```powershell
# Backend: 530 tests (unit, API, integration, live MQTT, MQTT security)
cd backend
.\.venv\Scripts\python.exe -m pytest tests -o addopts="" -q -p no:cacheprovider -p no:warnings

# Simulator: 104 tests (from repo root)
backend\.venv\Scripts\python.exe -m pytest tests\simulator -q -p no:cacheprovider

# Frontend: 102 tests + production build
cd frontend
npm test
npm run build

# Live system tests (authenticated backend on API_BASE_URL): 8 tests
backend\.venv\Scripts\python.exe -m pytest tests\system -o addopts="" -q -p no:cacheprovider

# Browser E2E (Playwright + Microsoft Edge): 35 tests on an isolated stack
npm run test:e2e
```

Latest recorded results: backend **530 passed**, simulator **104 passed**,
frontend **102 passed**, browser E2E **35 passed**, live system **8 passed**
(frontend typecheck and production build successful). The Playwright suite uses
its own disposable `smartwaste_e2e` database and ports 8012/5181; see
[`docs/testing/e2e_testing.md`](docs/testing/e2e_testing.md).

## Security notes

- Authentication: scrypt password hashes, short-lived HS256 JWT access tokens,
  rotating/revocable refresh tokens and server-enforced ADMIN/OPERATOR/VIEWER
  roles. The first account becomes ADMIN; later accounts start as VIEWER. Set
  `JWT_SECRET` in `.env` for sessions that survive restarts.
- No credentials are stored in source code. `.env` is gitignored; only
  `.env.example` with placeholders is tracked. `firmware/esp32/include/config.h`
  and `infrastructure/mosquitto/passwd` are gitignored.
- The default Mosquitto profile is the anonymous local-development broker
  (loopback only). An authenticated+ACL profile is included; TLS is not
  configured, so MQTT is only suitable for a trusted local network until TLS is
  enabled.
- CORS uses explicit configured origins (no wildcard); auth endpoints are rate
  limited in-process.
- Do not expose the API or broker beyond a trusted machine: there is no TLS
  termination, external identity provider or audit trail yet.

## Known limitations

- Physical sensor accuracy, ESP32 compilation/flashing and on-device
  Wi-Fi/NTP/MQTT behaviour have **not** been validated (no hardware/toolchain).
  See [`docs/testing/sensor_validation.md`](docs/testing/sensor_validation.md).
- Live updates use HTTP polling, not WebSockets/SSE.
- Single-node backend and database; access tokens stay valid until expiry
  after logout (refresh tokens are revoked); auth rate limiting is per-process;
  no TLS in the shipped MQTT profiles.
- Route distances are straight-line Haversine estimates unless OSRM is
  configured; the optimiser is a heuristic, not a capacity/time-window VRP.
- All demonstration bins are simulated (`is_simulated: true`).

## Future scope

- Bench-validate and harden the ESP32 firmware (TLS, OTA updates, local
  buffering, deep sleep).
- Enable MQTT TLS and per-device certificates; add an audit trail and MFA.
- Road-network routing with real traffic and multi-vehicle VRP constraints.
- WebSocket/SSE live updates and horizontal backend scaling with a shared
  filter/cache store.
- Notification channels (email/SMS), data retention policies and municipal
  integrations.

## Documentation

- [Architecture](docs/architecture/architecture.md) · [diagram SVG](images/diagrams/architecture.svg)
- [API reference](docs/api/api_reference.md) - live OpenAPI at `/docs` and `/openapi.json`
- [Hardware guide](docs/hardware/hardware_guide.md) - sensor, wiring, firmware, calibration
- [Deployment guide](docs/deployment/deployment_guide.md) - local, Docker, production notes, backup
- [Test plan](docs/testing/test_plan.md) · [Test results](docs/testing/test_results.md) · [E2E testing](docs/testing/e2e_testing.md) · [Sensor validation](docs/testing/sensor_validation.md) · [Integration report](docs/testing/integration_report.md)
- [Phase 4 screenshots](docs/screenshots/phase-4/)
- [Simulator README](simulator/README.md) · [Mosquitto README](infrastructure/mosquitto/README.md) · [Firmware README](firmware/esp32/README.md)
- [Backend README](backend/README.md) · [Frontend README](frontend/README.md)
- [Final implementation report](reports/final_implementation_report.md)
- Finalization: [audit](docs/finalization/final-audit.md) · [test report](docs/finalization/final-test-report.md) · [completion report](docs/finalization/FINAL_COMPLETION_REPORT.md)

## License

MIT - see [`LICENSE`](LICENSE).
