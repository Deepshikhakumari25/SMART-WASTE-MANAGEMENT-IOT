"""Static checks for the Wokwi ESP32 + HC-SR04 project.

These validate the project files, the circuit structure and the documented MQTT
wire format against the backend schemas. They do NOT prove that the sketch
compiles or runs in Wokwi - no toolchain was available (see
firmware/wokwi/README.md).
"""

from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WOKWI = ROOT / "firmware" / "wokwi"
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.mqtt.topics import parse_topic  # noqa: E402
from app.schemas.telemetry import AlertPayload, TelemetryPayload  # noqa: E402

# Pin names documented/verified in Wokwi examples for these parts.
ESP32_PINS = {
    "5V", "3V3", "GND.1", "GND.2", "GND.3", "5", "18", "TX", "RX",
    "VN", "D2", "D4", "D21", "D22", "D23", "TX0", "RX0",
}
PART_PINS = {
    "board-esp32-devkit-c-v4": ESP32_PINS,
    "wokwi-hc-sr04": {"VCC", "TRIG", "ECHO", "GND"},
    "wokwi-resistor": {"1", "2"},
}


def load_diagram() -> dict:
    return json.loads((WOKWI / "diagram.json").read_text(encoding="utf-8"))


class TestDiagram:
    def test_is_valid_wokwi_json(self):
        diagram = load_diagram()
        assert diagram["version"] == 1
        assert diagram["editor"] == "wokwi"
        ids = [part["id"] for part in diagram["parts"]]
        assert len(ids) == len(set(ids))

    def test_contains_esp32_and_hc_sr04(self):
        parts = {part["id"]: part for part in load_diagram()["parts"]}
        assert parts["esp"]["type"] == "board-esp32-devkit-c-v4"
        assert parts["ultrasonic1"]["type"] == "wokwi-hc-sr04"
        assert parts["ultrasonic1"]["attrs"]["distance"] == "35"

    def test_required_connections_include_the_voltage_divider(self):
        pairs = {frozenset((conn[0], conn[1])) for conn in load_diagram()["connections"]}
        for expected in (
            frozenset(("ultrasonic1:VCC", "esp:5V")),
            frozenset(("ultrasonic1:GND", "esp:GND.1")),
            frozenset(("ultrasonic1:TRIG", "esp:5")),
            frozenset(("ultrasonic1:ECHO", "r1:1")),
            frozenset(("r1:2", "esp:18")),
            frozenset(("r1:2", "r2:1")),
            frozenset(("r2:2", "esp:GND.2")),
        ):
            assert expected in pairs, expected
        # ECHO must not be wired straight into the ESP32 (5 V logic).
        assert frozenset(("ultrasonic1:ECHO", "esp:18")) not in pairs

    def test_resistor_values_form_a_3v3_divider(self):
        parts = {part["id"]: part for part in load_diagram()["parts"]}
        assert parts["r1"]["attrs"]["value"] == "1000"
        assert parts["r2"]["attrs"]["value"] == "2000"

    def test_all_referenced_parts_and_pins_exist(self):
        diagram = load_diagram()
        parts = {part["id"]: part for part in diagram["parts"]}
        for connection in diagram["connections"]:
            assert len(connection) == 4
            for endpoint in connection[:2]:
                part_id, pin = endpoint.split(":", 1)
                if part_id == "$serialMonitor":
                    assert pin in {"RX", "TX"}, endpoint
                    continue
                assert part_id in parts, endpoint
                allowed = PART_PINS.get(parts[part_id]["type"])
                assert allowed is not None, endpoint
                assert pin in allowed, endpoint


class TestProjectConfig:
    def test_wokwi_toml_points_at_platformio_outputs(self):
        data = tomllib.loads((WOKWI / "wokwi.toml").read_text(encoding="utf-8"))
        assert data["wokwi"]["version"] == 1
        assert data["wokwi"]["firmware"].endswith(".bin")
        assert data["wokwi"]["elf"].endswith(".elf")

    def test_platformio_targets_esp32_with_required_libraries(self):
        content = (WOKWI / "platformio.ini").read_text(encoding="utf-8")
        assert "board = esp32dev" in content
        assert "framework = arduino" in content
        assert "PubSubClient" in content and "ArduinoJson" in content

    def test_libraries_listed_for_the_online_editor(self):
        libraries = (WOKWI / "libraries.txt").read_text(encoding="utf-8").split()
        assert "PubSubClient" in libraries and "ArduinoJson" in libraries


SAMPLE_TELEMETRY = {
    "bin_id": "BINWOKWI1",
    "distance_cm": 18.5,
    "fill_percentage": 53.75,
    "status": "MONITOR",
    "sensor_status": "OK",
    "timestamp": "2026-12-18T12:00:00Z",
    "message_id": "wokwi-BINWOKWI1-1",
}
SAMPLE_ERROR = {
    "bin_id": "BINWOKWI1",
    "distance_cm": None,
    "fill_percentage": None,
    "status": "OFFLINE",
    "sensor_status": "NO_ECHO",
    "timestamp": "2026-12-18T12:00:00Z",
    "message_id": "wokwi-BINWOKWI1-2",
}
SAMPLE_ALERT = {
    "bin_id": "BINWOKWI1",
    "alert_type": "MONITOR",
    "fill_percentage": 53.75,
    "message": "BINWOKWI1 reached MONITOR level at 53.75% fill",
    "sensor_status": "OK",
    "timestamp": "2026-12-18T12:00:00Z",
    "message_id": "wokwi-alert-BINWOKWI1-1",
}


class TestWireFormatCompatibility:
    def test_telemetry_payload_is_accepted(self):
        payload = TelemetryPayload.model_validate(SAMPLE_TELEMETRY)
        assert payload.sensor_status.value == "OK"
        assert payload.fill_percentage == 53.75

    def test_sensor_error_payload_is_accepted(self):
        payload = TelemetryPayload.model_validate(SAMPLE_ERROR)
        assert payload.distance_cm is None
        assert payload.fill_percentage is None

    def test_out_of_range_error_payload_is_accepted(self):
        payload = TelemetryPayload.model_validate({**SAMPLE_ERROR, "sensor_status": "OUT_OF_RANGE"})
        assert payload.sensor_status.value == "OUT_OF_RANGE"

    def test_alert_payload_is_accepted(self):
        assert AlertPayload.model_validate(SAMPLE_ALERT).alert_type.value == "MONITOR"

    def test_topics_match_the_backend_parser(self):
        data = parse_topic("smartwaste/bin/BINWOKWI1/data")
        alert = parse_topic("smartwaste/bin/BINWOKWI1/alert")
        assert data is not None and data.bin_id == "BINWOKWI1" and data.kind == "data"
        assert alert is not None and alert.kind == "alert"


class TestOnlinePackage:
    """The online-editor mirror must stay identical to the PlatformIO sources."""

    def test_sketch_mirrors_the_platformio_entry_point(self):
        online = (WOKWI / "online" / "sketch.ino").read_text(encoding="utf-8")
        platformio = (WOKWI / "src" / "main.cpp").read_text(encoding="utf-8")
        assert online == platformio

    def test_diagram_is_mirrored(self):
        online = json.loads((WOKWI / "online" / "diagram.json").read_text(encoding="utf-8"))
        assert online == load_diagram()

    def test_libraries_are_mirrored(self):
        online = (WOKWI / "online" / "libraries.txt").read_text(encoding="utf-8").split()
        assert online == (WOKWI / "libraries.txt").read_text(encoding="utf-8").split()

    def test_online_project_has_an_arduino_entry_point(self):
        sketch = (WOKWI / "online" / "sketch.ino").read_text(encoding="utf-8")
        assert "void setup()" in sketch and "void loop()" in sketch
        assert (WOKWI / "online" / "README.md").is_file()


class TestSketchSource:
    @pytest.fixture(scope="class")
    @classmethod
    def source(cls) -> str:
        return (WOKWI / "src" / "main.cpp").read_text(encoding="utf-8")

    def test_uses_the_wokwi_network_without_private_credentials(self, source):
        assert '"Wokwi-GUEST"' in source
        assert '#define WIFI_PASSWORD ""' in source
        assert '#define MQTT_PASSWORD ""' in source

    def test_preserves_the_topic_structure(self, source):
        assert '"smartwaste/bin"' in source
        assert '"%s/%s/data"' in source
        assert '"%s/%s/alert"' in source

    def test_uses_the_shared_formula_and_bands(self, source):
        assert "(BIN_DEPTH_CM - distanceCm) / BIN_DEPTH_CM" in source
        for name in ("FILL_MONITOR", "FILL_ALMOST_FULL", "FILL_CRITICAL"):
            assert name in source

    def test_applies_median_filtering(self, source):
        assert "readMedianDistanceCm" in source
        assert "HC_SR04_SAMPLE_COUNT" in source

    def test_payload_fields_match_the_validated_samples(self, source):
        for field in (
            "bin_id", "distance_cm", "fill_percentage", "status",
            "sensor_status", "timestamp", "message_id",
        ):
            assert f'doc["{field}"]' in source, field
        for field in ("alert_type", "message"):
            assert f'doc["{field}"]' in source, field

    def test_config_header_is_optional(self, source):
        assert '__has_include("config.h")' in source

    def test_geometry_check_is_a_cpp_static_assert(self, source):
        # Regression: a float macro inside `#if` fails to compile in Wokwi
        # ("floating constant in preprocessor expression").
        assert "#if BIN_DEPTH_CM" not in source
        assert "static_assert(BIN_DEPTH_CM > 0.0f" in source
