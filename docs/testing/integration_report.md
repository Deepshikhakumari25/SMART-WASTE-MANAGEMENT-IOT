# Integration Report

This report records how the parts of the system were integrated and what was
actually exercised end to end on 2026-12-18. Detailed counts are in
[`test_results.md`](test_results.md); hardware status is in
[`sensor_validation.md`](sensor_validation.md).

## 1. Integrated path

```
HC-SR04 ──(unverified firmware)── ESP32 ──Wi-Fi/MQTT── Mosquitto
                                                        │
simulator / history generator ──MQTT──────────────────────┤
                                                        ▼
                                     FastAPI ingestion ──► PostgreSQL
                                                        │
                                     REST API ──► React dashboard
```

The ESP32 leg is reference firmware only (never compiled or flashed). The
simulator publishes the same MQTT wire format the firmware is designed to emit,
which is what allows the rest of the chain to be exercised for real.

## 2. Integration evidence

| Integration | How it was exercised | Result |
| --- | --- | --- |
| Mosquitto ↔ backend subscriber | `backend/tests/integration/test_mqtt_live.py` (5 tests) against `localhost:1883`; live scenarios | passed |
| MQTT payload → ingestion → PostgreSQL → REST API | 8 live system tests + 6 live simulator scenarios | passed |
| Ingestion → alert automation → bin state | system tests (threshold lifecycle, sensor error, offline monitor, collections); live scenarios | passed |
| Ingestion → median filter → collection detection | system test `test_threshold_alert_lifecycle_acknowledge_and_telemetry_collection`; `collection_and_reset` scenario (2 detected collections) | passed |
| Offline monitor → API | system test `test_offline_monitor_marks_silent_bin_offline_and_valid_data_recovers` (~30 s timeout); `offline_sensor` scenario | passed |
| History generator → MQTT → backend → analytics endpoints | live run: 725 messages, 0 failures; fill-trends and predictions verified (§4) | passed |
| ORM models ↔ Alembic migration | `alembic upgrade head`, `alembic check` ("No new upgrade operations detected") | passed |
| Backend API ↔ dashboard | Frontend API-client/page tests with mocked responses; endpoint shapes covered by backend API tests | partial (no browser E2E) |
| ESP32 firmware ↔ broker/backend | Not possible without hardware/toolchain | not exercised |

## 3. Live system tests (8/8 passed)

`tests/system/test_live_system.py`, run against the real backend on
`127.0.0.1:8010`, PostgreSQL and Mosquitto (`8 passed in 50.26s`):

1. `test_health_and_config_expose_runtime_dependencies` — `/api/health` shows
   database + MQTT connected and offline monitor running; `/api/config`
   exposes thresholds, topics and notes.
2. `test_validation_rejections_do_not_store_readings` — malformed payloads
   (bad schema, topic/payload mismatch, future timestamp, inconsistent
   fill/status) are rejected and nothing is stored.
3. `test_deduplication_and_historical_backfill` — a repeated message is stored
   once; an older timestamp is stored as historical without changing live
   state.
4. `test_threshold_alert_lifecycle_acknowledge_and_telemetry_collection` —
   band alerts follow transitions, acknowledge is idempotent, a ≥ 25 pp drop
   creates a `telemetry_detected` collection and resolves alerts.
5. `test_sensor_error_range_fault_and_recovery` — out-of-range/no-echo
   telemetry produces error events with null fill (never "full"), a
   `SENSOR_ERROR` alert, and a valid reading recovers the bin.
6. `test_manual_collection_and_device_alert_topic` — manual collection is
   recorded (`source=manual`), resolves active alerts, and the device
   `/alert` topic is reconciled against server state.
7. `test_offline_monitor_marks_silent_bin_offline_and_valid_data_recovers` —
   after the 30 s timeout the bin is OFFLINE with an alert; a new valid
   reading brings it back.
8. `test_analytics_overview_trends_and_predictions` — overview, fill trends
   and predictions respond consistently with the data present.

## 4. Live simulation and history generation

- All six scenarios (`normal_operation`, `critical_bin`,
  `collection_and_reset`, `mqtt_disconnection`, `offline_sensor`,
  `rapid_filling`) ran against the real stack; `mqtt_disconnection` passed only
  after fixing a simulator reconnect bug (§5). Each run reset the database and
  restarted the backend so in-memory median windows could not leak between
  runs.
- Observed cross-check examples: `critical_bin` ended with CRITICAL/ALMOST_FULL
  bins and matching active alerts; `collection_and_reset` resolved the
  threshold alerts of BIN001/BIN002 exactly when the detected drops occurred
  (92.45 → 7.1 % and 83.69 → 10.49 %) and created one collection record each;
  `offline_sensor` ended with two bins OFFLINE (one preserving an active
  MONITOR threshold alert) while sensor-fault bins recovered.
- `generate_history.py --hours 72` published 725 messages (0 failures); the
  backend stored 720 historical readings + 5 current ones. `/api/analytics/fill-trends?days=7`
  returned four days of data and `predictions` returned
  `PREDICTED` results with `high` confidence for three bins,
  `INSUFFICIENT_DATA` for one and a `low`-confidence prediction for another.

## 5. Issue found and fixed

The first clean `mqtt_disconnection` run failed: after the planned 12 s link
loss the simulator could not reconnect within 8 s. Root cause: paho's
`disconnect()` terminates the network-loop thread, so the subsequent
`reconnect()` had no loop to run in. `MqttPublisher` now stops the loop
explicitly, resets the stale disconnect reason and restarts the loop with
`connect_async()` + `loop_start()` when needed; a regression test was added
(63 simulator tests) and the live scenario re-ran successfully (exit 0,
reconnect at +30 s, 30 publishes dropped while disconnected, all bins online
afterwards).

## 6. Gaps and risks

- **ESP32/hardware leg unverified** (no board, sensor or toolchain). The
  firmware must be built, flashed and bench-tested per
  `docs/hardware/hardware_guide.md`.
- **No browser end-to-end test.** The dashboard is tested in jsdom with mocked
  API responses; the Vite proxy and real browser ↔ backend interaction were
  not automated. Manual use of the running dashboard was not part of the
  recorded evidence.
- **Polling, not push.** The UI refreshes by HTTP polling (configurable 3–30 s
  or paused); there is no WebSocket/SSE channel.
- **Single-process assumptions.** Median windows and MQTT metrics live in the
  backend process; run one uvicorn worker.
- **No authentication/TLS.** Local-development posture only (Mosquitto
  anonymous on loopback, open API).
- **Timing-sensitive tests** assume the default 30 s offline timeout, 5 s
  check interval, 300 s clock skew and 25 pp collection threshold.

## 7. Conclusion

The MQTT → backend → PostgreSQL → REST API integration and the analytics and
alert state machines are verified by real runs, including live broker traffic,
the offline timeout, collections and reconnects. The remaining unverified
integration is the physical sensor/ESP32 link and real-browser UI use; both are
documented rather than claimed as working.
