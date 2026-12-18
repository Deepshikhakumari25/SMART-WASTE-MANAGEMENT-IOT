# ESP32 + HC-SR04 Bin Level Node (Firmware)

PlatformIO (Arduino framework) reference firmware for the physical sensor node
in the Smart Waste Management & Bin Level Detection System.

> **Validation status: NOT compiled, NOT flashed, NOT hardware-validated.**
> No PlatformIO/Arduino toolchain and no ESP32 or HC-SR04 hardware were
> available in the development environment. The source was reviewed statically
> against the backend wire schemas and sensor formulas only. Treat it as a
> bench-ready starting point: build it with PlatformIO and validate every item
> in the checklist below on real hardware before relying on it.

## Files

| File | Purpose |
| --- | --- |
| `platformio.ini` | Board (`esp32dev`), framework and library dependencies. |
| `include/config.example.h` | Template configuration (Wi-Fi, MQTT, bin identity, geometry, pins). |
| `include/config.h` | Your local configuration — **gitignored, never commit it**. |
| `src/main.cpp` | Firmware: HC-SR04 sampling, median filter, fill calculation, Wi-Fi/NTP/MQTT, telemetry + advisory alerts, LEDs/buzzer. |
| `include/config.h` missing | The build intentionally fails with `#error` until you copy the example. |

## How it matches the rest of the system

```
HC-SR04 echo pulse
  -> distance_cm = (echo_us * 0.0343) / 2          (5-sample median, 60 ms apart)
  -> reject distance outside [SENSOR_MIN_CM, SENSOR_MAX_CM] as OUT_OF_RANGE
  -> fill_percentage = ((BIN_DEPTH_CM - distance_cm) / BIN_DEPTH_CM) * 100, clamped 0..100
  -> status = NORMAL <50, MONITOR <80, ALMOST_FULL <90, CRITICAL >=90
  -> MQTT JSON to smartwaste/bin/{BIN_ID}/data   (every PUBLISH_INTERVAL_MS, default 5 s)
  -> optional advisory alert to smartwaste/bin/{BIN_ID}/alert
```

- The formulas, thresholds, topic pattern and JSON field names mirror
  `backend/app/utils/sensor.py`, `backend/app/utils/classification.py`,
  `backend/app/mqtt/topics.py` and `backend/app/schemas/telemetry.py`.
- The telemetry schema is strict (`extra="forbid"`), so the firmware only sends
  documented fields: `bin_id`, `distance_cm`, `fill_percentage`, `status`,
  `sensor_status`, `timestamp`, optional `temperature`/`humidity`, and
  `message_id`.
- Valid readings send `sensor_status: "OK"` with numeric distance/fill.
  Sensor faults (`NO_ECHO`, `OUT_OF_RANGE`) send `distance_cm: null`,
  `fill_percentage: null`, `status: "OFFLINE"` and the matching non-OK
  `sensor_status` — an invalid echo can never be interpreted as a full bin.
- Timestamps are ISO-8601 UTC from NTP (`YYYY-MM-DDTHH:MM:SSZ`). The firmware
  waits for a plausible clock before publishing; otherwise telemetry is paused
  and the red LED blinks.
- Device alerts on `/alert` are **advisory**. The backend raises/resolves its
  own alerts from telemetry; it ignores device alerts that disagree with its
  state and always ignores device `OFFLINE` alerts. The device therefore sends
  band alerts (`MONITOR`, `ALMOST_FULL`, `CRITICAL`) on entering a band and a
  single `SENSOR_ERROR` alert per fault episode.
- The device does **not** register itself. Register the bin first with
  `POST /api/bins` (or use the dashboard). `BIN_ID`, `BIN_DEPTH_CM`,
  `SENSOR_MIN_CM` and `SENSOR_MAX_CM` must match the registered bin record.

## Suggested wiring (ESP32 DevKit v1 / `esp32dev`)

| HC-SR04 / part | ESP32 pin | Notes |
| --- | --- | --- |
| VCC | 5V (`VIN`) | HC-SR04 needs 5 V; do not power from 3.3 V if you need its full range. |
| GND | GND | Common ground with ESP32. |
| TRIG | GPIO 5 | Trigger input; 3.3 V logic usually works. |
| ECHO | GPIO 18 via voltage divider | **HC-SR04 ECHO outputs 5 V.** Use a divider (e.g. 1 kΩ series + 2 kΩ to GND) so the ESP32 pin never sees 5 V. |
| DHT22 DATA (optional) | GPIO 4 | `ENABLE_DHT 1`; 10 kΩ pull-up to 3.3 V; power from 3.3 V. |
| Green LED | GPIO 25 | Through ~220 Ω resistor to GND. |
| Yellow LED | GPIO 26 | Through ~220 Ω resistor to GND. |
| Red LED | GPIO 27 | Through ~220 Ω resistor to GND. |
| Buzzer (passive/active module) | GPIO 14 | Active-high module; use a transistor driver for higher-current buzzers. |

All pin assignments, the LED/buzzer active level and the optional DHT are
configurable in `include/config.h` (see `include/config.example.h`).

Mount the HC-SR04 on the inside of the bin lid facing down toward the waste
surface. `BIN_DEPTH_CM` is the distance from the sensor face to the bin floor
when empty; keep `SENSOR_MAX_CM` slightly above `BIN_DEPTH_CM` (the backend
default is `min(400, depth + 5)`). The backend rejects readings outside the
registered `[sensor_min_cm, sensor_max_cm]` as `OUT_OF_RANGE` sensor errors
and stores them as error events.

## Build and flash (with PlatformIO installed)

```powershell
cd firmware\esp32
copy include\config.example.h include\config.h
# edit include\config.h: WIFI_SSID/PASSWORD, MQTT_BROKER_HOST, BIN_ID, geometry, pins

pio run                 # compile
pio run -t upload       # flash over USB
pio device monitor      # 115200 baud serial log
```

PlatformIO installs the libraries declared in `platformio.ini` (PubSubClient,
ArduinoJson 7, Adafruit DHT sensor library + Unified Sensor). The default
`esp32dev` target assumes a classic ESP32 DevKit; adjust `board` in
`platformio.ini` for your module.

> These commands were **not executed** in this repository (PlatformIO was not
> installed). If `pio` is unavailable, install PlatformIO Core first
> (`pip install platformio` or the VS Code extension).

## Network requirements

- The ESP32 needs a **2.4 GHz** Wi-Fi network.
- Mosquitto from `docker-compose.yml` binds to host `127.0.0.1:1883` with
  anonymous access, so a device on the LAN cannot reach it directly. For a
  physical device:
  1. Configure Mosquitto with authentication (and TLS for anything beyond a
     trusted test bench) as described in
     `infrastructure/mosquitto/README.md`.
  2. Expose an authenticated listener on a LAN interface where the device can
     reach it and set `MQTT_BROKER_HOST` / `MQTT_PORT` (and `MQTT_USERNAME` /
     `MQTT_PASSWORD`) in `include/config.h`.
  3. Keep the broker's anonymous mode disabled.
- The firmware currently uses plain `WiFiClient` (no TLS). Do not send
  credentials over an untrusted network.

## Bench validation checklist (required before claiming hardware support)

1. **Compile & flash** with the installed PlatformIO toolchain; fix any
   library/board-specific issues and record the `pio run` output.
2. **Serial log**: confirm `[boot]` prints `bin_id`, depth and sensor range,
   Wi-Fi connects, `[mqtt] connected`, and `[time] NTP sync requested` reaches
   a valid UTC timestamp.
3. **Distance accuracy**: with a flat target at known distances (e.g. 5, 10,
   20, 30, 40 cm), compare the published `distance_cm` and the serial log
   against a tape measure. Record error statistics in
   `docs/testing/sensor_validation.md`.
4. **Fill formula**: verify `fill_percentage` matches
   `((BIN_DEPTH_CM - distance_cm) / BIN_DEPTH_CM) * 100` in the backend's
   stored reading and that `status` matches the band thresholds.
5. **Out-of-range / no echo**: cover the sensor or point it at open space;
   confirm `OUT_OF_RANGE` / `NO_ECHO` readings appear as error events with
   null distance/fill, a `SENSOR_ERROR` alert is raised, and the bin is not
   treated as full.
6. **Alerts**: fill past 50 %, 80 % and 90 %; confirm alerts appear once per
   band in the dashboard and resolve when the level drops back.
7. **Offline detection**: power off the node; after
   `BIN_OFFLINE_AFTER_SECONDS` (default 30 s) the backend marks it OFFLINE
   and raises an OFFLINE alert; power on and confirm recovery.
8. **Telemetry period**: measure publish cadence against
   `PUBLISH_INTERVAL_MS` and confirm it stays comfortably below the 30 s
   offline timeout.
9. **Indicators**: confirm LED/buzzer patterns for NORMAL, MONITOR,
   ALMOST_FULL, CRITICAL and offline/fault.
10. **Optional DHT**: confirm temperature/humidity are accepted by the
    backend (ranges −50..125 °C and 0..100 %) and omitted when the sensor is
    absent or disabled.

## Status summary

| Area | Status |
| --- | --- |
| Telemetry JSON fields / MQTT topics | Statically checked against backend schemas and tests; **not sent from real hardware**. |
| Sensor formula / thresholds | Same formula and bands are covered by backend unit tests; **not measured on a physical HC-SR04**. |
| Compilation with PlatformIO | **Not run** (toolchain unavailable). |
| Flashing / Wi-Fi / NTP / MQTT on device | **Not run** (no hardware or LAN broker exposure). |
| Bench accuracy / power / enclosure | **Not performed**. |

See `docs/testing/sensor_validation.md` for the sensor test evidence that
*was* collected (software formula validation and simulated scenarios) and the
hardware validation items that remain open.
