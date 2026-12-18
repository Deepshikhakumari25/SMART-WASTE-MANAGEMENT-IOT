# API Reference — Smart Waste Management & Bin Level Detection System

Base URL (local development in this workspace): `http://127.0.0.1:8010` — the
default documented port is `8000`; use whatever `API_BASE_URL` /
`VITE_API_PROXY_TARGET` are set to in `.env`.

- Interactive Swagger UI: `GET /docs`
- ReDoc: `GET /redoc`
- Machine-readable OpenAPI 3.1: `GET /openapi.json`
- All endpoints below are prefixed with `/api`.

The OpenAPI document emitted by the running backend is the authoritative source
for exact field constraints; this page documents the same behaviour in prose.

## Conventions

### Timestamps

All datetimes are timezone-aware ISO-8601, returned in UTC (for example
`2026-12-18T11:17:05.847613Z`). Query parameters `from`/`to` on
`GET /api/readings` must include a timezone offset (`Z` or `±HH:MM`); a naive
timestamp returns `422`.

### Enumerations

| Enum | Values |
| --- | --- |
| `BinStatus` | `NORMAL` (0–<50 %), `MONITOR` (50–<80 %), `ALMOST_FULL` (80–<90 %), `CRITICAL` (90–100 %), `OFFLINE` (no fresh valid telemetry) |
| `SensorStatus` | `OK`, `ERROR`, `NO_ECHO`, `OUT_OF_RANGE`, `TIMEOUT`, `NO_DATA`, `UNKNOWN` |
| `AlertType` | `MONITOR`, `ALMOST_FULL`, `CRITICAL`, `OFFLINE`, `SENSOR_ERROR` |
| `CollectionSource` | `manual`, `telemetry_detected` |

### Errors

| Status | Body | When |
| --- | --- | --- |
| `422` | `{"detail": [...]}` (FastAPI validation) or `{"detail": "message"}` | Invalid query/body/date range, future `collected_at`. |
| `404` | `{"detail": "Bin '<id>' not found"}` / `{"detail": "Alert <id> not found"}` | Unknown bin or alert id. |
| `409` | `{"detail": "Bin '<id>' is already registered"}` | `POST /api/bins` with an existing `bin_id`. |
| `503` | `HealthOut` with `status: "unhealthy"` | `GET /api/health` when the database check fails. |
| `500` | `{"detail": "Internal server error"}` | Unhandled exception (logged server-side). |

### Pagination

`GET /api/readings` and `GET /api/alerts` return a page envelope:

```json
{ "items": [], "total": 0, "page": 1, "page_size": 50, "pages": 0 }
```

`page` starts at 1; `page_size` is 1–200. `GET /api/alerts` additionally
returns `active_count`: the number of **active** alerts matching the bin/type
filters (independent of `status`/`acknowledged` filters and pagination).
Out-of-range pages return an empty `items` list.

---

## System

### `GET /api/health`

Reports service, database, MQTT subscriber and offline-monitor health. HTTP
`200` when `status` is `"ok"` or `"degraded"` (MQTT enabled but not currently
connected); HTTP `503` when the database is unreachable (`"unhealthy"`).

```json
{
  "status": "ok",
  "service": "Smart Waste Management API",
  "version": "0.1.0",
  "environment": "development",
  "timestamp": "2026-12-18T11:17:05.900000Z",
  "database": { "connected": true, "error": null },
  "mqtt": {
    "enabled": true,
    "connected": true,
    "broker": "localhost",
    "port": 1883,
    "client_id": "smartwaste-backend",
    "topics": ["smartwaste/bin/+/data", "smartwaste/bin/+/alert"],
    "last_connected_at": "2026-12-18T11:16:35.000000Z",
    "last_disconnected_at": null,
    "last_error": null,
    "metrics": {
      "received": 150, "accepted": 150, "historical": 0, "duplicate": 0,
      "rejected_invalid": 0, "rejected_future": 0, "unknown_bin": 0,
      "invalid_topic": 0, "device_alert_created": 0,
      "device_alert_deduplicated": 0, "device_alert_ignored": 0,
      "processing_error": 0
    }
  },
  "offline_monitor": {
    "enabled": true,
    "running": true,
    "interval_seconds": 5.0,
    "offline_after_seconds": 30.0,
    "last_run_at": "2026-12-18T11:17:05.000000Z",
    "last_marked_offline": 0
  }
}
```

The exact `mqtt.metrics` keys are those in `app/services/metrics.py`; the
counters are process-local and reset when the backend restarts.

### `GET /api/config`

Read-only runtime configuration used by the dashboard's Settings page.

```json
{
  "app_name": "Smart Waste Management API",
  "version": "0.1.0",
  "environment": "development",
  "data_mode": "simulation",
  "status_thresholds": [
    { "status": "NORMAL", "min_fill": 0, "max_fill": 49, "label": "0-49%" },
    { "status": "MONITOR", "min_fill": 50, "max_fill": 79, "label": "50-79%" },
    { "status": "ALMOST_FULL", "min_fill": 80, "max_fill": 89, "label": "80-89%" },
    { "status": "CRITICAL", "min_fill": 90, "max_fill": 100, "label": "90-100%" }
  ],
  "offline_after_seconds": 30.0,
  "sensor_median_window": 5,
  "collection_drop_threshold_percentage": 25.0,
  "mqtt_topics": {
    "data": "smartwaste/bin/+/data",
    "alert": "smartwaste/bin/+/alert"
  },
  "realtime_transport": "HTTP polling",
  "notes": ["..."]
}
```

`data_mode` is `"simulation"` (only simulated bins registered), `"hardware"`
(only hardware bins) or `"mixed"`. `notes` contains human-readable statements
including that simulated data is labelled and that live updates use HTTP
polling.

---

## Bins

### `GET /api/bins`

Returns all registered bins ordered by `bin_id`.

| Query param | Type | Default | Notes |
| --- | --- | --- | --- |
| `status` | `BinStatus` | – | Filter by current status. |
| `simulated` | boolean | – | `true` simulated bins only, `false` hardware only. |
| `include_inactive` | boolean | `false` | Include bins with `active_status=false`. |

Response (`BinListOut`):

```json
{
  "items": [ { "id": 1, "bin_id": "BIN001", "location": "Central Market - North Gate", "latitude": 12.9716, "longitude": 77.5946, "installation_date": "2026-01-15", "active_status": true, "bin_depth_cm": 40.0, "sensor_min_cm": 2.0, "sensor_max_cm": 45.0, "is_simulated": true, "current_fill_percentage": 40.12, "current_status": "NORMAL", "current_sensor_status": "OK", "last_threshold_status": "NORMAL", "last_distance_cm": 23.95, "last_seen_at": "2026-12-18T11:17:05.847613Z", "last_reading_at": "2026-12-18T11:17:05.847613Z", "created_at": "2026-12-18T11:16:35.000000Z", "updated_at": "2026-12-18T11:17:05.847613Z", "active_alert_count": 0 } ],
  "total": 5,
  "simulated": 5,
  "hardware": 0
}
```

`BinOut` fields: `id`, `bin_id`, `location`, `latitude`, `longitude`,
`installation_date`, `active_status`, `bin_depth_cm`, `sensor_min_cm`,
`sensor_max_cm` (effective value: stored value or `min(400, bin_depth_cm + 5)`),
`is_simulated`, `current_fill_percentage` (nullable), `current_status`,
`current_sensor_status`, `last_threshold_status` (nullable), `last_distance_cm`
(nullable), `last_seen_at` (nullable), `last_reading_at` (nullable),
`created_at`, `updated_at`, `active_alert_count`.

### `POST /api/bins`

Registers a bin. Returns `201` with `BinOut`; `409` if `bin_id` already exists;
`422` on validation failure.

Request body (`BinCreate`):

| Field | Rules |
| --- | --- |
| `bin_id` | required, `^[A-Za-z0-9][A-Za-z0-9_-]*$`, 1–32 chars |
| `location` | required, 2–255 chars |
| `latitude` | required, −90..90 |
| `longitude` | required, −180..180 |
| `installation_date` | optional `YYYY-MM-DD` (defaults to today UTC) |
| `active_status` | optional boolean, default `true` |
| `bin_depth_cm` | required, `> 0` and `<= 400` |
| `sensor_min_cm` | optional, `0..400`, default `2.0`, must be `< bin_depth_cm` |
| `sensor_max_cm` | optional, `<= 400`, must be `> sensor_min_cm`; default `min(400, bin_depth_cm + 5)` |
| `is_simulated` | optional boolean, default `true` (set `false` for a physical node) |

New bins start `OFFLINE` / `NO_DATA` with null fill until the first valid
telemetry arrives. Example:

```json
{
  "bin_id": "BIN006",
  "location": "University Gate",
  "latitude": 12.9352,
  "longitude": 77.6245,
  "bin_depth_cm": 45.0,
  "is_simulated": true
}
```

### `GET /api/bins/{bin_id}`

Returns `BinDetail`: all `BinOut` fields plus:

| Field | Type | Notes |
| --- | --- | --- |
| `latest_reading` | `ReadingOut` or `null` | Most recent reading stored for the bin (including error events) by `recorded_at`. |
| `active_alerts` | `AlertOut[]` | Active (`resolved_at` null) alerts for the bin, newest first. |
| `active_alert_count` | integer | Count of `active_alerts`. |

`bin_id` path pattern is the same as in `BinCreate`. Unknown → `404`.

### `GET /api/bins/{bin_id}/collections`

Returns a JSON **array** (not a page envelope) of collection records, newest
`collected_at` first. Query `limit` 1–200, default `50`. Unknown bin → `404`.

```json
[
  {
    "id": 1,
    "bin_id": "BIN001",
    "collected_at": "2026-12-18T11:19:33.170000Z",
    "fill_before_percentage": 92.5,
    "fill_after_percentage": 12.0,
    "collected_by": null,
    "notes": null,
    "source": "telemetry_detected",
    "created_at": "2026-12-18T11:19:33.714000Z"
  }
]
```

### `POST /api/bins/{bin_id}/collections`

Records a manual collection. Returns `201` with `CollectionOut`.

Request body (`CollectionCreate`, all fields optional):

| Field | Rules |
| --- | --- |
| `collected_at` | timezone-aware datetime; default now; future beyond the clock-skew allowance → `422` |
| `fill_before_percentage` | 0..100; default = bin's current fill (null if never measured) |
| `fill_after_percentage` | 0..100; default `0.0` |
| `collected_by` | string ≤ 100 chars |
| `notes` | string ≤ 500 chars |

Side effects: `source="manual"`; resolves **all** active alerts for the bin;
sets `last_threshold_status="NORMAL"`. The bin's measured fill/status fields are
deliberately **not** changed — they update on the next sensor reading. Unknown
bin → `404`.

Example body and response:

```json
{ "collected_by": "Truck 3 / operator A", "notes": "Morning pickup" }
```

```json
{
  "id": 3, "bin_id": "BIN001", "collected_at": "2026-12-18T11:30:00.000000Z",
  "fill_before_percentage": 16.93, "fill_after_percentage": 0.0,
  "collected_by": "Truck 3 / operator A", "notes": "Morning pickup",
  "source": "manual", "created_at": "2026-12-18T11:30:00.012000Z"
}
```

### Telemetry-detected collections

When a valid reading's filtered fill drops by at least
`COLLECTION_DROP_THRESHOLD_PERCENTAGE` (25 pp) and lands at ≤ 20 %, the
ingestion pipeline inserts a collection with `source="telemetry_detected"`,
`collected_at` = payload timestamp, `fill_before_percentage` = previous fill,
and `fill_after_percentage` = new filtered fill. It is returned by
`GET /api/bins/{bin_id}/collections` exactly like manual records.

---

## Readings

### `GET /api/readings`

Paged reading history, newest `recorded_at` first.

| Query param | Type | Default | Notes |
| --- | --- | --- | --- |
| `bin_id` | string 1–32 | – | Filter to one bin; unknown bin → `404`. |
| `sensor_status` | `SensorStatus` | – | Filter by sensor status. |
| `valid_only` | boolean | `false` | Only `sensor_status=OK` readings with a non-null fill. |
| `from` | datetime with offset | – | Lower bound (inclusive) on `recorded_at`. |
| `to` | datetime with offset | – | Upper bound (inclusive) on `recorded_at`. |
| `page` | integer ≥ 1 | `1` | |
| `page_size` | integer 1–200 | `50` | |

Naive `from`/`to` or `from > to` → `422`. Response: `ReadingPage`
(`items`, `total`, `page`, `page_size`, `pages`).

`ReadingOut` fields: `id`, `bin_id`, `distance_cm` (filtered distance or null
for error events), `raw_distance_cm` (nullable), `fill_percentage` (nullable),
`temperature` (nullable), `humidity` (nullable), `sensor_status`, `status`
(null or `OFFLINE` for error events), `recorded_at` (payload timestamp),
`received_at` (server clock).

Example item:

```json
{
  "id": 150, "bin_id": "BIN001", "distance_cm": 23.95, "raw_distance_cm": 23.95,
  "fill_percentage": 40.12, "temperature": 27.5, "humidity": 55.0,
  "sensor_status": "OK", "status": "NORMAL",
  "recorded_at": "2026-12-18T11:17:05.847613Z",
  "received_at": "2026-12-18T11:17:05.861000Z"
}
```

Error readings have `distance_cm: null`, `fill_percentage: null`,
`status: "OFFLINE"` (or null), a non-OK `sensor_status` (for out-of-range
distances `OUT_OF_RANGE` with `raw_distance_cm` preserved) — they are never
treated as valid fill measurements.

---

## Alerts

### `GET /api/alerts`

Paged alert list, newest `created_at` first.

| Query param | Type | Default | Notes |
| --- | --- | --- | --- |
| `bin_id` | string 1–32 | – | Filter to one bin. |
| `status` | `active` \| `resolved` \| `all` | `all` | `active`: `resolved_at` null; `resolved`: `resolved_at` non-null. |
| `acknowledged` | boolean | – | Filter by acknowledgement flag. |
| `alert_type` | `AlertType` | – | Filter by type. |
| `page` | integer ≥ 1 | `1` | |
| `page_size` | integer 1–200 | `25` | |

Response (`AlertPage`):

```json
{
  "items": [
    {
      "id": 3, "bin_id": "BIN002", "alert_type": "MONITOR",
      "fill_percentage": 68.4,
      "message": "BIN002 reached MONITOR level at 68.40% fill (50-79%). Plan a collection.",
      "acknowledged": false, "acknowledged_at": null, "resolved_at": null,
      "created_at": "2026-12-18T11:16:55.000000Z", "is_active": true
    }
  ],
  "total": 1, "page": 1, "page_size": 25, "pages": 1, "active_count": 1
}
```

`AlertOut` fields: `id`, `bin_id`, `alert_type`, `fill_percentage` (nullable),
`message`, `acknowledged`, `acknowledged_at`, `resolved_at`, `created_at`,
`is_active` (`resolved_at` is null).

### `POST /api/alerts/{alert_id}/acknowledge`

Marks an alert as acknowledged. Idempotent: acknowledging an already
acknowledged alert returns `200` with the existing `acknowledged_at` unchanged.
Unknown id → `404`. Acknowledging does **not** resolve the alert — it remains
active until telemetry shows the bin left the band, a valid reading recovers a
sensor/offline condition, or a collection resets it.

```json
{
  "id": 3, "bin_id": "BIN002", "alert_type": "MONITOR", "fill_percentage": 68.4,
  "message": "BIN002 reached MONITOR level at 68.40% fill (50-79%). Plan a collection.",
  "acknowledged": true, "acknowledged_at": "2026-12-18T11:18:02.000000Z",
  "resolved_at": null, "created_at": "2026-12-18T11:16:55.000000Z", "is_active": true
}
```

### Alert rules summary

- Threshold alerts (`MONITOR`, `ALMOST_FULL`, `CRITICAL`) are created when a
  valid reading enters the band (and missing alerts are re-ensured without
  duplicates while the bin stays in that band). Leaving a band resolves its
  alert, acknowledged or not.
- `SENSOR_ERROR` is created on telemetry reporting a non-OK sensor status;
  `OFFLINE` by the server offline monitor after `BIN_OFFLINE_AFTER_SECONDS`
  without telemetry. Either is resolved by the next valid reading (the offline
  monitor resolves `SENSOR_ERROR` on timeout; sensor-error telemetry resolves
  `OFFLINE`).
- At most one active alert per `(bin_id, alert_type)`.
- Device `/alert` messages are advisory and only create an alert when they
  match server state; device `OFFLINE` alerts are always ignored.

---

## Analytics

### `GET /api/analytics/overview`

```json
{
  "total_bins": 5, "active_bins": 5, "simulated_bins": 5, "hardware_bins": 0,
  "by_status": { "NORMAL": 3, "MONITOR": 2, "ALMOST_FULL": 0, "CRITICAL": 0, "OFFLINE": 0 },
  "average_fill_percentage": 44.68,
  "highest_fill_bin": { "bin_id": "BIN002", "location": "City Library - East Wing", "fill_percentage": 62.0, "status": "MONITOR" },
  "total_readings": 150, "readings_last_24h": 150,
  "active_alerts": 2, "unacknowledged_active_alerts": 2,
  "collections_last_7_days": 0,
  "data_mode": "simulation",
  "last_updated": "2026-12-18T11:17:05.900000Z"
}
```

- `by_status` always contains all five `BinStatus` keys; counts refer to active
  bins (`active_status=true`).
- `average_fill_percentage` and `highest_fill_bin` exclude `OFFLINE` bins and
  bins with null fill; both are `null` when no measured bin exists.
- `active_alerts` counts all active alerts; `unacknowledged_active_alerts` the
  subset with `acknowledged=false`.
- `collections_last_7_days` counts both manual and telemetry-detected records.

### `GET /api/analytics/fill-trends`

| Query param | Type | Default | Notes |
| --- | --- | --- | --- |
| `days` | integer 1–90 | `7` | Look-back window ending at the current server time. |
| `bin_id` | string 1–32 | – | Restrict to one bin; unknown bin → `404`. |

Uses valid fill readings only (non-null fill, OK readings), grouped by UTC date.
Only dates that contain readings appear in the arrays.

```json
{
  "period_days": 7,
  "bin_id": null,
  "generated_at": "2026-12-18T11:30:00.000000Z",
  "daily_trends": [
    { "date": "2026-12-18", "average_fill_percentage": 44.68, "min_fill_percentage": 12.1, "max_fill_percentage": 66.2, "reading_count": 150 }
  ],
  "bin_series": [
    { "bin_id": "BIN001", "location": "Central Market - North Gate", "points": [ { "date": "2026-12-18", "average_fill_percentage": 29.3 } ] }
  ],
  "daily_waste_generation": [
    { "date": "2026-12-18", "estimated_waste_generated_pp": 41.2 }
  ],
  "bin_comparison": [
    { "bin_id": "BIN001", "location": "Central Market - North Gate", "average_fill_percentage": 29.3, "latest_fill_percentage": 40.12, "max_fill_percentage": 40.12, "reading_count": 30, "current_status": "NORMAL" }
  ]
}
```

- `daily_waste_generation[].estimated_waste_generated_pp`: estimated fill added
  per day in percentage points — sum of positive deltas between consecutive
  valid readings of each bin; collection resets (negative deltas) are excluded.
  This is a heuristic estimate from fill percentage, not weighed mass.
- `bin_comparison` covers every active/registered bin in scope, even bins with
  no readings in the window (their statistics are `null` and `reading_count` 0).

### `GET /api/analytics/predictions`

| Query param | Type | Default | Notes |
| --- | --- | --- | --- |
| `window_hours` | integer 1–168 | `24` | Historical window used to estimate fill rate. |
| `bin_id` | string 1–32 | – | Restrict to one bin; unknown bin → `404`. |

```json
{
  "generated_at": "2026-12-18T11:30:00.000000Z",
  "window_hours": 24,
  "method": "robust_linear_regression",
  "methodology": "robust_linear_regression ... (explains the statistical method and that it is not machine learning)",
  "predictions": [
    {
      "bin_id": "BIN002", "location": "City Library - East Wing",
      "current_fill_percentage": 62.0, "fill_rate_pp_per_hour": 1.85,
      "remaining_capacity_percentage": 38.0, "estimated_hours_to_full": 20.54,
      "estimated_full_at": "2026-12-19T07:56:00.000000Z",
      "readings_used": 12, "confidence": "medium", "state": "PREDICTED",
      "reason": null, "is_prediction": true
    }
  ]
}
```

| Field | Notes |
| --- | --- |
| `method` | Always `"robust_linear_regression"`. |
| `methodology` | Human-readable description; explicitly states the estimate is a statistical extrapolation and **not machine learning**. |
| `state` / `reason` | `PREDICTED` / null; `ALREADY_FULL` / `bin_is_full` (current fill 100 %); `INSUFFICIENT_DATA` / `insufficient_historical_data` or `insufficient_time_span`; `NOT_FILLING` / `zero_or_negative_fill_rate`; `NO_DATA` / `no_valid_fill_reading`. |
| `is_prediction` | `true` for `PREDICTED` and `ALREADY_FULL`; `false` for `INSUFFICIENT_DATA`, `NOT_FILLING`, `NO_DATA`. |
| `fill_rate_pp_per_hour` | Percentage points per hour; `null` when not estimable. |
| `remaining_capacity_percentage` | `max(0, 100 - current_fill)` or null when no fill. |
| `estimated_hours_to_full`, `estimated_full_at` | Only for `PREDICTED` (and `0`/`now` for `ALREADY_FULL`); otherwise null. |
| `confidence` | `high` (≥ 10 readings and R² ≥ 0.85), `medium` (≥ 6 readings and R² ≥ 0.50), `low`, or `none`. |
| `readings_used` | Number of readings after reset segmentation and outlier removal. |

Rules: points before the most recent ≥ 20 pp drop are discarded; at least 3
readings spanning ≥ 15 minutes are required; one residual-based MAD outlier
pass is applied when ≥ 5 readings exist; only a positive slope produces a
`PREDICTED` estimate. Bins are listed in `bin_id` order; `predictions` is empty
when no bins are registered.

---

## MQTT interface

The backend subscribes (MQTT 3.1.1, QoS 0 subscription, clean session) to:

| Topic filter | Message topic | Payload schema |
| --- | --- | --- |
| `smartwaste/bin/+/data` | `smartwaste/bin/{bin_id}/data` | `TelemetryPayload` |
| `smartwaste/bin/+/alert` | `smartwaste/bin/{bin_id}/alert` | `AlertPayload` |

Both JSON schemas use `extra="forbid"`: unknown fields are rejected
(`rejected_invalid`). `{bin_id}` must match the payload `bin_id` and
`^[A-Za-z0-9][A-Za-z0-9_-]*$`.

### Telemetry (`/data`)

```json
{
  "bin_id": "BIN001",
  "distance_cm": 14.0,
  "fill_percentage": 65.0,
  "status": "MONITOR",
  "sensor_status": "OK",
  "timestamp": "2026-12-18T11:05:00Z",
  "temperature": 27.5,
  "humidity": 55.0,
  "message_id": "manual-001"
}
```

| Field | Required | Rules |
| --- | --- | --- |
| `bin_id` | yes | Pattern above. |
| `sensor_status` | yes | `SensorStatus`. |
| `timestamp` | yes | Aware ISO-8601. Must be ≤ server time + 300 s (`MAX_CLOCK_SKEW_SECONDS`). |
| `distance_cm` | OK: yes; non-OK: must be null | `0..400`. Validated on the server against `[sensor_min_cm, sensor_max_cm]`. |
| `fill_percentage` | optional on OK (server recomputes); non-OK: must be null | `0..100`; if supplied, must agree with server-calculated fill within 1.0 pp. |
| `status` | optional on OK (server recomputes); non-OK: null or omitted | On OK cannot be `OFFLINE`; if supplied, must equal the band of the server-calculated fill. |
| `temperature` | no | `-50..125`. |
| `humidity` | no | `0..100`. |
| `message_id` | no | `^[A-Za-z0-9._:-]+$`, ≤ 100 chars; used for deduplication. Without it the payload itself is hashed. |

The schema itself does not require `fill_percentage` or `status` for `OK`
readings because the backend recomputes both from `distance_cm` and the bin
geometry. If either is supplied it must agree with the server calculation
(`fill_percentage` within 1.0 pp; `status` equal to the computed band),
otherwise the message is rejected as `rejected_invalid`. The simulator and the
firmware always send both.

Ingestion outcomes (logged in JSON logs and counted in `mqtt.metrics`):
`accepted` (valid or error reading stored as a live event), `historical` (late
reading stored without state/alert changes), `duplicate` (log event
`telemetry_duplicate`), `rejected_invalid` (schema, topic/payload mismatch,
inconsistent fill/status), `rejected_future`, `unknown_bin`,
`invalid_topic`, `processing_error`, plus `device_alert_*` for `/alert`
messages. `received` counts every message handled on the subscribed topics.

### Device alerts (`/alert`)

```json
{
  "bin_id": "BIN002",
  "alert_type": "ALMOST_FULL",
  "fill_percentage": 84.0,
  "message": "BIN002 is almost full at 84.0%",
  "sensor_status": "OK",
  "timestamp": "2026-12-18T11:05:00Z",
  "message_id": "esp32-001-000042"
}
```

| Field | Rules |
| --- | --- |
| `bin_id` | Pattern above, must match topic. |
| `alert_type` | `AlertType`. |
| `fill_percentage` | Threshold types: required 0..100. `OFFLINE`: must be null. `SENSOR_ERROR`: optional/nullable. |
| `message` | 1–500 chars. |
| `sensor_status` | `SensorStatus`, default `OK`; threshold alerts require `OK`. |
| `timestamp` | Aware ISO-8601; future beyond skew → `rejected_future`. |
| `message_id` | Optional; deduplication is by active `(bin_id, alert_type)` plus stored state. |

Reconciliation: `OFFLINE` is always ignored; `SENSOR_ERROR` requires the bin to
be `OFFLINE` with matching non-OK `current_sensor_status`; threshold alerts
require `last_threshold_status`, `current_status` and the alert band to match
with `current_sensor_status=OK`. Matching alerts are created if absent
(`device_alert_created`), deduplicated if already active
(`device_alert_deduplicated`), otherwise ignored (`device_alert_ignored`).

---

## Quick examples (PowerShell)

```powershell
$api = 'http://127.0.0.1:8010'

Invoke-RestMethod "$api/api/health"

# Register a bin
Invoke-RestMethod "$api/api/bins" -Method Post -ContentType 'application/json' -Body (@{
  bin_id = 'BIN006'; location = 'University Gate'; latitude = 12.9352; longitude = 77.6245
  bin_depth_cm = 45.0; is_simulated = $true
} | ConvertTo-Json)

# List CRITICAL bins, paginated active alerts, apply filters
(Invoke-RestMethod "$api/api/bins?status=CRITICAL").items
Invoke-RestMethod "$api/api/alerts?status=active&page=1&page_size=25"
Invoke-RestMethod "$api/api/readings?bin_id=BIN001&valid_only=true&page_size=10"

# Acknowledge an alert
Invoke-RestMethod "$api/api/alerts/1/acknowledge" -Method Post

# Record a manual collection
Invoke-RestMethod "$api/api/bins/BIN001/collections" -Method Post -ContentType 'application/json' -Body '{"collected_by":"Operator A"}'

# Analytics
Invoke-RestMethod "$api/api/analytics/overview"
Invoke-RestMethod "$api/api/analytics/fill-trends?days=7"
Invoke-RestMethod "$api/api/analytics/predictions?window_hours=24&bin_id=BIN001"
```
