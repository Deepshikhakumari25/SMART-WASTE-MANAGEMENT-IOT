# Wokwi ESP32 + HC-SR04 Virtual Hardware Node

A [Wokwi](https://wokwi.com/) simulation of the Smart Waste bin-level node: an
ESP32 DevKit reading an HC-SR04 ultrasonic sensor and publishing the same MQTT
wire format as the Python simulator and the physical firmware.

> **Status: executed in the Wokwi online simulator on 2026-12-19.** The sketch
> compiled and ran (ESP32 DevKit C V4 + HC-SR04), the sensor distance sweep,
> the error paths, MQTT publication and the full chain into the backend and
> dashboard were verified (see the verification table below). This validates
> firmware logic in a simulator - it is **not** physical hardware validation.

## The three simulation levels

| Level | What it is | Credentials |
| --- | --- | --- |
| A. Python software simulation | `simulator/bin_simulator.py` publishes MQTT telemetry for five bins; fully tested in this repo. | None |
| B. Wokwi virtual hardware | This folder: ESP32 + HC-SR04 circuit in Wokwi, real firmware logic, Wi-Fi via `Wokwi-GUEST`. | None (virtual network) |
| C. Physical ESP32 hardware | `firmware/esp32/` on a real board and sensor. | Wi-Fi/MQTT secrets in gitignored `config.h` |

Level B exercises the firmware logic and the MQTT path in a browser simulator;
it does not validate real sensor accuracy, power, enclosure or wiring. Level C
remains pending.

## Files

| File | Purpose |
| --- | --- |
| `diagram.json` | Wokwi circuit: ESP32 DevKit C V4, HC-SR04 and the 1k/2k ECHO divider. |
| `wokwi.toml` | Wokwi for VS Code / CLI configuration (firmware binary paths). |
| `platformio.ini` | Build configuration (ESP32 Arduino, PubSubClient, ArduinoJson). |
| `libraries.txt` | Libraries for the online Wokwi editor. |
| `include/config.example.h` | Optional overrides; copy to `include/config.h` (gitignored). |
| `src/main.cpp` | The sketch: sampling, median filter, fill calculation, MQTT telemetry and band alerts. |
| `online/` | Ready-to-paste package for the online editor ([`online/README.md`](online/README.md)). |

## Circuit and GPIO mapping

| HC-SR04 / part | ESP32 DevKit | Notes |
| --- | --- | --- |
| VCC | `5V` | The HC-SR04 needs 5 V. |
| GND | `GND` | Common ground. |
| TRIG | `GPIO 5` | 3.3 V trigger is accepted by the sensor. |
| ECHO | `GPIO 18` **through the divider** | ECHO is a 5 V output; the ESP32 is not 5 V tolerant. |
| R1 = 1 kΩ | ECHO → GPIO 18 node | |
| R2 = 2 kΩ | GPIO 18 node → GND | |

Voltage divider: `5 V × 2 kΩ / (1 kΩ + 2 kΩ) ≈ 3.33 V` on GPIO 18.

```
HC-SR04 ECHO ──[ 1 kΩ ]──┬── ESP32 GPIO 18
                         │
                      [ 2 kΩ ]
                         │
                        GND
```

The Wokwi HC-SR04 does not damage the virtual ESP32, but the divider is included
so the virtual circuit matches the required real wiring.

## Running in Wokwi

### Online editor (wokwi.com)

The ready-to-paste files are in [`online/`](online/README.md); the steps below
are the short version.

1. Create a new **ESP32** project.
2. Replace `diagram.json` with this folder's file.
3. Add `sketch.ino` from `src/main.cpp` (or paste its contents) and a
   `libraries.txt` with the two library names.
4. Optionally add `include/config.h` from `config.example.h` to override
   settings.
5. Click **Run** and open the serial monitor (115200 baud).

> The online editor compiles `sketch.ino`; `platformio.ini`/`wokwi.toml` are used
> by the VS Code workflow instead. Keeping the same `main.cpp` in both places is
> a manual step (no toolchain was available here to verify either build).

### VS Code (Wokwi extension + PlatformIO)

```powershell
cd firmware\wokwi
pio run                      # build firmware.bin / firmware.elf
# then: F1 -> "Wokwi: Start Simulator"
```

`wokwi.toml` points Wokwi at `.pio/build/esp32dev/firmware.{bin,elf}`.

### Changing the simulated distance

Select the HC-SR04 in the simulation and change the **distance** attribute
(initial value `35` cm in `diagram.json`), or edit `"distance"` in
`diagram.json`. The reading updates on the next sample; the fill percentage
follows `fill = ((40 − distance) / 40) × 100`, so e.g. 35 cm ≈ 12.5 % and
10 cm ≈ 75 %.

## MQTT architecture

The sketch publishes the existing topics:

- `smartwaste/bin/{BIN_ID}/data` - telemetry (`TelemetryPayload`)
- `smartwaste/bin/{BIN_ID}/alert` - advisory band alert (`AlertPayload`)

### Free path (public gateway + public broker + local bridge)

Wokwi's free public gateway provides outbound internet access but **cannot
reach this computer**, and the local Mosquitto broker is deliberately bound to
`127.0.0.1`. The safe, free integration is:

```
Wokwi ESP32 ──► public MQTT broker (e.g. broker.hivemq.com)
                        │
              simulator/wokwi_mqtt_bridge.py
                        │
                        ▼
              local Mosquitto (127.0.0.1:1883) ──► FastAPI backend
```

1. Keep the sketch defaults (`MQTT_BROKER_HOST "broker.hivemq.com"`, port 1883,
   no credentials). Use a unique `BIN_ID` (e.g. `BINWOKWI1`) in `config.h` and
   register it in the backend, because a public broker is shared.
2. Register the bin (dashboard as ADMIN, or `POST /api/bins`).
3. Start the bridge locally:
   ```powershell
   backend\.venv\Scripts\python.exe simulator\wokwi_mqtt_bridge.py
   ```
4. Run the simulation. The bridge relays only `smartwaste/bin/{bin_id}/{data|alert}`
   topics to your local broker; the backend then ingests them normally.

The public broker is unencrypted, shared and monitored by Wokwi; publish only
simulated demo data there. `broker.hivemq.com` is a public test broker with no
availability guarantee.

### Paid path (Private IoT Gateway)

Wokwi's Private IoT Gateway runs on your computer and allows local access
(a paid Wokwi feature). Then set in `config.h`:

```c
#define MQTT_BROKER_HOST "host.wokwi.internal"
#define MQTT_PORT 1883
```

and no bridge is needed. The gateway only forwards to local services; the
broker stays loopback-bound.

> There is no public Wokwi gateway that can reach your localhost, and no TLS is
> configured in either path.

## Firmware behaviour

- Wi-Fi `Wokwi-GUEST` (open virtual network, channel 6) with non-blocking reconnects.
- HC-SR04 sampling: up to 5 valid echoes (60 ms apart), median filter.
- Invalid echo → `NO_ECHO`; distance outside `[SENSOR_MIN_CM, SENSOR_MAX_CM]` →
  `OUT_OF_RANGE`. Both publish `distance_cm: null`, `fill_percentage: null`,
  `status: "OFFLINE"` - never a false "full" bin.
- Fill uses the backend formula and is clamped to 0–100; bands match the backend
  (NORMAL < 50, MONITOR < 80, ALMOST_FULL < 90, CRITICAL ≥ 90).
- NTP timestamp (`UTC`, `YYYY-MM-DDTHH:MM:SSZ`); telemetry is paused until the
  clock is valid, as in the physical firmware.
- Publishes every 5 s with a unique `message_id` (`wokwi-{bin}-{n}`), plus an
  advisory alert when entering a threshold band.
- No private credentials are hardcoded; `config.h` is optional and gitignored.

## Verification status

Executed in the online Wokwi simulator (Microsoft Edge automation) with the ESP32
DevKit C V4, HC-SR04 and the 1k/2k divider:

| Check | Result |
| --- | --- |
| Firmware compiles | **Verified in Wokwi** (ESP32 Arduino) after fixing one compile error: a float macro used in `#if BIN_DEPTH_CM` was replaced by `static_assert`. |
| Runs in Wokwi | **Verified**: `Wokwi-GUEST` Wi-Fi, NTP time, MQTT to `broker.hivemq.com:1883`, telemetry every 5 s. |
| Diagram structure/pins | Validated by `tests/simulator/test_wokwi_project.py` and accepted/rendered by Wokwi. |
| Payload matches backend schema | Validated by tests and accepted by the running backend. |
| Distance changes the reading | **Verified** by changing the HC-SR04 `distance` attribute (table below). |
| MQTT delivery to the backend | **Verified** end to end: Wokwi → public broker → `simulator/wokwi_mqtt_bridge.py` → local Mosquitto → isolated backend → dashboard. |

### Measured distance sweep (Wokwi HC-SR04)

| Configured distance | Serial fill | Band |
| --- | --- | --- |
| 35 cm | 11.72 % | NORMAL |
| 20 cm | 49.68 % | NORMAL (just under the 50 % boundary; the sensor read ~20.1 cm) |
| 18 cm | 54.68 % | MONITOR |
| 8 cm | 79.98 % | MONITOR (just under the 80 % boundary) |
| 7 cm | 82.33 % | ALMOST_FULL |
| 3 cm | 92.68 % | CRITICAL |
| 50 cm | `OUT_OF_RANGE` error event (null distance/fill) |
| 600 cm | `NO_ECHO` error event (null distance/fill) |

The Wokwi HC-SR04 reports roughly 0.1-0.3 cm more than the configured distance,
which explains the two boundary results. Invalid readings were published as
error events and never as a full bin.

### Full-chain result

With `BIN_ID=BINWOKWICHAIN` at 18 cm: the backend stored the Wokwi reading
(fill 54.68 %, status MONITOR, sensor OK, 3 readings), raised a MONITOR alert,
and the dashboard showed “54.7 % full” / “Monitor”. Screenshots:
`docs/screenshots/wokwi/wokwi-simulation.png` and
`docs/screenshots/wokwi/wokwi-dashboard.png`.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Wi-Fi never connects | SSID must be exactly `Wokwi-GUEST`, password empty. |
| MQTT never connects | Broker reachable from Wokwi (public) or gateway running (private); check the serial `[mqtt]` lines. |
| `[time] NTP not synchronized yet` | Wokwi needs internet access for NTP; wait or check the gateway. |
| Backend logs `unknown_bin` | Register the same `BIN_ID` in the backend first. |
| Backend logs `rejected_future` | Clock skew > 300 s; check NTP. |
| Nothing reaches the backend | Is the bridge running, and is the backend subscribed to the local broker? |
