# Test Results

Recorded on 2026-12-18 from actual runs in this workspace. Every number below
comes from a command executed against the code in this repository; no results
are estimated. Environment: Windows 11, PowerShell 5.1, Python 3.14.6
(`backend/.venv`), Node.js 26.14.0 / npm 11.21.3, Docker 29.10.1 with
`postgres:17-alpine` (`smartwaste-postgres`) and `eclipse-mosquitto:2`
(`smartwaste-mosquitto`) on loopback. The plan and scope are in
[`test_plan.md`](test_plan.md).

## 0. Latest results (Phase 4, 2026-12-18)

These supersede the earlier baseline figures in the sections below.

| Suite | Result |
| --- | --- |
| Backend pytest (unit + API + integration + live MQTT + MQTT security) | **530 passed** (137.26 s) |
| Simulator pytest (incl. Wokwi project/bridge checks) | **104 passed** (6.05 s) |
| Frontend Vitest | **102 passed**, 8 files (39.50 s) |
| Frontend typecheck + production build | exit 0 |
| Live system tests (against the isolated E2E backend) | **8 passed** (47.87 s) |
| Playwright browser E2E (Edge; setup + app + responsive + screenshots) | **35 passed** (3.9 min) |
| Alembic | `0003_authentication_and_users (head)`, `alembic check` clean |

Details of the browser suite, responsive findings and screenshots:
[`e2e_testing.md`](e2e_testing.md). The sections below are the earlier
Phase 1 baseline record and remain as historical detail.

## 1. Summary

| Suite | Command location | Result | Exit code | Wall time |
| --- | --- | --- | --- | --- |
| Backend (unit + API + integration + live MQTT) | `backend/` | **351 passed** (pytest: 49.13 s) | 0 | 63.3 s |
| Simulator | repository root | **63 passed** (pytest: 5.76 s) | 0 | 7.8 s |
| Frontend (Vitest) | `frontend/` | **82 passed, 6 files** (Vitest: 31.05 s) | 0 | 39.5 s |
| Frontend production build | `frontend/` | **built successfully** (2905 modules, 2.53 s bundling after `tsc --noEmit`) | 0 | 26.7 s |
| Live system tests (E2E) | repository root | **8 passed** (pytest: 50.26 s) | 0 | 52.3 s |
| Live simulator scenarios | repository root | **6/6 scenarios passed** (see §5; `mqtt_disconnection` re-run after a fix) | 0 | see §5 |
| History generator + analytics (live) | repository root | generator **exit 0**, 725 messages, 0 failures; analytics verified (§6) | 0 | 24.0 s + 35.3 s drain |
| Alembic migration state | `backend/` | `0001_initial_schema (head)`; `alembic check` → *No new upgrade operations detected* | 0 | – |

Commands:

```powershell
# Backend (from backend/)
.\.venv\Scripts\python.exe -m pytest tests -o addopts="" -q -p no:cacheprovider -p no:warnings

# Simulator (from repository root)
backend\.venv\Scripts\python.exe -m pytest tests\simulator -q -p no:cacheprovider

# Frontend (from frontend/)
npm test
npm run build

# System (from repository root; backend on 127.0.0.1:8010, Postgres + Mosquitto running)
backend\.venv\Scripts\python.exe -m pytest tests\system -o addopts="" -q -p no:cacheprovider
```

## 2. Backend suite (351 tests)

Collected counts per file (`pytest --collect-only`):

| Area | File | Cases |
| --- | --- | --- |
| Unit | `tests/unit/test_sensor.py` | 56 |
| Unit | `tests/unit/test_classification.py` | 30 |
| Unit | `tests/unit/test_telemetry_validation.py` | 49 |
| Unit | `tests/unit/test_topics.py` | 18 |
| Unit | `tests/unit/test_alerts.py` | 16 |
| Unit | `tests/unit/test_offline_monitor.py` | 10 |
| Unit | `tests/unit/test_predictions.py` | 14 |
| Unit | `tests/unit/test_trends.py` | 6 |
| API | `tests/api/test_api_bins.py` | 49 |
| API | `tests/api/test_api_readings_alerts.py` | 25 |
| API | `tests/api/test_api_analytics.py` | 13 |
| API | `tests/api/test_api_system.py` | 15 |
| Integration | `tests/integration/test_ingestion.py` | 45 |
| Integration | `tests/integration/test_mqtt_live.py` | 5 |
| **Total** | | **351** |

Area totals: unit **199**, API **102**, integration **50** (45 pipeline + 5
live MQTT against the compose Mosquitto broker). The suite runs against
`TEST_DATABASE_URL` (database name ending in `_test`, reset and migrated by
`tests/conftest.py`). Latest result line: `351 passed in 49.13s`.

## 3. Simulator suite (63 tests)

`63 passed in 5.76s`. Covers the six scenario files (presence, BIN001–BIN005
geometry consistency across scenarios, generated samples conforming to the MQTT
wire schema), scenario parsing errors, deterministic generation, sequencing,
registration against a fake API, publisher behaviour, history generation and
CSV output, and the reconnect regression test
`test_disconnect_stops_loop_and_next_connect_restarts_it` (see §7).

## 4. Frontend suite (82 tests) and build

| File | Tests |
| --- | --- |
| `src/test/apiClient.test.ts` | 10 |
| `src/test/components.test.tsx` | 13 |
| `src/test/format.test.ts` | 8 |
| `src/test/hooks.test.tsx` | 12 |
| `src/test/pages.test.tsx` | 30 |
| `src/test/telemetry.test.ts` | 9 |
| **Total** | **82 (6 files)** |

Vitest runs on jsdom with mocked API responses (`src/test/mockApi.ts`);
pages are exercised for loading, empty, error and populated states. The
production build (`tsc --noEmit && vite build`) exited 0 and emitted
`dist/` (largest chunks: `LineChart` 416.59 kB, `index` 357.45 kB, `MapPage`
160.67 kB; Map, Analytics, Bin Detail and the chart chunk are lazy-loaded).

## 5. Live simulator scenarios

Each scenario was run with a freshly reset database and a restarted backend on
port 8010 (`BIN001`–`BIN005` registered by the simulator). Snapshots were taken
from the REST API ~6 s after the simulator finished. Times are the runner's
wall clock including the 60 s scenario duration and post-run collection.

| Scenario | Exit | Wall | Readings | Simulator summary | Observed final state (highlights) |
| --- | --- | --- | --- | --- | --- |
| `normal_operation` | 0 | 72.9 s | 150 | `telemetry_published=150 alerts_published=2 dropped_disconnected=0 publish_failures=0` | All bins OK/online: BIN001 40.12 NORMAL, BIN002 62.0 MONITOR, BIN003 36.6 NORMAL, BIN004 57.34 MONITOR, BIN005 27.02 NORMAL; 2 active MONITOR alerts (BIN002, BIN004); 30 publishes per bin. |
| `critical_bin` | 0 | 52.8 s | 100 | `telemetry_published=100 alerts_published=6 ...` | BIN001 94.58 CRITICAL, BIN002 86.78 ALMOST_FULL, BIN003 92.28 CRITICAL, BIN004 33.83 NORMAL (earlier band alert resolved), BIN005 60.72 MONITOR; one active alert per current band (CRITICAL*/ALMOST_FULL*/MONITOR*). |
| `collection_and_reset` | 0 | 73.1 s | 200 | `telemetry_published=200 alerts_published=6 ...` | BIN001 16.93 NORMAL with 3 resolved alerts (MONITOR, ALMOST_FULL, CRITICAL) and 1 `telemetry_detected` collection; BIN002 23.18 NORMAL with 2 resolved alerts and 1 collection; BIN004 still MONITOR (1 active). In the repeated run the detected drops were BIN001 92.45 % → 7.1 % and BIN002 83.69 % → 10.49 %. |
| `mqtt_disconnection` | **1 → fixed → 0** | 53.8 s → 74.2 s | 45 → 120 | after fix: `telemetry_published=120 alerts_published=3 dropped_disconnected=30 publish_failures=0` | Initial run failed at the +18 s reconnect (see §7). After the fix: "Simulated MQTT disconnection for 12.0 s" at 18 s, "MQTT reconnected; resuming publishes" at 30 s, 24 publishes per bin, all bins online afterwards (BIN001 58.2 MONITOR, BIN002 64.82 MONITOR, BIN003 43.94 NORMAL, BIN004 70.26 MONITOR, BIN005 29.03 NORMAL); `mqtt.metrics.received=123, accepted=120, device_alert_ignored=3`; offline monitor `last_marked_offline=0` (the 12 s gap stayed below the 30 s timeout). |
| `offline_sensor` | 0 | 72.9 s | 96 | `telemetry_published=96 alerts_published=1 ...` | Per-bin publishes `{"BIN001": 30, "BIN002": 3, "BIN003": 25, "BIN004": 30, "BIN005": 8}`. BIN002 ended OFFLINE/NO_DATA with an active OFFLINE alert; BIN005 ended OFFLINE/NO_DATA with threshold MONITOR preserved plus an active OFFLINE alert; BIN001 and BIN003 recovered to NORMAL with their SENSOR_ERROR alerts resolved; BIN004 normal. |
| `rapid_filling` | 0 | 58.6 s | 150 | `telemetry_published=150 alerts_published=11 ...` | BIN001 92.6 CRITICAL, BIN002 92.62 CRITICAL, BIN003 90.52 CRITICAL, BIN004 76.26 MONITOR, BIN005 74.88 MONITOR; each bin's CRITICAL/MONITOR alert active after spanning NORMAL→MONITOR→ALMOST_FULL→CRITICAL (earlier bands resolved); 30 publishes per bin. |

The clean multi-scenario runner completed `normal_operation`, `critical_bin`,
`collection_and_reset`, `offline_sensor` and `rapid_filling` successfully;
`mqtt_disconnection` failed in that run because of the simulator reconnect bug
and passed in the dedicated re-run after the fix. All six scenarios therefore
have a successful live result, but not all six inside one runner invocation.

## 6. History generator and analytics (live)

`simulator/generate_history.py --hours 72 --csv-out %TEMP%\hist-verify.csv`
against the running backend and broker:

- Generator exit 0 in 24.0 s: `Published 725 messages, 0 failures
  (newest-first per bin)`; CSV written with 725 data rows.
- Backend drained in 35.3 s: `mqtt.metrics.received=725, accepted=5,
  historical=720`, 0 duplicates/rejections; 725 readings stored.
- `GET /api/analytics/fill-trends?days=7`: 4 UTC days (2026-12-15 … 2026-12-18)
  with 125/240/240/120 readings, daily average fill 33.0 / 42.93 / 42.98 /
  40.3 %; waste-generation estimate 283.36 / 614.41 / 624.04 / 318.7 pp;
  `bin_comparison` covered all five bins with per-bin averages ~38–43.5 % and
  145 readings each.
- `GET /api/analytics/fill-trends?days=1`: 2 days (2026-12-17, 2026-12-18) as
  expected for a rolling 24 h window.
- `GET /api/analytics/predictions?window_hours=168`: `method =
  "robust_linear_regression"`; BIN001/BIN002/BIN003 `PREDICTED` with `high`
  confidence (e.g. BIN003 63.56 % at 4.51 pp/h → 8.09 h to full, 26 readings
  used); BIN004 `INSUFFICIENT_DATA` (`insufficient_historical_data`, 1 reading
  after reset segmentation); BIN005 `PREDICTED` with `low` confidence (3
  readings). `window_hours=24` produced the same states.
- After the history burst ended, BIN001/BIN002 were marked OFFLINE by the
  offline monitor (no fresh telemetry) while their fill values were preserved
  and MONITOR alerts stayed active; BIN003 stayed MONITOR, BIN004/BIN005
  NORMAL. This is the documented offline behaviour, not a failure.

## 7. Defect found and fixed during integration

| Item | Detail |
| --- | --- |
| Symptom | `mqtt_disconnection` scenario aborted at the +18 s reconnect: `could not connect to MQTT broker localhost:1883 within 8.0s (no response)`. |
| Root cause | In `simulator/bin_simulator.py`, `MqttPublisher.disconnect()` called paho's `disconnect()`, which terminates the network-loop thread. On the next `connect()`, paho's `reconnect()` had no running loop and timed out. |
| Fix | `disconnect()` now calls `loop_stop()` and marks the loop as stopped; `connect()` clears the stale disconnect reason and, when the loop was previously started but its thread is gone, uses `connect_async()` + `loop_start()` again. `close()` delegates to `disconnect()`. |
| Regression test | `tests/simulator/test_simulator.py::test_disconnect_stops_loop_and_next_connect_restarts_it` (simulator suite 63 passed). |
| Live verification | The `mqtt_disconnection` scenario re-run passed (exit 0, 120 readings, reconnect at 30 s, 30 publishes dropped while disconnected). |

No other defects were found in the final runs.

## 8. Migration and schema checks

- `alembic current` → `0001_initial_schema (head)`.
- `alembic check` → `No new upgrade operations detected.` (ORM metadata matches
  the migration).
- The migration was previously verified upgrade → downgrade → upgrade; the
  development database contains `alembic_version`, `bins`, `bin_readings`,
  `alerts`, `collection_records`.

## 9. Notes and caveats

- The backend suite includes live MQTT tests, so PostgreSQL and Mosquitto must
  be running; the reported counts are from a run with both healthy.
- Live system tests register extra `SYS…` bins and readings in the
  development database (there is no delete endpoint). Reset with
  `TRUNCATE alerts, collection_records, bin_readings, bins RESTART IDENTITY CASCADE;`
  and restart the backend for a pristine demo state.
- Live simulator numbers vary slightly between runs because of timing jitter;
  the table records single observed runs.
- Timing-sensitive tests assume the default settings (30 s offline timeout,
  5 s check interval, 300 s clock skew, 25 pp collection drop).
- **No hardware result exists.** The ESP32 firmware was not compiled, flashed
  or tested on a device; see [`sensor_validation.md`](sensor_validation.md).
