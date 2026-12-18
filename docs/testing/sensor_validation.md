# Sensor Validation

> **Status: software validation only.** No HC-SR04 sensor, ESP32 board or
> firmware toolchain was available while building this project, so no physical
> measurement was taken. The firmware was not compiled, flashed or run on a
> device. This document records what *was* validated in software and exactly
> what remains to be measured on hardware. Do not read any number below as a
> real-world sensor accuracy claim.

## 1. Sensor math under test

The HC-SR04 echo pulse width is converted to distance with the speed of sound,
and distance to fill percentage with the registered bin geometry
(`backend/app/utils/sensor.py`, mirrored by the simulator and firmware):

```
distance_cm      = echo_time_us × 0.0343 / 2
fill_percentage  = clamp(((bin_depth_cm - distance_cm) / bin_depth_cm) × 100, 0, 100)
```

- A distance outside `[sensor_min_cm, sensor_max_cm]` raises `OutOfRangeError`;
  it is **never** converted into a fill level. `sensor_max_cm` defaults to the
  bin depth in the utility and to `min(400, bin_depth_cm + 5)` for a bin
  registered without it.
- Invalid echo times (zero, negative, non-finite, absurdly large) raise
  `InvalidEchoError`.
- The result is rounded to two decimals; a 5-sample rolling median
  (`SENSOR_MEDIAN_WINDOW=5`) suppresses single-sample spikes before the value is
  used for state, alerts and collections.

Worked examples (arithmetic, not measurements):

| Bin depth | Distance | Fill |
| --- | --- | --- |
| 30 cm | 10 cm | 66.67 % |
| 40 cm | 23.95 cm | 40.12 % |
| 40 cm | 45 cm | 0 % (clamped from −12.5 %) |
| 40 cm | 2 cm | 95 % |
| 40 cm | 0.5 cm | rejected (`OUT_OF_RANGE`, below 2 cm) |

## 2. What was validated in software

| Behaviour | Evidence | Result |
| --- | --- | --- |
| Echo time → distance formula, documented example, invalid echo rejection, upper pulse limit | `backend/tests/unit/test_sensor.py` (56 cases) | passed |
| Fill formula, clamping 0–100, out-of-range rejection, invalid depth/range configuration, distance→fill pipeline | `backend/tests/unit/test_sensor.py` | passed |
| Median filter: odd/even windows, latest-samples window, spike suppression, invalid input | `backend/tests/unit/test_sensor.py` | passed |
| Band classification at every boundary (0/49.99/50/79.99/80/89.99/90/100), fractional lower-bound-inclusive behaviour, invalid fill rejection | `backend/tests/unit/test_classification.py` (30 cases) | passed |
| MQTT payload rules: non-OK sensor statuses require null distance/fill; non-finite numbers rejected; derived fields may be omitted for OK readings | `backend/tests/unit/test_telemetry_validation.py` (49 cases) | passed |
| Server-side range check: out-of-range distance stored as an error event with `raw_distance_cm` preserved and null distance/fill | `backend/tests/integration/test_ingestion.py`; live `offline_sensor` scenario | passed |
| Invalid echo can never be shown as a full bin: sensor errors create `SENSOR_ERROR`, never threshold alerts; bin becomes OFFLINE with cleared fill on error telemetry | unit alert tests, system test `test_sensor_error_range_fault_and_recovery`, `offline_sensor` scenario | passed |
| Recovery after a sensor fault (next valid reading resolves `SENSOR_ERROR`/`OFFLINE`, filter window reset) | same tests/scenario | passed |
| Simulator-generated samples conform to the same wire schema (including distance/fill/status consistency) | `tests/simulator/test_simulator.py` | passed |
| No-echo / out-of-range messages from a device are stored as error events and never raise fill-based alerts | ingestion + live MQTT tests | passed |

The firmware's own measurement code performs the same steps (median of up to
5 valid echoes, range check, same formula) and was reviewed statically, but
that is not evidence of on-device correctness.

## 3. Not validated (requires hardware)

| Item | Why it matters |
| --- | --- |
| Actual distance accuracy across 5–40 cm+ | Speed-of-sound assumptions, transducer tolerance and target material cause real errors; the formula is idealized. |
| Dead zone near the sensor | Readings below `sensor_min_cm` (default 2 cm) are rejected; the true dead zone of an HC-SR04 is usually larger (~2–3 cm+). |
| Noise, multipath, soft/tilted waste surfaces | The 5-sample median helps, but real bins can return erratic echoes. |
| Temperature effect on sound speed | ~0.6 % per 10 °C; no temperature compensation is applied. |
| Mounting geometry | `BIN_DEPTH_CM` must equal the sensor-face-to-floor distance; tilt biases every reading. |
| Power stability, Wi-Fi/NTP/MQTT behaviour on the ESP32 | Firmware not flashed; no radio or broker traffic from a device was exercised. |
| Enclosure, condensation, dust | Can degrade or block the acoustic path over time. |

The complete wiring, mounting, build and bench checklist is in
[`../hardware/hardware_guide.md`](../hardware/hardware_guide.md) §10.

## 4. Bench validation procedure (to be executed)

Fill in the table with real measurements once hardware is available; use the
same registered bin geometry the device is configured with (e.g. depth 40 cm,
sensor range 2–45 cm) and compare the serial/published distance with a tape
measure at a flat target.

| Target distance (tape) | Device `distance_cm` (median of N) | Error (cm) | Backend fill | Band |
| --- | --- | --- | --- | --- |
| 5 cm | _pending_ | | | |
| 10 cm | _pending_ | | | |
| 15 cm | _pending_ | | | |
| 20 cm | _pending_ | | | |
| 30 cm | _pending_ | | | |
| 40 cm | _pending_ | | | |

Acceptance suggestion (to be decided with real data): |error| ≤ 1 cm across the
usable range, no reading interpreted as full when the target is far, and the
out-of-range/no-echo path producing error events with null fill. Additionally
record: noise at each distance, effect of a soft target (cardboard/plastic bag),
and recovery time after blocking the sensor.

## 5. Summary

- **Simulation-level sensor path:** validated by 351 backend tests (56
  sensor-math cases among them), the simulator suite and live scenarios.
- **Physical sensor:** unvalidated. No accuracy claim is made; all sample data
  (`data/sample_historical_readings.csv`, scenarios) is synthetic and labelled
  as simulated.
