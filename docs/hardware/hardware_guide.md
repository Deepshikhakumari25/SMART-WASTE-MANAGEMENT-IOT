# Hardware Guide — ESP32 + HC-SR04 Bin Level Node

> **Validation status:** The firmware in `firmware/esp32/` was **not compiled,
> flashed or tested on hardware** while building this project. No PlatformIO /
> Arduino toolchain, ESP32 board or HC-SR04 sensor was available. The firmware,
> wiring and procedures below are a statically reviewed reference; complete the
> bench validation in Section 10 and record real measurements before claiming
> hardware support. Software-side behaviour (formula, bands, ingestion, alerts)
> is covered by automated tests and simulation (see
> [`docs/testing/sensor_validation.md`](../testing/sensor_validation.md)).

## Simulation levels

| Level | What it is | Status |
| --- | --- | --- |
| A. Python software simulation | `simulator/bin_simulator.py` + history generator, five bins, six scenarios. | Implemented and tested. |
| B. Wokwi virtual hardware | ESP32 DevKit + HC-SR04 circuit with the real firmware logic on Wokwi's virtual Wi-Fi. | Compiled and run in the Wokwi online simulator (2026-12-19); not physical hardware. |
| C. Physical ESP32 hardware | `firmware/esp32/` on a real board and sensor. | **Pending** - no hardware/toolchain was available. |

Wokwi validates firmware logic and wiring, not sensor accuracy, power,
enclosure or real-world behaviour. Only level C can validate those.

## Wokwi virtual hardware simulation (Level B)

Project folder: [`firmware/wokwi/`](../firmware/wokwi/README.md) (diagram.json,
PlatformIO project, sketch, Wokwi config).

- **Circuit:** ESP32 DevKit C V4, HC-SR04, 1 kΩ/2 kΩ ECHO divider.
- **GPIO mapping:** HC-SR04 VCC → `5V`, GND → `GND`, TRIG → `GPIO5`,
  ECHO → divider → `GPIO18` (5 V → ≈3.33 V; the ESP32 is not 5 V tolerant).
- **Sketch behaviour:** up to five HC-SR04 samples with a median filter, the
  backend fill formula (clamped 0–100), the same bands, NTP timestamps, the same
  MQTT topics/payloads (`smartwaste/bin/{bin_id}/data` and `/alert`), reconnects,
  and `NO_ECHO`/`OUT_OF_RANGE` error events with null measurements.
- **Network:** `Wokwi-GUEST` (open virtual network). The free public gateway
  reaches the internet but **not** this computer; local broker access needs
  Wokwi's paid Private IoT Gateway (then `host.wokwi.internal`). The free
  alternative is a public broker plus `simulator/wokwi_mqtt_bridge.py`, which
  relays only `smartwaste/bin/...` topics to the local broker - the local broker
  is never exposed.
- **Verified here:** compilation and execution in the Wokwi online simulator,
  the distance sweep across all four bands, `OUT_OF_RANGE`/`NO_ECHO` error
  events, MQTT publication and the chain into the isolated backend and
  dashboard (see `firmware/wokwi/README.md`). Physical hardware remains
  unverified.

## 1. How the node measures a bin

1. The ESP32 triggers the HC-SR04 for a short 10 µs pulse and measures the echo
   pulse width (`pulseIn`, timeout 30 ms ≈ > 5 m round trip).
2. Distance to the waste surface: `distance_cm = echo_us × 0.0343 / 2`
   (speed of sound ≈ 343 m/s at room temperature).
3. The firmware collects up to **5 valid echoes**, triggering 60 ms apart and
   making at most 10 attempts to skip failed echoes, then uses the **median**
   of the valid samples (the mean of the two middle values when the count is
   even). If no valid echo is received, it reports a `NO_ECHO` error event with
   `distance_cm: null`, `fill_percentage: null` and `status: "OFFLINE"`.
4. A median distance outside `[SENSOR_MIN_CM, SENSOR_MAX_CM]` is reported as an
   `OUT_OF_RANGE` error event with `distance_cm: null`, `fill_percentage: null`
   and `status: "OFFLINE"`. An invalid echo is **never** turned into a fill
   level.
5. Fill level (identical to the backend formula in
   `backend/app/utils/sensor.py`):

   ```
   fill_percentage = clamp(((BIN_DEPTH_CM - distance_cm) / BIN_DEPTH_CM) * 100, 0, 100)
   ```

6. Band (identical to `backend/app/utils/classification.py`):
   `NORMAL` < 50, `MONITOR` 50–<80, `ALMOST_FULL` 80–<90, `CRITICAL` ≥ 90 %.
7. Telemetry is published every `PUBLISH_INTERVAL_MS` (default 5000 ms) to
   `smartwaste/bin/{BIN_ID}/data`; advisory band/sensor alerts go to
   `smartwaste/bin/{BIN_ID}/alert` (Section 8).

The backend recomputes fill and band from the published `distance_cm` using the
registered bin geometry and rejects payloads whose `fill_percentage` or
`status` disagree.

## 2. Bill of materials

| Item | Notes |
| --- | --- |
| ESP32 DevKit (classic ESP32, `esp32dev`) | 2.4 GHz Wi-Fi required; adjust `board` in `platformio.ini` for other modules. |
| HC-SR04 ultrasonic sensor | 5 V supply; TRIG and ECHO. |
| Resistors 1 kΩ + 2 kΩ | ECHO voltage divider (5 V → ≈3.3 V). |
| 3 LEDs (green, yellow, red) + 3 × ~220 Ω resistors | Status indication. |
| Buzzer module (active-high input; active buzzer or transistor-driven) | Optional but in default config. |
| DHT22 (or DHT11/DHT21) + 10 kΩ pull-up | Optional temperature/humidity (`ENABLE_DHT 1`). |
| 5 V power supply / USB cable | Size for ESP32 peaks + sensor + buzzer. |
| Enclosure, cable glands, mounting bracket | Keep the sensor face perpendicular to the waste surface. |

## 3. Wiring

Default pin assignment (`include/config.example.h`):

| HC-SR04 / part | ESP32 pin | Notes |
| --- | --- | --- |
| VCC | 5V (`VIN`/`5V`) | HC-SR04 needs 5 V. |
| GND | GND | Common ground. |
| TRIG | GPIO 5 | 3.3 V logic output is normally accepted. |
| ECHO | GPIO 18 **through divider** | HC-SR04 ECHO outputs 5 V; ESP32 GPIOs are 3.3 V only. |
| DHT data (optional) | GPIO 4 | 10 kΩ pull-up to 3.3 V; power from 3.3 V. |
| Green LED | GPIO 25 → ~220 Ω → LED → GND | |
| Yellow LED | GPIO 26 → ~220 Ω → LED → GND | |
| Red LED | GPIO 27 → ~220 Ω → LED → GND | |
| Buzzer input | GPIO 14 | Active-high; use a transistor driver for a higher-current buzzer. |

```
HC-SR04 ECHO ──[ 1 kΩ ]──┬── ESP32 GPIO 18
                         │
                      [ 2 kΩ ]
                         │
                        GND
   Vout = 5 V × 2 kΩ / (1 kΩ + 2 kΩ) ≈ 3.33 V
```

If your LEDs/buzzer are active-low, set `LED_ON_LEVEL` / `BUZZER_ON_LEVEL` to
`LOW` in `include/config.h`.

## 4. Mounting and geometry

- Mount the HC-SR04 inside the lid facing vertically down at the waste surface.
- `BIN_DEPTH_CM` is the distance from the **sensor face** to the bin floor when
  the bin is empty — measure it physically in the final enclosure. A wrong depth
  scales every fill reading.
- Keep `SENSOR_MIN_CM` (default 2.0 cm) at/above the sensor's real dead zone so
  near-full readings don't become blind spots or false echoes.
- Set `SENSOR_MAX_CM` to the same value as the bin's registered `sensor_max_cm`
  in the backend. The backend default when `sensor_max_cm` is omitted is
  `min(400, bin_depth_cm + 5)`. Readings outside `[min, max]` are stored as
  `OUT_OF_RANGE` errors. For a 40 cm bin the defaults are 2 cm and 45 cm.
- Keep the transducer face free of condensation, dust and cobwebs; use a
  recessed bezel or mesh if needed without blocking the acoustic cone.
- Sound speed varies with temperature (~0.6 % per 10 °C). For typical
  municipal accuracy this is acceptable; enable the DHT and/or add temperature
  compensation only after bench measurement shows it is needed.
- The sensor measures a small area of the surface; bulky items piled at the
  sides or a tilted surface can bias the reading. Mount near the centre line.

## 5. Configuration (`include/config.h`)

`include/config.example.h` is the tracked template. Copy it to
`include/config.h` (gitignored — never commit real credentials or site
settings) and edit:

| Group | Macros | Notes |
| --- | --- | --- |
| Wi-Fi | `WIFI_SSID`, `WIFI_PASSWORD`, `WIFI_CONNECT_TIMEOUT_MS` | 2.4 GHz network only. |
| MQTT | `MQTT_BROKER_HOST`, `MQTT_PORT`, `MQTT_CLIENT_ID`, `MQTT_USERNAME`, `MQTT_PASSWORD`, `MQTT_TOPIC_PREFIX` | Host must be reachable from the ESP32's LAN. Leave username/password blank only for the anonymous local broker. |
| Identity | `BIN_ID`, `BIN_DEPTH_CM`, `SENSOR_MIN_CM`, `SENSOR_MAX_CM` | Must match the backend bin record. |
| Sensor | `HC_SR04_TRIG_PIN`, `HC_SR04_ECHO_PIN`, `HC_SR04_SAMPLE_DELAY_MS`, `HC_SR04_SAMPLE_COUNT`, `HC_SR04_ECHO_TIMEOUT_US` | |
| Indicators | `STATUS_LED_GREEN_PIN`, `STATUS_LED_YELLOW_PIN`, `STATUS_LED_RED_PIN`, `BUZZER_PIN`, `LED_ON_LEVEL`, `BUZZER_ON_LEVEL` | |
| Environment | `ENABLE_DHT`, `DHT_PIN`, `DHT_TYPE` | Optional; omit fields when disabled or read fails. |
| Timing | `PUBLISH_INTERVAL_MS`, `DEVICE_ALERTS_ENABLED` | Keep publish period comfortably below the backend's `BIN_OFFLINE_AFTER_SECONDS` (default 30 s). |
| Time | `NTP_SERVER_1`, `NTP_SERVER_2` | NTP is required: telemetry is paused until the clock is valid UTC. |

The build fails with `#error` if `include/config.h` is missing, and `config.h`
is gitignored.

## 6. Register the bin first

The node does not register itself and the backend does not auto-create bins.
Register the bin via the dashboard's **All Bins → Register a bin** form or:

```powershell
$body = @{
  bin_id        = 'BIN101'
  location      = 'Central Market - North Gate'
  latitude      = 12.9716
  longitude     = 77.5946
  bin_depth_cm  = 40.0
  sensor_min_cm = 2.0
  sensor_max_cm = 45.0
  is_simulated  = $false
} | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8010/api/bins' -Method Post -ContentType 'application/json' -Body $body
```

Use `is_simulated = $false` for a physical node so the dashboard reports
`Hardware data` / `Mixed data mode` rather than labelling it simulated. The
`BIN_ID` in `include/config.h` is the unique key; using the hardware node's
bin ID with a different depth only applies via a fresh registration (there is
no update endpoint in this version).

### Broker reachability for a physical node

The `docker compose` Mosquitto service publishes only `127.0.0.1:1883` and
allows anonymous access for local development, so an ESP32 on the LAN cannot
reach it as-is. Before connecting hardware:

1. Configure Mosquitto authentication (and TLS for untrusted networks) as
   described in `infrastructure/mosquitto/README.md`.
2. Publish an authenticated listener on an interface reachable from the device
   (e.g. LAN IP port 1883 or 8883) and restrict access by firewall to the
   device subnet.
3. Set `MQTT_BROKER_HOST`, `MQTT_PORT` and credentials in `include/config.h`.

The firmware currently uses plain `WiFiClient` (no TLS). Do not send
credentials over an untrusted network; adding `WiFiClientSecure` is required
for TLS and was not part of the tested work.

## 7. Build and flash

Requires [PlatformIO Core](https://platformio.org/) (`pio`) or the VS Code
PlatformIO extension. **These commands were not executed in this repository.**

```powershell
cd firmware\esp32
copy include\config.example.h include\config.h
notepad include\config.h          # edit Wi-Fi, broker, identity, geometry
pio run                           # compile
pio run -t upload                 # flash over USB
pio device monitor -b 115200      # serial log
```

`platformio.ini` targets `esp32dev` with the Arduino framework and declares
`PubSubClient`, `ArduinoJson 7`, `Adafruit DHT sensor library` and
`Adafruit Unified Sensor`.

Expected serial lines once flashed: boot banner with `bin_id`, depth and sensor
range; Wi-Fi connection status; `[time] NTP sync` messages; MQTT connect; then
`[telemetry] published ...` every 5 s (message format may differ slightly; check
`src/main.cpp`).

## 8. Indicator patterns

From `updateIndicators()` in `src/main.cpp` (`INDICATOR_BLINK_MS = 300`,
`BUZZER_BLINK_MS = 250`):

| State | Green | Yellow | Red | Buzzer |
| --- | --- | --- | --- | --- |
| `NORMAL` | solid on | off | off | off |
| `MONITOR` | off | solid on | off | off |
| `ALMOST_FULL` | off | slow blink | off | slow blink |
| `CRITICAL` | off | off | slow blink | slow blink |
| Offline / sensor error / no Wi-Fi / no MQTT / clock not synced | off | off | slow blink | off |

## 9. Publishing behaviour and alerts

- Telemetry topic: `smartwaste/bin/{BIN_ID}/data`; payload fields: `bin_id`,
  `distance_cm`, `fill_percentage`, `status`, `sensor_status`, `timestamp`
  (UTC ISO-8601 `YYYY-MM-DDTHH:MM:SSZ`), optional `temperature`/`humidity`, and
  `message_id` (`esp32-<chip-id>-<sequence>`). See
  [`docs/api/api_reference.md`](../api/api_reference.md#mqtt-interface).
- NTP: timestamps come from the ESP32 system clock synchronized via NTP. If
  the clock is not valid the firmware pauses telemetry rather than publishing
  1970 timestamps (which the backend would store as historical).
- Advisory alerts: on entering a threshold band (`MONITOR`, `ALMOST_FULL`,
  `CRITICAL`) and on a sensor fault episode (`SENSOR_ERROR`), the node
  optionally publishes to the `/alert` topic. The backend's own state machine
  is authoritative; it ignores device `OFFLINE` alerts and any alert that
  disagrees with server state, so these messages are best-effort only.
- Reconnect: the firmware re-establishes Wi-Fi and MQTT in `loop()`; telemetry
  missed while disconnected is dropped (no local buffering).

## 10. Bench validation checklist (to be completed with real hardware)

Record actual measurements in
[`docs/testing/sensor_validation.md`](../testing/sensor_validation.md); none of
these have been performed yet.

| # | Check | How to verify |
| --- | --- | --- |
| 1 | Firmware compiles | `pio run` with your installed toolchain/board; resolve library or board issues. |
| 2 | Flash + serial boot | `pio run -t upload`, `pio device monitor`; confirm identity banner, Wi-Fi, NTP, MQTT connected. |
| 3 | Distance accuracy | Flat target at measured distances 5, 10, 15, 20, 30, 40 cm; compare serial/published `distance_cm` with tape; compute error statistics. |
| 4 | Fill formula | Confirm backend stored `fill_percentage` equals `((depth − distance)/depth)×100` within rounding and `status` matches bands. |
| 5 | Out-of-range / no echo | Point at open space / cover sensor; confirm `OUT_OF_RANGE` or `NO_ECHO` error events (null fill), `SENSOR_ERROR` alert, bin not shown as full. |
| 6 | Threshold alerts | Fill through 50 %, 80 %, 90 %; confirm one alert per band in dashboard and resolution after emptying. |
| 7 | Offline detection | Power off the node; after ~30 s confirm `OFFLINE` status and alert; power on and confirm recovery. |
| 8 | Cadence | Measure publish interval vs `PUBLISH_INTERVAL_MS`; ensure well below offline timeout. |
| 9 | Indicators | Verify LEDs/buzzer per Section 8. |
| 10 | Optional DHT | Confirm temperature/humidity appear in readings and stay within −50..125 °C / 0..100 %; confirm omitted when disabled. |
| 11 | Collection behaviour | Empty the bin; confirm a ≥ 25 pp drop triggers a `telemetry_detected` collection record and resolves alerts. |
| 12 | Power / enclosure | Measure supply stability during Wi-Fi transmit + buzzer; check sensor face cleanliness and condensation. |

## 11. Troubleshooting

| Symptom | Likely cause / action |
| --- | --- |
| Serial `[time] NTP not synchronized yet; telemetry paused`, red LED blinking | No NTP reachability (UDP 123 blocked) or Wi-Fi/DNS down; fix network or NTP servers. |
| Wi-Fi never connects | ESP32 only supports 2.4 GHz; check SSID/password and signal strength. |
| MQTT never connects | Broker not reachable on LAN (compose binds 127.0.0.1), credentials mismatch, or client ID collision (two nodes sharing a client ID disconnect each other). |
| Backend logs `telemetry_unknown_bin` | Bin not registered (`POST /api/bins`) or `BIN_ID` typo. |
| Backend logs `telemetry_rejected_future` | Device clock ahead by more than `MAX_CLOCK_SKEW_SECONDS`; check NTP. |
| Backend logs `telemetry_distance_out_of_range` | Distance outside `[sensor_min_cm, sensor_max_cm]` of the registered bin; align geometry or sensor range. |
| Readings frequently `OUT_OF_RANGE` near empty/full bin | Depth/sensor range mismatch or target too close (dead zone). |
| Fill level systematically offset | `BIN_DEPTH_CM` does not match physical sensor-to-floor distance, or mounting is tilted. |
| Bin marked OFFLINE while powered | Wi-Fi/MQTT drop for > 30 s, NTP invalid, or publish interval ≥ offline timeout. |
| Device alerts not visible | Expected when they disagree with server state; device `OFFLINE` alerts are always ignored. Use telemetry to drive alerts. |
