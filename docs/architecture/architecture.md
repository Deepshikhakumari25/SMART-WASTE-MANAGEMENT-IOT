# Architecture — Smart Waste Management & Bin Level Detection System

## 1. Purpose and scope

The system detects how full public waste bins are and turns that into operational
awareness: live fill levels per bin, automatic alerts, collection detection,
historical trends and time-to-full estimates, shown on a web dashboard.

It has two interchangeable telemetry sources:

- **Simulation mode (verified):** `simulator/bin_simulator.py` publishes the same
  MQTT payloads over the same broker topics as a hardware node.
- **Hardware mode (reference firmware, not hardware-validated):**
  `firmware/esp32/` is PlatformIO/Arduino source for an ESP32 + HC-SR04 node.
  It was statically reviewed only — no compiler, board or sensor was available.

Both paths converge on the FastAPI backend, PostgreSQL database and React
dashboard, so everything downstream of MQTT is identical in either mode.

> **Data flow:** `HC-SR04 → ESP32 → Wi-Fi → MQTT (Mosquitto) → FastAPI → PostgreSQL → React dashboard`

## 2. Architecture diagram

![Architecture diagram](../../images/diagrams/architecture.svg)

The SVG source lives at [`images/diagrams/architecture.svg`](../../images/diagrams/architecture.svg).

## 3. Components

| Component | Responsibility | Technology | Location |
| --- | --- | --- | --- |
| Bin level node (physical) | Measure distance, convert to fill %, publish telemetry/alerts | ESP32, HC-SR04, C++ (PlatformIO/Arduino), PubSubClient, ArduinoJson | `firmware/esp32/` |
| Simulator + history generator | Replay scenarios / generate 72 h sawtooth history over MQTT | Python 3.14, paho-mqtt, backend schemas for validation | `simulator/` |
| MQTT broker | Message bus between publishers and backend | Eclipse Mosquitto 2 (Docker) | `infrastructure/mosquitto/` |
| Database | Durable bin state, readings, alerts, collections | PostgreSQL 17 (Docker), SQLAlchemy 2.0, Alembic, pg8000 | `backend/alembic/`, `backend/app/models/` |
| Backend API | Subscribe, validate, ingest, alert, analyse, serve REST | FastAPI 0.168, paho-mqtt 2.2, pandas 3.1, numpy 2.5 | `backend/app/` |
| Dashboard | Operations UI | React 19, TypeScript 5.9, Vite 8, React Router 7, Recharts 3, Leaflet 1.9 | `frontend/` |

### 3.1 Process and network topology (local development)

```
┌────────────────────────────── host machine ──────────────────────────────┐
│  simulator/*.py  ──MQTT 1883──►  smartwaste-mosquitto (Docker, 127.0.0.1) │
│         │ register (HTTP)                    │ MQTT 1883                  │
│         ▼                                    ▼                            │
│  FastAPI backend (uvicorn, 127.0.0.1:8010) ──► smartwaste-postgres        │
│         │ REST /api (HTTP polling, /api proxy)   (Docker, 127.0.0.1:5432) │
│         ▼                                                                  │
│  React dashboard (Vite dev 127.0.0.1:5180 or preview 127.0.0.1:4173)       │
└────────────────────────────────────────────────────────────────────────────┘
```

- The backend runs as a single uvicorn process. Its FastAPI lifespan starts two
  background workers: the MQTT subscriber thread (`app/mqtt/subscriber.py`,
  paho-mqtt network loop) and the asyncio offline monitor
  (`app/services/offline_monitor.py`, blocking DB work via `asyncio.to_thread`).
- Default documented ports are `8000` (API), `5173` (Vite dev) and `5432`/`1883`
  (Postgres/Mosquitto). This workspace's local `.env` uses `8010` and `5180`
  because the default ports were occupied on the host.
- Docker publishes Postgres and Mosquitto on `127.0.0.1` only. Mosquitto uses
  anonymous access for local development; see
  `infrastructure/mosquitto/README.md` before any non-local exposure.

## 4. Data contracts

### 4.1 MQTT topics

| Topic | Direction | Payload |
| --- | --- | --- |
| `smartwaste/bin/{bin_id}/data` | publisher → backend | `TelemetryPayload` (JSON) |
| `smartwaste/bin/{bin_id}/alert` | publisher → backend | `AlertPayload` (JSON), advisory |

The backend subscribes to `smartwaste/bin/+/data` and
`smartwaste/bin/+/alert` (`app/mqtt/topics.py` validates the pattern and parses
`{bin_id}`). `{bin_id}` must match the payload `bin_id` and the regex
`^[A-Za-z0-9][A-Za-z0-9_-]*$` (1–32 chars). Any other topic, QoS, or LWT is not
used.

### 4.2 Telemetry payload (`TelemetryPayload`, `extra="forbid"`)

```json
{
  "bin_id": "BIN001",
  "distance_cm": 18.62,
  "fill_percentage": 53.45,
  "status": "MONITOR",
  "sensor_status": "OK",
  "timestamp": "2026-12-18T11:13:30.675485+00:00",
  "temperature": 27.5,
  "humidity": 55.0,
  "message_id": "sim-abc-000123"
}
```

| Field | Rules |
| --- | --- |
| `bin_id` | required, pattern above. |
| `distance_cm` | `0..400` or `null`. Required when `sensor_status == "OK"`; must be `null` otherwise. |
| `fill_percentage` | `0..100` or `null`. Optional on OK (the server recomputes it); must be `null` otherwise. If supplied on OK it must agree with the server value within 1 pp. |
| `status` | `BinStatus` (`NORMAL`, `MONITOR`, `ALMOST_FULL`, `CRITICAL`, `OFFLINE`) or `null`. Optional on OK and must not be `OFFLINE`; if supplied it must equal the computed band. For non-OK it must be `null` or `OFFLINE`. |
| `sensor_status` | required `SensorStatus`: `OK`, `ERROR`, `NO_ECHO`, `OUT_OF_RANGE`, `TIMEOUT`, `NO_DATA`, `UNKNOWN`. |
| `timestamp` | required timezone-aware ISO-8601 datetime. |
| `temperature` / `humidity` | optional `-50..125` / `0..100`. |
| `message_id` | optional `^[A-Za-z0-9._:-]+$`, max 100 chars. |

The backend never trusts device-reported fill blindly: it recomputes fill and
band from `distance_cm` using the registered bin geometry (Section 6).

### 4.3 Alert payload (`AlertPayload`, `extra="forbid"`)

Fields: `bin_id`, `alert_type` (`MONITOR`, `ALMOST_FULL`, `CRITICAL`, `OFFLINE`,
`SENSOR_ERROR`), `fill_percentage` (required `0..100` for threshold types; must
be `null` for `OFFLINE`; optional/nullable otherwise), `message` (1–500 chars),
`sensor_status` (default `OK`; threshold types require `OK`), `timestamp`,
optional `message_id`. Device alerts are advisory — see Section 7.4.

## 5. Database design

Alembic revision `0001_initial_schema` (single head, reversible) creates four
tables with foreign keys, check constraints and indexes.

### 5.1 `bins`

- `bin_id` (PK/unique, 1–32 chars pattern), `location`, `latitude` (−90..90),
  `longitude` (−180..180), `installation_date`, `active_status`,
  `is_simulated` (default `true`).
- Geometry: `bin_depth_cm` (> 0, ≤ 400), `sensor_min_cm` (≥ 0),
  `sensor_max_cm` (nullable; effective default `min(400, bin_depth_cm + 5)`),
  with checks `sensor_min_cm < bin_depth_cm` and `sensor_max_cm > sensor_min_cm`.
- Current state (denormalised for fast reads): `current_fill_percentage`
  (nullable when unmeasured/offline), `current_status` (default `OFFLINE` until
  the first valid reading), `current_sensor_status` (default `NO_DATA`),
  `last_threshold_status`, `last_distance_cm`, `last_seen_at` (server clock),
  `last_reading_at` (payload clock), `created_at`/`updated_at`.
- Bins have no delete endpoint. `POST /api/bins` returns `409` for a duplicate
  `bin_id`; an optional `active_status=false` exists but no update route is
  exposed in this version.

### 5.2 `bin_readings`

- `id`, `bin_id` FK → `bins.bin_id` (`ON DELETE CASCADE`), `distance_cm`
  (filtered distance; nullable), `raw_distance_cm` (nullable), `fill_percentage`
  (nullable), `temperature`, `humidity`, `sensor_status`, `status` (nullable),
  `recorded_at` (payload timestamp), `received_at` (server clock), and
  `message_key` (unique) for deduplication.
- Indexes: `(bin_id, recorded_at DESC)`, `recorded_at`, `(bin_id, sensor_status)`.
- Error events (non-OK sensor status or out-of-range raw distance) are stored
  with null distance/fill, keeping `raw_distance_cm` and status
  (`OUT_OF_RANGE` when calculated from an out-of-range distance).
- Historical (late) messages are stored verbatim without modifying bin state or
  alerts.

### 5.3 `alerts`

- `id`, `bin_id` FK → `bins.bin_id`, `alert_type`, `fill_percentage` (nullable),
  `message`, `acknowledged` (default false), `acknowledged_at`, `resolved_at`,
  `created_at`.
- A partial unique index guarantees at most one **active** (`resolved_at IS
  NULL`) alert per `(bin_id, alert_type)`.
- Acknowledging sets `acknowledged=true`/`acknowledged_at` and is idempotent; it
  does not resolve the alert.

### 5.4 `collection_records`

- `id`, `bin_id` FK → `bins.bin_id`, `collected_at`,
  `fill_before_percentage`, `fill_after_percentage`, `collected_by`, `notes`,
  `source` (`manual` | `telemetry_detected`), `created_at`.

## 6. Telemetry ingestion pipeline

Entry point: `TelemetryIngestor.handle_message(topic, payload)` in
`backend/app/services/ingestion.py`, invoked from the paho-mqtt callback.
Outcomes are logged as structured JSON and counted in thread-safe metrics
exposed by `GET /api/health` (`mqtt.metrics`).

1. **Topic parse** — topic must match `smartwaste/bin/{bin_id}/{data|alert}`.
   Otherwise `invalid_topic`.
2. **Alert topic diverted** — `/alert` payloads are validated as `AlertPayload`
   and reconciled against server state (Section 7.4); `/data` continues.
3. **Strict validation** — JSON decode and Pydantic validation
   (`TelemetryPayload`). Invalid → `rejected_invalid`.
4. **Topic/payload identity** — parsed topic `bin_id` must equal payload
   `bin_id`; mismatch → `rejected_invalid`.
5. **Future clock guard** — `timestamp > now + MAX_CLOCK_SKEW_SECONDS`
   (default 300 s) → `rejected_future`.
6. **Bin lookup** — unknown bin → `unknown_bin`; inactive bin → not applied.
7. **Deduplication** — deterministic `message_key` = SHA-256 over either the
   `message_id` or (when absent) a canonical serialisation of the payload, scoped
   to the bin. A duplicate (already stored) is counted as `telemetry_duplicate`
   and not re-stored. The unique index on `message_key` also protects against a
   race.
8. **Server-side sensor calculation** — `calculate_fill_percentage` in
   `app/utils/sensor.py`:
   `fill = ((bin_depth_cm - distance_cm) / bin_depth_cm) * 100`, clamped
   `0..100`. Distance outside `[sensor_min_cm, sensor_max_cm]` raises
   `OutOfRangeError`; the message is stored as an error reading with null
   distance/fill and `sensor_status=OUT_OF_RANGE` (raw distance kept).
   Non-OK `sensor_status` payloads are stored as error events directly.
9. **Consistency checks** — a client-supplied `fill_percentage` or `status` that
   disagrees with the server-calculated fill (tolerance 1.0 pp) or band is
   rejected (`rejected_invalid`).
10. **Historical handling** — if `payload.timestamp` is older than the bin's
    `last_reading_at`, the reading is stored verbatim as historical
    (`"historical"` outcome); no median, collection, alert or bin-state changes.
    (The simulator's history generator publishes newest-first so each bin's
    newest point becomes its live state.)
11. **Rolling median filter** — a per-bin in-memory window of the last 5 valid
    distances (`SENSOR_MEDIAN_WINDOW`); the filtered distance is stored as
    `distance_cm` while `raw_distance_cm` keeps the original. Window state is
    process memory only (cleared on restart).
12. **Collection detection** — if the filtered fill dropped by at least
    `COLLECTION_DROP_THRESHOLD_PERCENTAGE` (default 25 pp) versus the previous
    stable state and lands at ≤ 20 %, the window resets and a
    `collection_records` row with `source="telemetry_detected"` is created.
13. **Alert automation** — `apply_valid_reading_alerts` (Section 7.1).
14. **Bin state update** — `current_fill_percentage`, `current_status`,
    `current_sensor_status=OK`, `last_distance_cm`, `last_seen_at=now`,
    `last_reading_at=payload.timestamp`.

Transient database/processing errors are counted as `processing_error` and do
not crash the subscriber thread.

## 7. Alert and connectivity state machines

All alert rules live in `backend/app/services/alerts.py`.

### 7.1 Valid reading

Bands (`app/utils/classification.py`):

| Status | Fill % |
| --- | --- |
| `NORMAL` | 0 – <50 |
| `MONITOR` | 50 – <80 |
| `ALMOST_FULL` | 80 – <90 |
| `CRITICAL` | 90 – 100 |
| `OFFLINE` | connectivity state only (no fill band) |

- Receiving any valid reading resolves active connectivity alerts (`OFFLINE`,
  `SENSOR_ERROR`).
- If the band changed from `last_threshold_status`: all active threshold alerts
  are resolved (acknowledged or not), and if the new band is `MONITOR`,
  `ALMOST_FULL` or `CRITICAL`, one alert of that type is created. `NORMAL`
  creates no threshold alert.
- If the band is unchanged and is a threshold band, exactly one active alert of
  that type is ensured (self-healing) without creating duplicates.
- `last_threshold_status` is updated to the new band.

### 7.2 Sensor error telemetry

- A non-OK reading (e.g. `NO_ECHO`, `TIMEOUT`, `ERROR`, `OUT_OF_RANGE`) keeps
  the bin's threshold alerts (a critical bin stays a collection risk), resolves
  any active `OFFLINE` alert, and ensures one active `SENSOR_ERROR` alert.
- The bin becomes `current_status=OFFLINE`, `current_sensor_status=<error>`;
  measured fill/distance are cleared to null and the median window is reset so a
  faulty echo cannot be mistaken for a full bin.
- Valid telemetry later resolves `SENSOR_ERROR` and restores `OK`.

### 7.3 Offline monitor

`OfflineMonitor` runs every `OFFLINE_CHECK_INTERVAL_SECONDS` (default 5 s).
Bins with `active_status=true`, a non-null `last_seen_at`, and `last_seen_at`
older than `BIN_OFFLINE_AFTER_SECONDS` (default 30 s) are transitioned with
`SELECT … FOR UPDATE SKIP LOCKED`:

- resolve active `SENSOR_ERROR`, ensure one active `OFFLINE` alert, set
  `current_status=OFFLINE`, `current_sensor_status=NO_DATA`;
- fill/distance values are preserved as the last known measurement, while
  threshold alerts stay active;
- audit fields (`last_run_at`, `last_marked_offline`) are exposed on
  `/api/health` (`offline_monitor`).

A newly registered bin that has never reported stays `OFFLINE` without an alert.

### 7.4 Device `/alert` reconciliation (advisory)

| Device alert | Server action |
| --- | --- |
| `OFFLINE` | Always ignored (`offline_detection_is_server_managed`). |
| `SENSOR_ERROR` | Stored only if the bin is currently `OFFLINE` with matching non-OK `current_sensor_status == payload.sensor_status`; deduplicated if already active. |
| Threshold (`MONITOR`/`ALMOST_FULL`/`CRITICAL`) | Stored only if `last_threshold_status`, `current_status`, and the alert type's band all match, `current_sensor_status=OK`, and payload `sensor_status=OK`; otherwise ignored (`state_mismatch`). |

Outcomes are counted as `device_alert_created`, `device_alert_deduplicated` or
`device_alert_ignored`.

### 7.5 Manual collection

`POST /api/bins/{bin_id}/collections` → `201`. Defaults: `collected_at=now`,
`fill_before_percentage` = current bin fill, `fill_after_percentage=0.0`.
`source="manual"`. Future `collected_at` (> now + skew allowance) → `422`.
Side effects: resolves **all** active alerts, sets
`last_threshold_status=NORMAL`. Measured `current_fill_percentage` and
`current_status` are intentionally **not** modified — only the next sensor
reading may change measured state. Acknowledging an alert
(`POST /api/alerts/{id}/acknowledge`) never resolves it.

## 8. Analytics

### 8.1 Overview (`GET /api/analytics/overview`)

Counts of total/active/simulated/hardware bins, bins per status (all five keys
present), average fill and highest-fill bin (OFFLINE bins excluded), total and
last-24 h readings, active and unacknowledged active alerts, collections in the
last 7 days, data mode and timestamp.

### 8.2 Fill trends (`GET /api/analytics/fill-trends?days=7&bin_id=`)

Computed in `app/analytics/trends.py` with pandas from valid readings in the
window (1–90 days):

- `daily_trends`: per day average/min/max fill and reading count.
- `bin_series`: per-bin daily average series (optional `bin_id` filter).
- `daily_waste_generation`: estimate in percentage points — the sum of positive
  increases between consecutive valid readings per day, so collection drops are
  not counted as waste.
- `bin_comparison`: per-bin average, latest, max fill, reading count and
  current status.

Days without readings are omitted. Unknown `bin_id` → `404`.

### 8.3 Predictions (`GET /api/analytics/predictions?window_hours=24&bin_id=`)

Computed in `app/analytics/predictions.py` — **robust linear regression, not
machine learning** (`method: "robust_linear_regression"`):

1. Valid fill readings in the window (1–168 h), sorted and de-duplicated.
2. Discard points before the most recent collection-style drop of ≥ 20 pp.
3. Require at least 3 readings and a span ≥ 15 minutes.
4. OLS linear fit of fill % against hours; for ≥ 5 readings a single
   residual-based MAD outlier-removal pass is applied (outliers are dropped
   only if at least `min_readings` remain).
5. Only a positive fill rate yields a forecast. `confidence` is `high` for
   ≥ 10 readings with R² ≥ 0.85, `medium` for ≥ 6 readings with R² ≥ 0.50,
   otherwise `low`.

| State | Meaning | `is_prediction` |
| --- | --- | --- |
| `PREDICTED` | Positive fill rate; remaining capacity and hours/time to full estimated. | `true` |
| `ALREADY_FULL` | Current fill is 100 %; remaining capacity 0 and full since `now` (`bin_is_full`). | `true` |
| `INSUFFICIENT_DATA` | Too few readings (`insufficient_historical_data`) or too short a span (`insufficient_time_span`). | `false` |
| `NOT_FILLING` | Slope is zero or negative (`zero_or_negative_fill_rate`). | `false` |
| `NO_DATA` | No valid fill reading in the window (`no_valid_fill_reading`). | `false` |

This is a statistical extrapolation on the current fill-up trend since the last
collection; accuracy is bounded by how long fill behaviour stays linear and the
`confidence` indicator reflects fit quality.

## 9. Backend API surface

Full request/response reference: [`docs/api/api_reference.md`](../api/api_reference.md).
Live OpenAPI UI is served by the backend at `/docs` (Swagger) and `/redoc`.

| Method & path | Purpose |
| --- | --- |
| `GET /api/health` | Service, database, MQTT, offline-monitor status and metrics. |
| `GET /api/config` | Thresholds, offline window, filter settings, topics, data mode. |
| `GET /api/bins` | List bins (`status`, `simulated`, `include_inactive`, pagination). |
| `POST /api/bins` | Register a bin (`201`, duplicate `409`). |
| `GET /api/bins/{bin_id}` | Bin detail with latest reading, active alerts. |
| `GET /api/bins/{bin_id}/collections` | Collection records for a bin. |
| `POST /api/bins/{bin_id}/collections` | Record a manual collection (`201`). |
| `GET /api/readings` | Paged reading history (`bin_id`, `sensor_status`, `valid_only`, `from`, `to`). |
| `GET /api/alerts` | Paged alerts (`bin_id`, `status`, `acknowledged`, `alert_type`). |
| `POST /api/alerts/{alert_id}/acknowledge` | Idempotent acknowledge. |
| `GET /api/analytics/overview` | KPI overview. |
| `GET /api/analytics/fill-trends` | Daily trends, waste estimate, comparisons. |
| `GET /api/analytics/predictions` | Time-to-full estimates with states. |

Validation errors return `422`; unknown bin/alert returns `404`; duplicate bin
returns `409`. List endpoints include pagination (`items`, `total`, `page`,
`page_size`, `pages`).

## 10. Frontend architecture

- React 19 + TypeScript SPA built by Vite 8. Routes: `/` (Overview), `/bins`,
  `/bins/:binId` (lazy), `/live`, `/alerts`, `/analytics` (lazy), `/map`
  (lazy), `/settings`, and a catch-all not-found page.
- `src/api/client.ts` wraps `fetch` (query building, JSON parsing, error
  normalisation, `AbortSignal`); `src/api/endpoints.ts` has one typed helper
  per route; `src/api/types.ts` mirrors backend schemas.
- `useResource(loader, refreshMs, deps)` in `src/hooks/useResource.ts` polls
  with abort-on-unmount, pauses while the tab is hidden, and supports manual
  reload. `secondaryPollMs` slows secondary resources and disables them when
  the user pauses polling.
- Settings (`src/context/SettingsContext.tsx`) persist the refresh interval
  (`3 s / 5 s / 10 s / 30 s / Paused`, default 5 s) in `localStorage` under
  `smartwaste.settings.v1`.
- Shared state components provide loading, empty and error states with retry on
  every data page; `DataModeBadge` labels simulated data in the top bar.
- `Suspense` + a pathname-keyed `ErrorBoundary` isolate lazy pages and runtime
  errors. Leaflet + OpenStreetMap tiles power the Smart City Map.

## 11. Configuration

All configuration is environment based (`backend/app/config.py`,
pydantic-settings) and loaded from the repository-root `.env` (never
committed). `.env.example` documents every variable. Key runtime settings:

| Setting | Default | Used by |
| --- | --- | --- |
| `DATABASE_URL` | required | Backend SQLAlchemy engine. |
| `TEST_DATABASE_URL` | – | Tests; database name must end in `_test`. |
| `API_BASE_URL` | `http://localhost:8000` | Simulator registration; docs/scripts. |
| `MQTT_ENABLED` / `MQTT_BROKER_HOST` / `MQTT_PORT` | `true` / `localhost` / `1883` | Backend subscriber. |
| `MQTT_DATA_TOPIC` / `MQTT_ALERT_TOPIC` | `smartwaste/bin/+/data` / `alert` | Subscriptions. |
| `BIN_OFFLINE_AFTER_SECONDS` / `OFFLINE_CHECK_INTERVAL_SECONDS` | `30` / `5` | Offline monitor. |
| `MAX_CLOCK_SKEW_SECONDS` | `300` | Future timestamp rejection & manual collection guard. |
| `SENSOR_MEDIAN_WINDOW` | `5` | Median filter. |
| `COLLECTION_DROP_THRESHOLD_PERCENTAGE` | `25` | Collection detection. |
| `CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | FastAPI CORS. |
| `VITE_API_PROXY_TARGET` / `VITE_DEV_PORT` | `http://127.0.0.1:8000` / `5173` | Vite dev/preview proxy and port. |

## 12. Design decisions and trade-offs

- **Server-authoritative state:** devices propose telemetry; the backend
  validates, recomputes fill, deduplicates and owns alerts/offline detection.
  Device alerts cannot create state the server has not observed.
- **Connectivity vs fill alerts separated:** a CRITICAL bin that goes offline
  keeps its CRITICAL alert and gains an OFFLINE alert, instead of losing
  collection priority.
- **Error events are never fill:** faults and out-of-range echoes are stored
  with null fill and cannot masquerade as a full bin.
- **HTTP polling instead of WebSockets/SSE:** simpler, robust behind proxies;
  the UI refreshes every 5 s by default and pauses when the tab is hidden.
  Trade-off is higher request volume and up to one interval of latency.
- **PostgreSQL + Alembic single revision:** clean local setup with one
  reversible migration. Trade-off: no upgrade path from earlier schemas exists
  because this is the initial release.
- **Median filter state is in-process:** cheap filtering without a state table;
  trade-off is that it resets on restart and assumes a single backend worker.
- **No authentication in this version:** the API and dashboard assume a trusted
  local/private network. Adding auth, TLS and broker credentials is a
  prerequisite for any public or municipal deployment (see deployment guide).

## 13. Failure modes

| Failure | Behaviour |
| --- | --- |
| Broker down at startup or later | Subscriber reports `mqtt.connected: false` and reconnects automatically; telemetry resumes and wildcard topics are re-subscribed. |
| Database down | `/api/health` reports `database.connected: false`; API returns errors; backend reconnects via `pool_pre_ping`. |
| Node silent > 30 s | Offline monitor marks bin `OFFLINE` (`NO_DATA`), raises one `OFFLINE` alert, keeps measured fill and threshold alerts. |
| Sensor fault / out of range | Error reading stored with null fill; `SENSOR_ERROR` alert raised once; bin shown `OFFLINE` with the error sensor status; resolves on next valid reading. |
| Duplicate MQTT delivery | Deduplicated by `message_key`; not re-stored, no duplicate alerts. |
| Clock ahead / late messages | Future > 300 s rejected; late messages stored as historical without touching live state. |
| Backend restart | MQTT and offline monitor restart via lifespan; median windows reset; database state persists. |
| Unknown bin or inactive bin | Telemetry logged as `unknown_bin`/ignored; bins must be registered first. |

## 14. Known limitations

- ESP32 firmware was not compiled, flashed or bench-tested (no PlatformIO,
  board or sensor available); hardware accuracy claims require the checklist in
  `docs/testing/sensor_validation.md`.
- Browser UI is covered by Vitest/jsdom tests plus a Playwright + Edge E2E suite
  (`frontend/e2e`, 35 tests) against an isolated stack; there is still no
  cross-browser (Firefox/Safari) or real-device testing.
- Single backend process; in-memory median filter, auth rate limiter and counters
  are not shared across replicas.
- Map tiles come from public OpenStreetMap servers and need internet access.

## 15. Later additions (Phases 1–4)

The sections above describe the original core. These additions are documented
in detail in the API reference, the E2E testing guide and the component
READMEs.

### Collection planning (`vehicles`, `crews`, `collection_schedules`, `collection_routes`, `route_stops`)
- Planning endpoints under `/api` manage vehicles, crews, weekly schedules,
  routes and ordered stops.
- Distances are Haversine great-circle kilometres by default, with an optional
  OSRM `/table` integration (`OSRM_BASE_URL`); each route records
  `distance_method` (`haversine`/`osrm`) and the dashboard labels it. No
  road-network claim is made when Haversine is used.
- Stop order is a nearest-neighbour + 2-opt heuristic over registered bin
  coordinates. It is not a capacity- or time-window-constrained vehicle
  routing problem.
- Priorities are snapshotted on each stop when the route is planned; collecting
  a stop creates a normal `collection_records` row and resolves alerts.
- The Leaflet map overlays a route (`/map?route=<id>`) as straight segments
  between stops unless OSRM was used.

### Authentication and authorization (`users`, `refresh_tokens`)
- scrypt password hashes (standard library), HS256 JWT access tokens (15 min
  default) and rotating opaque refresh tokens (7 days) stored only as SHA-256
  hashes; reuse of a rotated token revokes the token family.
- Roles ADMIN / OPERATOR / VIEWER are enforced by FastAPI dependencies on every
  protected route. `/api/health`, registration, login, refresh and logout are
  public.
- The role is read from the database on every request; the frontend hides
  controls by role but is not the security boundary.
- Authentication endpoints are rate-limited in-process; CORS uses explicit
  configured origins.

### MQTT security profile
- The default local broker remains anonymous and loopback-only.
- `mosquitto.secure.conf` + `acl` disable anonymous access and restrict each
  account to its topics; `setup_auth.ps1` creates the gitignored password file.
  No TLS is configured in either profile, so MQTT stays local-network only.
