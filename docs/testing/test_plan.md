# Test Plan — Smart Waste Management & Bin Level Detection System

This plan describes how the system is verified: what is in scope, which test
levels exist, what each covers, how test data and environments are managed, and
which risks remain. Observed outcomes of the latest run are recorded separately
in [`test_results.md`](test_results.md); hardware validation status is in
[`sensor_validation.md`](sensor_validation.md).

## 1. Scope

### In scope (verified by automated tests and live simulation)

- Fill calculation from distance and bin geometry, clamping, out-of-range
  detection, fill-band classification and label mapping.
- Telemetry/alert payload schema validation, strict unknown-field rejection,
  topic parsing, `bin_id` pattern and timestamp rules.
- Backend REST API: bins (list, register, detail, collections), readings,
  alerts (list, acknowledge), analytics (overview, fill-trends, predictions),
  health and config endpoints; status codes, error bodies, pagination, filters.
- Ingestion pipeline: deduplication, future-clock rejection, unknown/inactive
  bins, server-side range check, fill/status consistency, rolling-median
  filter, historical backfill, collection detection.
- Alert automation: threshold bands, `SENSOR_ERROR`, `OFFLINE`, self-healing /
  de-duplication, acknowledgement, resolution by telemetry and by collections,
  device `/alert` reconciliation rules.
- Offline monitor: marking stale bins `OFFLINE`, alert behaviour for bins that
  never reported versus bins that previously reported.
- Analytics: overview aggregates, daily trends, waste-generation estimate, bin
  comparison, prediction edge cases and statistical method.
- Simulator: all six scenarios, generated payload conformance, registration,
  publishing/reconnect behaviour, history generator and CSV output.
- Database: Alembic migration upgrade/downgrade, constraints, indexes, cascade
  behaviour, and metadata-vs-migration check.
- Frontend: formatting, API client, hooks/polling behaviour, the main pages
  and their loading/empty/error states, settings persistence, lazy routes,
  authentication flows, production build.
- Browser end-to-end (Playwright): the full dashboard in real Edge against an
  isolated backend/database (see [`e2e_testing.md`](e2e_testing.md)).
- Full-stack integration against live PostgreSQL, Mosquitto, backend and
  simulator (MQTT → DB → HTTP API), including the offline timeout path.

### Out of scope / not validated

- **ESP32 firmware compilation, flashing, and on-device behaviour** — no
  PlatformIO/Arduino toolchain, ESP32 board or HC-SR04 sensor was available.
  The firmware is statically reviewed reference code; the bench checklist in
  [`../hardware/hardware_guide.md`](../hardware/hardware_guide.md) must be
  executed with real hardware.
- Physical sensor accuracy, mounting effects, enclosure/power/condensation
  behaviour.
- Real Wi-Fi, NTP and LAN MQTT traffic from an embedded device; broker
  authentication/TLS.
- Browser rendering on real mobile devices and cross-browser visual QA
  (component tests run in jsdom; the architecture diagram was rendered once
  for visual inspection with headless Edge).
- Load, soak, fuzz and penetration testing; multi-worker or multi-instance
  backend deployment.

## 2. Test levels and suites

| Level | Location | Command | What it proves |
| --- | --- | --- | --- |
| Backend unit | `backend/tests/unit/` | `pytest tests -k unit` (or the full command in §4) | Pure logic: sensor formula, band classification, payload schemas, topic parsing, alert rule helpers, prediction regression/outlier/segmentation, trend aggregation, offline monitor logic with fakes. |
| Backend API | `backend/tests/api/` | included in backend suite | HTTP contract via FastAPI `TestClient`: status codes, error payload bodies, validation, pagination, filters, analytics responses. |
| Backend integration | `backend/tests/integration/` | included in backend suite | Ingestion service against a real migrated PostgreSQL test database; live MQTT subscriber tests against the compose Mosquitto broker. |
| Simulator | `tests/simulator/test_simulator.py` | `pytest tests\simulator` | Scenario files and parser, deterministic payload generation, MQTT wire-schema conformance of generated samples, publisher lifecycle and reconnection, registration flow, history generator and CSV. |
| Frontend | `frontend/src/test/` | `npm test` (Vitest + Testing Library, jsdom) | Formatting helpers, API client, polling hook, components, the main pages and their states, telemetry helpers, settings persistence, authentication flows. |
| Browser E2E | `frontend/e2e/` | `npm run test:e2e` (Playwright + Edge) | Real browser against an isolated stack: authentication/roles, dashboard, bins, lifecycle, alerts, map, planning, responsive layouts at 1366×768 / 768×1024 / 390×844, portfolio screenshots. |
| System (live E2E) | `tests/system/test_live_system.py` | `pytest tests\system` with the stack running | End-to-end flows against live PostgreSQL, Mosquitto and a running backend on port 8010: health/config, validation, dedupe + historical backfill, alert lifecycle + acknowledge + telemetry collection, sensor error/out-of-range + recovery, manual collection + device alert topic, offline monitor timeout + recovery, analytics. |
| Build check | `frontend/` | `npm run build` | TypeScript (`tsc --noEmit`) and Vite production bundling succeed. |
| Manual live simulation | `simulator/bin_simulator.py <scenario>` | see `docs/testing/test_results.md` | Each scenario exercised against the running stack; database/API snapshots compared with the scenario's intent. |

## 3. Traceability to requirements

| Requirement | Primary evidence |
| --- | --- |
| `HC-SR04 → ESP32 → Wi-Fi/MQTT → Mosquitto → FastAPI → PostgreSQL → React dashboard` flow | System tests + live simulator scenarios cover MQTT → Mosquitto → FastAPI → PostgreSQL → API; React → API covered by frontend tests; ESP32 leg is reference-only (unverified). |
| Fill formula and clamping | `tests/unit/test_sensor.py`, sensor validation doc. |
| Bands `NORMAL 0–<50`, `MONITOR 50–<80`, `ALMOST_FULL 80–<90`, `CRITICAL 90–100`, `OFFLINE` | `tests/unit/test_classification.py`, API tests, live scenarios. |
| Topics `smartwaste/bin/{bin_id}/data` and `/alert` | `tests/unit/test_topics.py`, `backend/tests/integration/test_mqtt_live.py`, live simulator runs. |
| Required endpoints and validation/dedupe/ack/reset behaviour | `backend/tests/api/*`, `backend/tests/integration/test_ingestion.py`, `tests/system/test_live_system.py`. |
| Tables `bins`, `bin_readings`, `alerts`, `collection_records` with FKs, indexes, checks | `backend/tests/integration/` (migration/schema checks) and `alembic check`. |
| No false "full" readings from invalid echoes | Sensor/schema/ingestion tests (`OUT_OF_RANGE`, non-OK payload rules), `offline_sensor` scenario. |
| Simulator scenarios `normal_operation`, `critical_bin`, `collection_and_reset`, `mqtt_disconnection`, `offline_sensor`, `rapid_filling` | `tests/simulator/test_simulator.py`, live runs recorded in `test_results.md`. |
| Dashboard pages, status indicators, simulated-data labelling, loading/empty/error states, responsive layout, polling settings | `frontend/src/test/*` and `npm run build`. |
| Documentation set and clean secrets | Final repository audit (no `.env` or real credentials tracked). |

## 4. Test environments and commands

Recorded environment: Windows 11, PowerShell 5.1, Python 3.14.6
(`backend/.venv`), Node.js 26 / npm 11, Docker 29 with
`smartwaste-postgres` (`postgres:17-alpine`) and `smartwaste-mosquitto`
(`eclipse-mosquitto:2`) bound to `127.0.0.1`.

```powershell
# Backend (run from backend/)
.\.venv\Scripts\python.exe -m pytest tests -o addopts="" -q -p no:cacheprovider -p no:warnings

# Simulator (run from repository root)
backend\.venv\Scripts\python.exe -m pytest tests\simulator -q -p no:cacheprovider

# Frontend (run from frontend/)
npm test
npm run build

# Live system tests (run from repository root; backend on 8010, DB reset first)
backend\.venv\Scripts\python.exe -m pytest tests\system -o addopts="" -q -p no:cacheprovider
```

Fixtures:

- Backend tests use `TEST_DATABASE_URL` (database name must end in `_test`);
  the suite creates/resets it and applies Alembic migrations. MQTT and the
  offline monitor are disabled for unit/API tests through settings overrides
  so results are deterministic; live tests use `localhost:1883`.
- System tests use the real backend settings (30 s offline timeout, 5 s check
  interval, 300 s clock skew, 25 pp collection drop) and register temporary
  `SYS…` bins. They reset nothing themselves, so reset the development
  database before running and afterwards if a pristine demo is desired.
- Simulator and frontend tests are self-contained (no network, fake
  clock/publisher/API).

## 5. Test data

- **Synthetic deterministic data:** simulator scenarios use seeded noise and
  fixed bin geometry (`BIN001`–`BIN005`, 40 cm depth, sensor range 2–45 cm);
  `generate_history.py` uses a fixed seed (42) and emits 30-minute samples.
- **Sample CSV:** `data/sample_historical_readings.csv` (725 rows, labelled
  `source=simulated_history`) produced by the history generator with default
  options; not real measurements.
- **Edge/boundary inputs:** band boundaries 0, 49.99, 50, 79.99, 80, 89.99, 90,
  100; distance 0, 2, 45, 400, > 400; clock exactly at / beyond 300 s skew;
  drop exactly 25 pp and landing exactly 20 %; pagination beyond last page;
  naive timestamps; unknown bins/alerts; inactive bins.
- **Failure inputs:** malformed JSON, unknown fields, topic/payload `bin_id`
  mismatch, wrong topic, missing credentials (not tested against real
  secrets), broker restart/disconnect windows, sensor `NO_ECHO`,
  `OUT_OF_RANGE`, `TIMEOUT`-style non-OK statuses.

## 6. Entry / exit criteria

Entry: Docker services healthy; `.env` present and gitignored; migrations at
head; dependencies installed from pinned requirement files.

Exit for a recordable result: every suite above executed in the same working
session with exit code 0 and counts recorded; live simulator scenarios produce
expected database/API state; no open severity-1/2 defects in tested scope.
Known limitations (unverified firmware/hardware, polling instead of push, no
auth) are documented rather than waived silently.

## 7. Risks and mitigations

| Risk | Mitigation in tests / docs |
| --- | --- |
| Invalid ultrasonic echo misread as "bin full" | Non-OK payloads must carry null distance/fill; server range check stores `OUT_OF_RANGE` with null values; alerts stay `SENSOR_ERROR`, never threshold; covered by unit/ingestion/system tests and `offline_sensor` scenario. |
| Duplicate delivery inflates data or alerts | `message_key` dedupe tested for `message_id` and payload hash; duplicate log/metric counters verified live. |
| Timing flakiness in live tests | Live tests use generous margins around the 30 s timeout (wait > 35 s, verify recovery); simulator tests that need timing use fake clocks/publishers. |
| Stale median window after reset/recovery | Filter resets on sensor error and detected collection; documented that a DB reset requires a backend restart because windows are in memory. |
| Broker/network loss | Simulator reconnect path tested (`test_disconnect_stops_loop_and_next_connect_restarts_it` and live `mqtt_disconnection` run). |
| Real hardware divergence from simulator | Firmware kept as close as possible to simulator wire format; explicit unverified status; bench checklist with acceptance measurements. |
| Test data pollution | Development DB reset procedure documented; backend tests isolated in `*_test` database. |
