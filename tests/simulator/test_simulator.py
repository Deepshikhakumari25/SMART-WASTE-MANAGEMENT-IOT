"""Unit tests for the declarative bin simulator and the history generator."""

from __future__ import annotations

import csv
import json
import sys
import threading
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT_DIR = Path(__file__).resolve().parents[2]
SIMULATOR_DIR = ROOT_DIR / "simulator"
BACKEND_DIR = ROOT_DIR / "backend"
for entry in (str(SIMULATOR_DIR), str(BACKEND_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import bin_simulator as sim  # noqa: E402
import generate_history as history  # noqa: E402
from app.schemas.telemetry import AlertPayload, TelemetryPayload  # noqa: E402
from app.utils.classification import BinStatus, SensorStatus, classify_fill  # noqa: E402

EXPECTED_SCENARIOS = {
    "normal_operation",
    "rapid_filling",
    "critical_bin",
    "offline_sensor",
    "mqtt_disconnection",
    "collection_and_reset",
}
EXPECTED_BINS = ["BIN001", "BIN002", "BIN003", "BIN004", "BIN005"]


def load_all_scenarios() -> dict[str, sim.Scenario]:
    return {name: sim.load_scenario(name) for name in sorted(EXPECTED_SCENARIOS)}


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(seconds, 0.001)


class FakePublisher:
    def __init__(self) -> None:
        self.connected = True
        self.published: list[tuple[str, str]] = []
        self.connect_calls = 0
        self.disconnect_calls = 0

    def publish(self, topic: str, payload: str, *, qos: int = 1, timeout: float = 5.0) -> bool:
        if not self.connected:
            return False
        self.published.append((topic, payload))
        return True

    def disconnect(self) -> None:
        self.disconnect_calls += 1
        self.connected = False

    def connect(self, *, timeout: float = 8.0) -> None:
        self.connect_calls += 1
        self.connected = True


class TestScenarioFiles:
    def test_exactly_the_six_required_scenarios_exist(self):
        listed = {name for name, _ in sim.list_scenarios()}
        assert listed == EXPECTED_SCENARIOS
        assert all("INVALID" not in description for _, description in sim.list_scenarios())

    @pytest.mark.parametrize("name", sorted(EXPECTED_SCENARIOS))
    def test_scenario_defines_bin001_to_bin005_with_bounded_duration(self, name):
        scenario = sim.load_scenario(name)
        assert scenario.name == name
        assert scenario.description
        assert [bin_def.bin_id for bin_def in scenario.bins] == EXPECTED_BINS
        assert 20 <= scenario.total_duration_seconds <= 90
        for bin_def in scenario.bins:
            assert bin_def.is_simulated is True
            assert -90 <= bin_def.latitude <= 90
            assert -180 <= bin_def.longitude <= 180
            assert bin_def.location
            # Phases must tile the bin's timeline contiguously.
            cursor = 0.0
            for phase in bin_def.phases:
                assert phase.start_seconds == pytest.approx(cursor)
                assert phase.end_seconds > phase.start_seconds
                assert phase.interval_seconds > 0
                assert phase.end_fill is None or phase.end_fill <= 100
                cursor = phase.end_seconds

    def test_bin_geometry_and_locations_are_identical_across_scenarios(self):
        scenarios = load_all_scenarios()
        reference = {
            bin_def.bin_id: (
                bin_def.location,
                bin_def.latitude,
                bin_def.longitude,
                bin_def.bin_depth_cm,
                bin_def.sensor_min_cm,
                bin_def.sensor_max_cm,
            )
            for bin_def in scenarios["normal_operation"].bins
        }
        for name, scenario in scenarios.items():
            for bin_def in scenario.bins:
                assert reference[bin_def.bin_id] == (
                    bin_def.location,
                    bin_def.latitude,
                    bin_def.longitude,
                    bin_def.bin_depth_cm,
                    bin_def.sensor_min_cm,
                    bin_def.sensor_max_cm,
                ), f"{name}/{bin_def.bin_id} geometry differs from normal_operation"

    def test_every_generated_sample_matches_the_mqtt_wire_schema(self):
        for name, scenario in load_all_scenarios().items():
            for bin_def in scenario.bins:
                band = None
                for phase in bin_def.phases:
                    for index in range(phase.sample_count):
                        sample = sim.build_telemetry_sample(
                            bin_def,
                            phase,
                            index,
                            timestamp=datetime(2026, 12, 17, 12, 0, tzinfo=UTC),
                            message_id=f"{name}-{bin_def.bin_id}-{phase.index}-{index}",
                            previous_band=band,
                        )
                        validated = TelemetryPayload.model_validate(sample.telemetry)
                        assert sample.telemetry_topic == f"smartwaste/bin/{bin_def.bin_id}/data"
                        if validated.sensor_status == SensorStatus.OK:
                            assert validated.distance_cm is not None
                            assert validated.fill_percentage is not None
                            assert validated.status == classify_fill(validated.fill_percentage)
                            assert (
                                validated.distance_cm >= bin_def.sensor_min_cm
                                and validated.distance_cm <= bin_def.sensor_max_cm
                            )
                            band = validated.status
                        else:
                            assert validated.distance_cm is None
                            assert validated.fill_percentage is None
                            assert validated.status == BinStatus.OFFLINE
                            assert sample.alert is None
                        if sample.alert is not None:
                            AlertPayload.model_validate(sample.alert)
                            assert sample.alert_topic == f"smartwaste/bin/{bin_def.bin_id}/alert"

    def test_rapid_filling_and_critical_scenarios_reach_critical(self):
        for name in ("rapid_filling", "critical_bin"):
            scenario = sim.load_scenario(name)
            max_fill = 0.0
            for bin_def in scenario.bins:
                for phase in bin_def.phases:
                    if phase.sensor_status == SensorStatus.OK and phase.end_fill is not None:
                        max_fill = max(max_fill, phase.end_fill)
            assert max_fill >= 90.0
        critical = sim.load_scenario("critical_bin")
        assert critical.bin_by_id("BIN001").phases[1].end_fill == 95.0
        assert critical.bin_by_id("BIN001").max_achievable_fill_percentage >= 95.0

    def test_collection_scenario_has_a_large_confirmed_drop(self):
        scenario = sim.load_scenario("collection_and_reset")
        for bin_id in ("BIN001", "BIN002"):
            bin_def = scenario.bin_by_id(bin_id)
            assert bin_def is not None
            before = bin_def.phases[0].end_fill
            after = bin_def.phases[1].start_fill
            assert before is not None and after is not None
            assert before >= 80.0
            assert before - after >= 25.0
            assert after <= 20.0

    def test_offline_sensor_scenario_contains_faults_and_long_silences(self):
        scenario = sim.load_scenario("offline_sensor")
        statuses = {
            phase.sensor_status
            for bin_def in scenario.bins
            for phase in bin_def.phases
        }
        assert {SensorStatus.NO_ECHO, SensorStatus.TIMEOUT, SensorStatus.ERROR} <= statuses
        long_silences = [
            (bin_def.bin_id, phase.duration_seconds)
            for bin_def in scenario.bins
            for phase in bin_def.phases
            if phase.silent and phase.duration_seconds >= 40
        ]
        assert {bin_id for bin_id, _ in long_silences} == {"BIN002", "BIN005"}

    def test_mqtt_disconnection_window_is_inside_the_run_and_shorter_than_offline_timeout(self):
        scenario = sim.load_scenario("mqtt_disconnection")
        assert len(scenario.broker_disconnect_windows) == 1
        window = scenario.broker_disconnect_windows[0]
        assert 0 < window.at_seconds < scenario.total_duration_seconds
        assert window.end_seconds <= scenario.total_duration_seconds
        assert window.duration_seconds < 30.0


class TestScenarioParsingErrors:
    def _base(self) -> dict:
        return {
            "name": "unit",
            "description": "unit test scenario",
            "default_interval_seconds": 1.0,
            "bins": [
                {
                    "bin_id": "BIN001",
                    "location": "Unit Test Bay",
                    "latitude": 12.97,
                    "longitude": 77.59,
                    "bin_depth_cm": 30.0,
                    "sensor_min_cm": 2.0,
                    "sensor_max_cm": 35.0,
                    "phases": [{"duration_seconds": 5, "fill_percentage": 20.0, "end_fill_percentage": 40.0}],
                }
            ],
        }

    def test_valid_minimal_scenario(self):
        scenario = sim.parse_scenario(self._base())
        assert scenario.total_duration_seconds == 5.0
        assert scenario.bins[0].phases[0].sample_count == 5
        assert scenario.bins[0].max_achievable_fill_percentage == pytest.approx(93.33, abs=0.01)

    @pytest.mark.parametrize(
        "mutate,message",
        [
            (lambda d: d.pop("name"), "name"),
            (lambda d: d.update(bins=[]), "bins"),
            (lambda d: d.update(bins="nope"), "bins"),
            (lambda d: d["bins"][0].pop("bin_id"), "bin_id"),
            (lambda d: d["bins"][0].update(bin_id="bad id"), "bin_id"),
            (lambda d: d["bins"][0].update(location="x"), "location"),
            (lambda d: d["bins"][0].update(latitude=91), "latitude"),
            (lambda d: d["bins"][0].update(longitude=-181), "longitude"),
            (lambda d: d["bins"][0].update(bin_depth_cm=0), "bin_depth_cm"),
            (lambda d: d["bins"][0].update(sensor_min_cm=30), "sensor_min_cm"),
            (lambda d: d["bins"][0].update(sensor_max_cm=2), "sensor_max_cm"),
            (lambda d: d["bins"][0].update(phases=[]), "phases"),
            (lambda d: d["bins"][0].update(phases=[{"duration_seconds": 0, "fill_percentage": 10}]), "duration_seconds"),
            (
                lambda d: d["bins"][0].update(phases=[{"duration_seconds": 5, "interval_seconds": 10, "fill_percentage": 10}]),
                "interval_seconds",
            ),
            (lambda d: d["bins"][0].update(phases=[{"duration_seconds": 5}]), "fill_percentage"),
            (
                lambda d: d["bins"][0].update(phases=[{"duration_seconds": 5, "fill_percentage": 10, "end_fill_percentage": 120}]),
                "end_fill_percentage",
            ),
            (
                lambda d: d["bins"][0].update(phases=[{"duration_seconds": 5, "sensor_status": "BOGUS"}]),
                "sensor_status",
            ),
            (
                lambda d: d["bins"][0].update(
                    phases=[{"duration_seconds": 5, "sensor_status": "NO_ECHO", "fill_percentage": 20}]
                ),
                "must not define a fill level",
            ),
            # 96 % exceeds the 93.33 % achievable with a 2 cm minimum at 30 cm depth.
            (
                lambda d: d["bins"][0].update(phases=[{"duration_seconds": 5, "fill_percentage": 96}]),
                "sensor range only allows",
            ),
            (
                lambda d: d.update(
                    bins=[
                        d["bins"][0],
                        {**d["bins"][0], "location": "Second Bay"},
                    ]
                ),
                "duplicate bin_id",
            ),
            (
                lambda d: d.update(broker_disconnect_windows=[{"at_seconds": -1, "duration_seconds": 2}]),
                "at_seconds",
            ),
            (
                lambda d: d.update(broker_disconnect_windows=[{"at_seconds": 1, "duration_seconds": 0}]),
                "duration_seconds",
            ),
            (lambda d: d.update(default_interval_seconds=0), "default_interval_seconds"),
        ],
    )
    def test_invalid_scenarios_are_rejected(self, mutate, message):
        data = self._base()
        mutate(data)
        with pytest.raises(sim.SimulatorError, match=message):
            sim.parse_scenario(data)

    def test_unknown_scenario_lists_available_names(self):
        with pytest.raises(sim.SimulatorError, match="normal_operation"):
            sim.load_scenario("does_not_exist")

    def test_invalid_json_file_is_reported(self, tmp_path):
        bad = tmp_path / "bad.json"
        bad.write_text("{not json", encoding="utf-8")
        with pytest.raises(sim.SimulatorError, match="not valid JSON"):
            sim.load_scenario(str(bad))

    def test_custom_scenario_path_can_be_loaded(self, tmp_path):
        path = tmp_path / "custom.json"
        path.write_text(json.dumps(self._base()), encoding="utf-8")
        scenario = sim.load_scenario(str(path))
        assert scenario.name == "unit"
        assert scenario.source_path == path


class TestPayloadBuilders:
    def test_fill_to_distance_round_trips_across_the_valid_range(self):
        scenario = sim.load_scenario("normal_operation")
        for bin_def in scenario.bins:
            maximum = bin_def.max_achievable_fill_percentage
            for fill in (0.0, 12.5, 50.0, maximum - 0.01, maximum):
                distance = sim.fill_to_distance(
                    fill, bin_def.bin_depth_cm, bin_def.sensor_min_cm, bin_def.sensor_max_cm
                )
                from app.utils.sensor import calculate_fill_percentage

                measured = calculate_fill_percentage(
                    distance, bin_def.bin_depth_cm, bin_def.sensor_min_cm, bin_def.sensor_max_cm
                )
                assert measured == pytest.approx(fill, abs=0.05)

    def test_fill_to_distance_clamps_unreachable_targets(self):
        # 100 % would need distance 0, clamped to the 2 cm minimum (93.33 %).
        assert sim.fill_to_distance(100.0, 30.0, 2.0, 35.0) == 2.0
        # A slightly negative target sits past the bin depth; fill clamps to 0 %.
        assert sim.fill_to_distance(-5.0, 30.0, 2.0, 35.0) == 31.5
        # Far past the sensor maximum it clamps to sensor_max_cm.
        assert sim.fill_to_distance(-50.0, 30.0, 2.0, 35.0) == 35.0

    def test_device_alert_is_published_only_on_band_change(self):
        scenario = sim.load_scenario("critical_bin")
        bin_def = scenario.bin_by_id("BIN001")
        phase = bin_def.phases[1]  # 93 -> 95, CRITICAL
        when = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)

        first = sim.build_telemetry_sample(
            bin_def, phase, 0, timestamp=when, message_id="m1", previous_band=None
        )
        assert first.alert is not None
        assert first.alert["alert_type"] == "CRITICAL"
        assert first.alert_topic == "smartwaste/bin/BIN001/alert"

        same_band = sim.build_telemetry_sample(
            bin_def, phase, 1, timestamp=when, message_id="m2", previous_band=BinStatus.CRITICAL
        )
        assert same_band.alert is None and same_band.alert_topic is None

        disabled = sim.build_telemetry_sample(
            bin_def, phase, 0, timestamp=when, message_id="m3", previous_band=None, publish_device_alert=False
        )
        assert disabled.alert is None

    def test_normal_band_never_emits_a_device_alert(self):
        scenario = sim.load_scenario("normal_operation")
        bin_def = scenario.bin_by_id("BIN001")
        sample = sim.build_telemetry_sample(
            bin_def, bin_def.phases[0], 0, timestamp=datetime(2026, 12, 17, 12, 0, tzinfo=UTC), message_id="n1"
        )
        assert sample.telemetry["status"] == "NORMAL"
        assert sample.alert is None

    def test_sensor_error_phase_produces_null_measurements_and_offline_status(self):
        scenario = sim.load_scenario("offline_sensor")
        bin_def = scenario.bin_by_id("BIN001")
        error_phase = next(p for p in bin_def.phases if p.sensor_status == SensorStatus.NO_ECHO)
        sample = sim.build_telemetry_sample(
            bin_def, error_phase, 0, timestamp=datetime(2026, 12, 17, 12, 0, tzinfo=UTC), message_id="e1"
        )
        assert sample.telemetry["sensor_status"] == "NO_ECHO"
        assert sample.telemetry["distance_cm"] is None
        assert sample.telemetry["fill_percentage"] is None
        assert sample.telemetry["status"] == "OFFLINE"
        assert sample.alert is None
        TelemetryPayload.model_validate(sample.telemetry)


class TestRunLoop:
    def _run(self, scenario_name: str, **kwargs):
        scenario = sim.load_scenario(scenario_name)
        clock = FakeClock()
        publisher = FakePublisher()
        base = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
        messages: list[str] = []
        stats = sim.run_scenario(
            scenario,
            publisher,
            now_fn=lambda: base + timedelta(seconds=clock.monotonic()),
            monotonic_fn=clock.monotonic,
            sleep_fn=clock.sleep,
            log_fn=messages.append,
            seed=7,
            **kwargs,
        )
        return stats, publisher, messages

    def test_full_normal_operation_run(self):
        stats, publisher, _ = self._run("normal_operation")
        assert stats.iterations == 1
        assert stats.publish_failures == 0
        assert stats.dropped_disconnected == 0
        assert stats.telemetry_published == 5 * 30  # 60 s / 2 s interval = 30 samples per bin
        assert sum(stats.per_bin_published.values()) == stats.telemetry_published
        data_topics = {topic for topic, _ in publisher.published if topic.endswith("/data")}
        assert data_topics == {f"smartwaste/bin/{bin_id}/data" for bin_id in EXPECTED_BINS}
        for topic, raw in publisher.published:
            payload = json.loads(raw)
            if topic.endswith("/data"):
                assert topic == f"smartwaste/bin/{payload['bin_id']}/data"
                assert payload["sensor_status"] == "OK"
        # BIN002 crosses 50 % and BIN004 crosses 50 %, so device alerts are sent.
        alert_messages = [
            json.loads(raw) for topic, raw in publisher.published if topic.endswith("/alert")
        ]
        assert stats.alerts_published == len(alert_messages) >= 2
        assert {message["alert_type"] for message in alert_messages} == {"MONITOR"}

    def test_rapid_filling_emits_threshold_alerts_in_order(self):
        stats, publisher, _ = self._run("rapid_filling")
        assert stats.telemetry_published == 5 * 30
        bin1_alerts = [
            json.loads(raw)["alert_type"]
            for topic, raw in publisher.published
            if topic == "smartwaste/bin/BIN001/alert"
        ]
        assert bin1_alerts == ["MONITOR", "ALMOST_FULL", "CRITICAL"]

    def test_mqtt_disconnection_drops_messages_and_reconnects(self):
        stats, publisher, messages = self._run("mqtt_disconnection")
        assert stats.disconnect_windows_triggered == 1
        assert stats.reconnects == 1
        assert publisher.disconnect_calls == 1
        assert publisher.connect_calls == 1
        assert stats.dropped_disconnected >= 25
        assert stats.publish_failures == 0
        assert stats.telemetry_published + stats.dropped_disconnected == 5 * 30
        assert publisher.connected is True
        assert any("Simulated MQTT disconnection" in message for message in messages)
        assert any("MQTT reconnected" in message for message in messages)

    def test_offline_sensor_run_counts_silent_phases(self):
        stats, publisher, messages = self._run("offline_sensor")
        assert stats.silent_samples == 3
        assert stats.publish_failures == 0
        payloads = [json.loads(raw) for _, raw in publisher.published]
        assert any(payload["sensor_status"] == "NO_ECHO" for payload in payloads)
        assert any(payload["sensor_status"] == "TIMEOUT" for payload in payloads)
        assert any(payload["sensor_status"] == "ERROR" for payload in payloads)
        # Silent bins publish fewer messages than the control bin.
        assert stats.per_bin_published["BIN002"] < stats.per_bin_published["BIN004"]
        assert stats.per_bin_published["BIN002"] == 3  # 6 s / 2 s interval, then silent
        assert stats.per_bin_published["BIN005"] == 8  # 16 s / 2 s interval, then silent

    def test_max_seconds_stops_early(self):
        stats, _, messages = self._run("normal_operation", max_seconds=5.0)
        assert any("Reached max duration" in message for message in messages)
        # Only samples at local 0, 2 and 4 seconds fall inside 5 seconds.
        assert stats.per_bin_published["BIN001"] == 3

    def test_loop_repeats_scenario(self):
        data = {
            "name": "tiny_loop",
            "description": "2 s loop scenario",
            "default_interval_seconds": 1.0,
            "bins": [
                {
                    "bin_id": "BIN001",
                    "location": "Loop Bay",
                    "latitude": 12.97,
                    "longitude": 77.59,
                    "bin_depth_cm": 30.0,
                    "sensor_min_cm": 2.0,
                    "sensor_max_cm": 35.0,
                    "phases": [{"duration_seconds": 2, "fill_percentage": 10.0, "end_fill_percentage": 20.0}],
                }
            ],
        }
        scenario = sim.parse_scenario(data)
        clock = FakeClock()
        publisher = FakePublisher()
        base = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
        stats = sim.run_scenario(
            scenario,
            publisher,
            max_seconds=5.0,
            loop=True,
            now_fn=lambda: base + timedelta(seconds=clock.monotonic()),
            monotonic_fn=clock.monotonic,
            sleep_fn=clock.sleep,
            log_fn=lambda message: None,
        )
        assert stats.iterations >= 2
        assert stats.telemetry_published >= 4
        message_ids = [json.loads(raw)["message_id"] for _, raw in publisher.published]
        assert len(message_ids) == len(set(message_ids))


class _StubApiHandler(BaseHTTPRequestHandler):
    bins: dict[str, dict] = {}
    post_calls = 0
    get_calls = 0

    def _send(self, code: int, body: dict) -> None:
        raw = json.dumps(body).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):  # noqa: N802
        type(self).post_calls += 1
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length))
        if payload["bin_id"] in self.bins:
            self._send(409, {"detail": "already registered"})
            return
        self.bins[payload["bin_id"]] = payload
        self._send(201, payload)

    def do_GET(self):  # noqa: N802
        type(self).get_calls += 1
        bin_id = self.path.rsplit("/", 1)[-1]
        if bin_id in self.bins:
            self._send(200, self.bins[bin_id])
        else:
            self._send(404, {"detail": "not found"})

    def log_message(self, format, *args):  # noqa: A002
        return


class TestRestRegistration:
    def test_register_scenario_bins_is_idempotent(self):
        _StubApiHandler.bins = {}
        _StubApiHandler.post_calls = 0
        _StubApiHandler.get_calls = 0
        server = ThreadingHTTPServer(("127.0.0.1", 0), _StubApiHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            api_url = f"http://127.0.0.1:{server.server_address[1]}"
            scenario = sim.load_scenario("normal_operation")
            first = sim.register_scenario_bins(api_url, scenario)
            assert first == {bin_id: "registered" for bin_id in EXPECTED_BINS}
            second = sim.register_scenario_bins(api_url, scenario)
            assert second == {bin_id: "already_registered" for bin_id in EXPECTED_BINS}
            assert _StubApiHandler.post_calls == 10
            assert _StubApiHandler.get_calls == 5
            stored = _StubApiHandler.bins["BIN001"]
            assert stored["is_simulated"] is True
            assert stored["bin_depth_cm"] == 40.0
            assert stored["sensor_max_cm"] == 45.0
        finally:
            server.shutdown()
            server.server_close()

    def test_unreachable_api_raises_simulator_error(self):
        scenario = sim.load_scenario("normal_operation")
        with pytest.raises(sim.SimulatorError, match="cannot reach backend API"):
            sim.register_scenario_bins("http://127.0.0.1:9", scenario, timeout=0.5)


class TestMqttPublisher:
    def test_connect_reports_unreachable_broker(self):
        publisher = sim.MqttPublisher("127.0.0.1", 6398, client_id="smartwaste-sim-test-down")
        try:
            with pytest.raises(sim.SimulatorError, match="could not connect to MQTT broker"):
                publisher.connect(timeout=3.0)
            assert publisher.connected is False
            assert publisher.publish("smartwaste/bin/BIN001/data", "{}") is False
        finally:
            publisher.close()

    def test_disconnect_stops_loop_and_next_connect_restarts_it(self, monkeypatch):
        class FakeReason:
            is_failure = False

        class FakeClient:
            def __init__(self, **kwargs):
                self.calls = []
                self.on_connect = None
                self.on_disconnect = None

            def reconnect_delay_set(self, **kwargs):
                pass

            def connect_async(self, host, port, keepalive):
                self.calls.append(("connect_async", host, port))

            def loop_start(self):
                self.calls.append(("loop_start",))
                self.on_connect(self, None, None, FakeReason())

            def loop_stop(self):
                self.calls.append(("loop_stop",))

            def disconnect(self):
                self.calls.append(("disconnect",))

            def reconnect(self):
                self.calls.append(("reconnect",))

        created = []

        def factory(**kwargs):
            client = FakeClient(**kwargs)
            created.append(client)
            return client

        monkeypatch.setattr(sim.mqtt, "Client", factory)
        publisher = sim.MqttPublisher("127.0.0.1", 1883, client_id="sim-loop-test")
        try:
            publisher.connect(timeout=0.5)
            assert publisher.connected is True
            publisher.disconnect()
            assert publisher.connected is False
            publisher.connect(timeout=0.5)
            assert publisher.connected is True
        finally:
            publisher.close()
        assert created[0].calls == [
            ("connect_async", "127.0.0.1", 1883),
            ("loop_start",),
            ("disconnect",),
            ("loop_stop",),
            ("connect_async", "127.0.0.1", 1883),
            ("loop_start",),
            ("disconnect",),
            ("loop_stop",),
        ]


class TestHistoryGenerator:
    def test_generate_history_is_sorted_valid_and_deterministic(self):
        scenario = sim.load_scenario("normal_operation")
        end = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
        first = history.generate_history(scenario.bins, hours=24, interval_minutes=30, end_time=end, seed=42)
        second = history.generate_history(scenario.bins, hours=24, interval_minutes=30, end_time=end, seed=42)
        assert len(first) == 5 * 49
        assert [p.message_id for p in first] == [p.message_id for p in second]
        assert [p.fill_percentage for p in first] == [p.fill_percentage for p in second]
        timestamps = [p.timestamp for p in first]
        assert timestamps == sorted(timestamps)
        assert timestamps[0] == end.replace(second=0, microsecond=0) - timedelta(minutes=2, hours=24)
        assert timestamps[-1] == end.replace(second=0, microsecond=0) - timedelta(minutes=2)
        for point in first:
            TelemetryPayload.model_validate(point.payload())

    def test_history_contains_collection_drops_and_bands(self):
        scenario = sim.load_scenario("normal_operation")
        end = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
        points = history.generate_history(scenario.bins, hours=72, interval_minutes=30, end_time=end, seed=42)
        bin1 = [point.fill_percentage for point in points if point.bin_id == "BIN001"]
        drops = [before - after for before, after in zip(bin1, bin1[1:])]
        assert max(drops) > 50.0
        bands = {point.status for point in points}
        assert {"NORMAL", "MONITOR", "ALMOST_FULL", "CRITICAL"} <= bands

    def test_invalid_history_parameters_are_rejected(self):
        scenario = sim.load_scenario("normal_operation")
        with pytest.raises(sim.SimulatorError, match="hours"):
            history.generate_history(scenario.bins, hours=0)
        with pytest.raises(sim.SimulatorError, match="interval_minutes"):
            history.generate_history(scenario.bins, interval_minutes=0)

    def test_csv_export_round_trip_and_cli_no_publish(self, tmp_path, capsys):
        scenario = sim.load_scenario("normal_operation")
        end = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
        points = history.generate_history(scenario.bins, hours=6, interval_minutes=60, end_time=end, seed=1)
        csv_path = tmp_path / "history.csv"
        history.write_csv(points, csv_path)
        with csv_path.open(encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert len(rows) == len(points)
        assert list(rows[0]) == history.CSV_COLUMNS
        assert rows[0]["source"] == "simulated_history"
        assert rows[0]["bin_id"] == "BIN001"
        assert float(rows[0]["fill_percentage"]) == pytest.approx(points[0].fill_percentage, abs=0.01)

        out_csv = tmp_path / "cli.csv"
        exit_code = history.main(
            ["--no-publish", "--hours", "6", "--interval-minutes", "60", "--csv-out", str(out_csv)]
        )
        captured = capsys.readouterr().out
        assert exit_code == 0
        assert "--no-publish set" in captured
        assert out_csv.is_file()

    def test_publish_history_sends_newest_first_per_bin(self, tmp_path):
        scenario = sim.load_scenario("normal_operation")
        end = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)
        points = history.generate_history(scenario.bins, hours=3, interval_minutes=60, end_time=end, seed=3)
        publisher = FakePublisher()
        result = history.publish_history(points, publisher, delay_seconds=0, log_fn=lambda message: None)
        assert result == {"published": len(points), "failed": 0}
        bin1_timestamps = [
            json.loads(raw)["timestamp"]
            for topic, raw in publisher.published
            if topic == "smartwaste/bin/BIN001/data"
        ]
        assert bin1_timestamps == sorted(bin1_timestamps, reverse=True)
        assert len(bin1_timestamps) == 4


class TestCli:
    def test_list_flag_prints_all_scenarios(self, capsys):
        assert sim.main(["--list"]) == 0
        output = capsys.readouterr().out
        for name in EXPECTED_SCENARIOS:
            assert name in output

    def test_missing_scenario_returns_usage_error(self, capsys):
        assert sim.main([]) == 2
        assert "usage" in capsys.readouterr().out.lower()

    def test_unknown_scenario_returns_2(self, capsys):
        assert sim.main(["definitely_not_a_scenario"]) == 2
        assert "not found" in capsys.readouterr().err


class TestMqttCredentials:
    def test_credentials_are_applied_when_configured(self, monkeypatch):
        captured = {}

        def fake_username_pw_set(self, username, password=None):
            captured["username"] = username
            captured["password"] = password

        monkeypatch.setattr(sim.mqtt.Client, "username_pw_set", fake_username_pw_set)
        sim.MqttPublisher("127.0.0.1", 1883, username="smartwaste-simulator", password="secret")
        assert captured == {"username": "smartwaste-simulator", "password": "secret"}

    def test_credentials_are_omitted_when_not_configured(self, monkeypatch):
        calls = []
        monkeypatch.setattr(
            sim.mqtt.Client, "username_pw_set", lambda *args, **kwargs: calls.append(args)
        )
        sim.MqttPublisher("127.0.0.1", 1883)
        assert calls == []
