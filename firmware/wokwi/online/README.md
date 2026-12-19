# Wokwi Online Import Package

Everything needed to paste the Smart Waste node into a new online Wokwi ESP32
project: **https://wokwi.com/projects/new/esp32**

> **Not executed here.** The online simulation has not been run in this
> environment (no Wokwi session or CLI). These are the exact files and steps;
> `sketch.ino` is byte-identical to `../src/main.cpp` (enforced by
> `tests/simulator/test_wokwi_project.py`).

## Package contents

| File | Source | Purpose |
| --- | --- | --- |
| `sketch.ino` | `../src/main.cpp` | Firmware entry point for the online editor. |
| `diagram.json` | `../diagram.json` | Circuit: ESP32 DevKit C V4, HC-SR04, 1k/2k ECHO divider. |
| `libraries.txt` | `../libraries.txt` | `PubSubClient`, `ArduinoJson`. |

## Entry point and libraries

- **Online entry point:** `sketch.ino` (Wokwi's Arduino build compiles `.ino`
  files in the project root). It contains `setup()` and `loop()`.
- **PlatformIO entry point:** `../src/main.cpp` (same code, built by PlatformIO).
- **Libraries:** `PubSubClient` 2.8.x and `ArduinoJson` **7.x** (`JsonDocument`
  is a 7.x API; a 6.x library will not compile). Wokwi's Library Manager
  installs the latest by default - select 7.x if prompted.

## Compatibility: online Wokwi vs PlatformIO

| Aspect | Wokwi online | PlatformIO project |
| --- | --- | --- |
| Entry point | `sketch.ino` | `src/main.cpp` |
| Libraries | `libraries.txt` / Library Manager | `lib_deps` in `platformio.ini` |
| Optional config | `config.h` at the project root | `include/config.h` |
| Board | `board-esp32-devkit-c-v4` from `diagram.json` | `board = esp32dev` |
| Build | Wokwi cloud compiler | Local toolchain |
| `wokwi.toml` | Not used | Used by the VS Code extension / CLI |

The firmware is identical in both, and the `#if __has_include("config.h")`
guard finds the header in either location. GPIO 5 (TRIG) and 18 (ECHO) are the
same on both boards.

## Import steps (https://wokwi.com/projects/new/esp32)

1. Open the URL. A default ESP32 project opens with `sketch.ino`,
   `diagram.json` and a library tab.
2. Open `sketch.ino`, select everything and replace it with the contents of
   `sketch.ino` from this folder.
3. Open `diagram.json`, select everything and replace it with this folder's
   `diagram.json`.
4. Open the Library Manager / `libraries.txt` and add `PubSubClient` and
   `ArduinoJson` (7.x).
5. Optional: use the `+` button in the file list to create `config.h` from
   `../include/config.example.h` if you need to change the bin ID, broker or
   geometry. Without it the sketch uses safe Wokwi defaults.
6. Press the green **Run** button and open the serial monitor (115200 baud).
7. Save with your Wokwi account if you want a shareable project URL
   (sign-in may be required to save, but not to run).

## Changing the HC-SR04 distance

- In the simulator, click the **HC-SR04** part to adjust its `distance`
  attribute, or edit `"distance": "35"` in `diagram.json` and restart.
- The sketch converts distance to fill with the backend formula
  (`bin_depth_cm = 40`): 35 cm → 12.5 %, 20 cm → 50 %, 10 cm → 75 %,
  4 cm → 90 %, 50 cm → `OUT_OF_RANGE` error, no echo → `NO_ECHO` error.
- Invalid readings are published with `distance_cm: null`,
  `fill_percentage: null`, `status: "OFFLINE"` and are never treated as a full
  bin.

## Verifying serial output and MQTT

Serial monitor (115200), expected sequence:

```
Smart Waste - Wokwi ESP32 + HC-SR04 virtual node
bin=BIN001 depth=40.0cm range=2.0-45.0cm
mqtt=broker.hivemq.com:1883 topic=smartwaste/bin/BIN001/{data,alert}
[wifi] connecting to Wokwi-GUEST
[time] NTP sync requested
[wifi] ... / [mqtt] connected to broker.hivemq.com:1883
[telemetry] published smartwaste/bin/BIN001/data fill=...
```

MQTT checks:
- The serial `[mqtt] connected` line means the broker connection works
  (the free public gateway can reach the internet).
- Watch the public topic from your machine (same broker):
  `docker exec smartwaste-mosquitto mosquitto_sub -h broker.hivemq.com -t 'smartwaste/bin/+/data' -v -W 20`
- To feed the local dashboard: register the bin in the backend, run
  `simulator/wokwi_mqtt_bridge.py --allow-bin <BIN_ID>`, then the bridge relays
  validated messages to local Mosquitto and the backend.
- `[time] NTP not synchronized yet; telemetry paused` means no internet time
  sync - wait, or check the gateway connection.

## Must be configured manually

- **ArduinoJson 7.x** in the Wokwi Library Manager if the default is older.
- **A unique `BIN_ID`** when using the public broker (create `config.h`), plus
  registering that bin in the backend.
- **The local bridge** (`simulator/wokwi_mqtt_bridge.py --allow-bin ...`) for
  the local backend - Wokwi's free gateway cannot reach localhost.
- **Wokwi account** if you want to save/share the project.
- With Wokwi's paid Private IoT Gateway (instead of the bridge), set
  `MQTT_BROKER_HOST` to `host.wokwi.internal` in `config.h`.
- No Wi-Fi credentials are needed: Wokwi's virtual network is `Wokwi-GUEST`.

## Not claimed

The simulation has **not** been run here. Compilation in Wokwi, the sensor
reading changes and live MQTT delivery remain to be confirmed manually in the
online editor. This package only guarantees the files are complete, valid and
consistent with the PlatformIO project.
