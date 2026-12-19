# Simulator & Historical Data Generator

This folder contains the **simulation layer** of the Smart Waste Management &
Bin Level Detection System. All data produced here is **simulated** and is
labelled as such in the dashboard (`Simulation mode` badge).

| File | Purpose |
| --- | --- |
| `bin_simulator.py` | Replays a declarative scenario: registers five bins via `POST /api/bins`, converts fill levels into HC-SR04-style distances, validates each message with the backend's shared Pydantic schema and publishes MQTT telemetry/alerts in real time. |
| `scenarios/*.json` | Six reproducible demonstration scenarios (normal operation, critical bins, collection & reset, Wi-Fi/MQTT disconnection, sensor faults/offline, rapid filling). |
| `generate_history.py` | Generates deterministic 72-hour sawtooth fill histories for the five demo bins, writes a CSV sample and (optionally) publishes them through MQTT newest-first so the analytics endpoints have data. |
| `../data/sample_historical_readings.csv` | Generated sample CSV (725 simulated readings) from the default history run. |
| `../tests/simulator/test_simulator.py` | 63 pytest tests for scenario parsing, payload generation, MQTT publishing, registration and the history generator. |

## How the simulator fits into the system

```
bin_simulator.py / generate_history.py
        │  POST /api/bins (registration)
        ▼
FastAPI backend  ◄──── MQTT (Mosquitto :1883) ──── simulator publisher
   │                      smartwaste/bin/{bin_id}/data
   │                      smartwaste/bin/{bin_id}/alert
   ▼
PostgreSQL  ◄──── React dashboard (HTTP polling)
```

The simulator uses the **same validation code as the backend**:

- `app.mqtt.topics` for topic names (`smartwaste/bin/{bin_id}/data` and
  `smartwaste/bin/{bin_id}/alert`).
- `app.schemas.telemetry.TelemetryPayload` / `AlertPayload` for the wire format.
- `app.utils.sensor.calculate_fill_percentage` and
  `app.utils.classification.classify_fill` for fill/status values.

### Telemetry wire format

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
  "message_id": "sim-...-000123"
}
```

Sensor-error samples set `sensor_status` to `NO_ECHO`, `TIMEOUT` or `ERROR`,
`distance_cm: null`, `fill_percentage: null` and `status: "OFFLINE"`.
Device alerts on the `/alert` topic are **advisory only**; the backend creates,
deduplicates or ignores them against its own state (for example, `OFFLINE`
alerts from devices are always ignored because the server owns offline
detection).

## Prerequisites

1. PostgreSQL and Mosquitto running from the repository root:
   ```powershell
   docker compose up -d
   ```
2. The backend running on `http://127.0.0.1:8010` (see the root `README.md`;
   the default in `.env.example` is port 8000, but `.env` can override it):
   ```powershell
   cd backend
   .\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8010
   ```
3. Backend Python dependencies installed in `backend\.venv` (the simulator
   imports backend modules and uses `paho-mqtt`, `python-dotenv` and `pydantic`).

The simulator reads the root `.env` if present (`API_BASE_URL`,
`MQTT_BROKER_HOST`, `MQTT_PORT`); `--api-url`, `--broker-host` and
`--broker-port` override those values.

## Running a scenario

Run from the repository root with the backend virtual environment:

```powershell
backend\.venv\Scripts\python.exe simulator\bin_simulator.py --list
backend\.venv\Scripts\python.exe simulator\bin_simulator.py normal_operation
```

`--list` shows the observed durations:

| Scenario | Duration | Bins | What it demonstrates |
| --- | --- | --- | --- |
| `normal_operation` | 60 s | 5 | Gradual city-wide filling (all NORMAL at start, two bins cross into MONITOR). No critical alerts. |
| `critical_bin` | 40 s | 5 | Overflow risk: BIN001 already CRITICAL and climbing to ~95 %, BIN002 ALMOST_FULL, BIN003 CRITICAL, BIN004 NORMAL, BIN005 MONITOR. |
| `collection_and_reset` | 60 s | 5 | BIN001 and BIN002 fill past ALMOST_FULL/CRITICAL (~87–94 %) and are emptied to single digits; the backend detects the drop, records a `telemetry_detected` collection and resolves the fill alerts. |
| `mqtt_disconnection` | 60 s | 5 | Publisher simulates a lost connection: telemetry is dropped between 18 s and 30 s (a 12 s gap), then reconnects. The gap stays below the 30 s offline timeout, so bins remain online. |
| `offline_sensor` | 60 s | 5 | Injects `NO_ECHO`, `TIMEOUT` and `ERROR` sensor faults plus recovery, and makes BIN002 / BIN005 silent long enough for the backend offline monitor to mark them OFFLINE and raise OFFLINE alerts; BIN003 has a shorter silent gap and recovers. |
| `rapid_filling` | 45 s | 5 | Busy period: bins rise quickly through MONITOR, ALMOST_FULL and CRITICAL within 45 s. |

All scenarios use the five demo bins `BIN001`–`BIN005` at their configured
locations in Bengaluru (Central Market, City Library, Riverside Park, Metro
Station, Tech Park). A scenario path to a custom JSON file is also accepted.

### Scenario JSON structure

Each scenario contains `name`, `description`, `default_interval_seconds` and a
`bins` list. Each bin defines `bin_id`, `location`, `latitude`, `longitude`,
`installation_date`, `bin_depth_cm`, `sensor_min_cm`, `sensor_max_cm`,
`noise_cm`, optional `temperature` / `humidity`, and a list of `phases`.
Phases are sequential; each has `duration_seconds`, either a fixed
`fill_percentage` (with optional `end_fill_percentage` for a linear ramp) or a
`sensor_status` fault (`NO_ECHO`, `TIMEOUT`, `ERROR`), and optionally
`silent: true` to omit publishing for that phase.

### CLI reference

| Option | Default | Description |
| --- | --- | --- |
| `scenario` | – | Scenario name under `simulator/scenarios` or path to a scenario JSON file. |
| `--list` | – | List available scenarios and exit. |
| `--api-url` | `API_BASE_URL` from `.env`, else `http://localhost:8000` | Backend base URL used for bin registration. |
| `--broker-host` | `MQTT_BROKER_HOST` or `localhost` | MQTT broker host. |
| `--broker-port` | `MQTT_PORT` or `1883` | MQTT broker port. |
| `--client-id` | random per run | MQTT client id. |
| `--skip-registration` | off | Do not call `POST /api/bins` before publishing (bins must already exist). |
| `--duration SECONDS` | full scenario | Stop after this many seconds. |
| `--loop` | off | Repeat the scenario until interrupted. |
| `--seed N` | random | Seed for reproducible sensor noise. |
| `--no-device-alerts` | off | Do not publish to the `/alert` topic. |
| `--quiet` | off | Only log warnings/errors and the final summary. |

Bins are registered through `POST /api/bins` before publishing. If the bin
already exists (`409`), the simulator checks the stored depth and continues
with the existing bin (`already_registered`). Each run ends with a summary
such as:

```
Done: telemetry_published=150 alerts_published=0 dropped_disconnected=0 publish_failures=0 iterations=1
Per-bin telemetry: {"BIN001": 30, "BIN002": 30, "BIN003": 30, "BIN004": 30, "BIN005": 30}
```

## Historical data generator

`generate_history.py` writes deterministic sawtooth fill curves (default 72
hours at 30-minute intervals, 725 readings across 5 bins) to a CSV and
publishes the same readings newest-first over MQTT so each bin's newest point
becomes its current state while older points are stored verbatim as historical
telemetry (no alert noise, no median-filter effects).

```powershell
# CSV only (no backend or broker contact)
backend\.venv\Scripts\python.exe simulator\generate_history.py --no-publish

# Publish through MQTT to a running backend (default 72 h, 30-minute interval, seed 42)
backend\.venv\Scripts\python.exe simulator\generate_history.py --hours 72
```

| Option | Default | Description |
| --- | --- | --- |
| `--hours` | `72` | History window in hours. |
| `--interval-minutes` | `30` | Minutes between generated readings. |
| `--seed` | `42` | Seed for reproducible data. |
| `--api-url` | `API_BASE_URL` / `http://localhost:8000` | Backend base URL for bin registration. |
| `--broker-host` / `--broker-port` | `localhost` / `1883` | MQTT broker location. |
| `--csv-out` | `data/sample_historical_readings.csv` | CSV output path. |
| `--no-publish` | off | Only generate the CSV; do not contact backend or broker. |
| `--skip-registration` | off | Do not call `POST /api/bins`. |
| `--publish-delay` | `0.01` | Delay between MQTT publishes in seconds. |
| `--scenario-file` | `normal_operation` | Scenario whose bin definitions (IDs, locations, geometry) are used. |

The generated CSV has columns: `bin_id, location, timestamp, distance_cm,
fill_percentage, status, sensor_status, temperature, humidity, message_id,
source` (`source` is `simulated_history`).

> Historical analytics (daily trends, waste-generation estimates, robust
> linear-regression predictions) need history. Run the history generator before
> exploring the Analytics page if the database only contains live simulator
> samples.

## Tests

From the repository root:

```powershell
backend\.venv\Scripts\python.exe -m pytest tests\simulator -q -p no:cacheprovider
```

Last recorded result: **104 passed** (see `docs/testing/test_results.md`).

## Notes and limitations

- The simulator is a software publisher only. It does **not** exercise the
  ESP32 firmware, HC-SR04 hardware or Wi-Fi radio; it proves the MQTT → backend
  → database → API flow with the same wire format the firmware is designed to
  emit.
- Scenarios are timing-based. Small timing jitter from the scheduler or a busy
  machine can shift sampled fill values by a fraction of a percent.
- Device alerts published by the simulator are intentionally advisory. The
  backend creates and resolves alerts from telemetry and ignores device alerts
  that disagree with its server-side state.
- In-memory median-filter windows are kept per `bin_id` inside the backend
  process. When resetting the database while the backend stays running, restart
  the backend as well so windows from a previous run are not reused for the
  same bin IDs.
