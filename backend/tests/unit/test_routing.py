"""Unit tests for distance estimation, priority scoring and stop ordering."""

from __future__ import annotations

import json
import math

import pytest

from app.services import routing
from app.utils.classification import BinStatus, PriorityBand


class TestHaversine:
    def test_one_degree_of_longitude_at_the_equator(self):
        # 1 degree of longitude at the equator is ~111.19 km.
        assert routing.haversine_km((0.0, 0.0), (0.0, 1.0)) == pytest.approx(111.19, abs=0.01)

    def test_symmetric_and_zero_for_same_point(self):
        a, b = (12.9716, 77.5946), (12.9352, 77.6245)
        assert routing.haversine_km(a, b) == pytest.approx(routing.haversine_km(b, a))
        assert routing.haversine_km(a, a) == pytest.approx(0.0)
        assert routing.haversine_km(a, b) > 0

    @pytest.mark.parametrize(
        "point",
        [(91.0, 0.0), (-91.0, 0.0), (0.0, 181.0), (float("nan"), 0.0), (0.0, float("inf"))],
    )
    def test_invalid_points_are_rejected(self, point):
        with pytest.raises(ValueError):
            routing.haversine_km(point, (0.0, 0.0))


class TestDistanceMatrix:
    def test_matrix_is_symmetric_with_zero_diagonal(self):
        points = [(0.0, 0.0), (0.0, 0.01), (0.01, 0.0)]
        matrix = routing.build_distance_matrix(points)
        assert len(matrix) == 3
        for i in range(3):
            assert matrix[i][i] == 0.0
            for j in range(3):
                assert matrix[i][j] == pytest.approx(matrix[j][i])

    def test_custom_distance_function_is_used(self):
        calls = []

        def manhattan(a, b):
            calls.append((a, b))
            return abs(a[0] - b[0]) + abs(a[1] - b[1])

        matrix = routing.build_distance_matrix([(0.0, 0.0), (1.0, 2.0)], manhattan)
        assert matrix[0][1] == 3.0
        assert calls

    def test_invalid_distance_is_rejected(self):
        with pytest.raises(ValueError):
            routing.build_distance_matrix([(0.0, 0.0), (1.0, 1.0)], lambda a, b: -1.0)


class TestStopOrdering:
    def test_nearest_neighbor_is_deterministic(self):
        matrix = [
            [0.0, 5.0, 1.0],
            [5.0, 0.0, 2.0],
            [1.0, 2.0, 0.0],
        ]
        assert routing.nearest_neighbor_order(matrix, start_index=None) == [0, 2, 1]
        assert routing.nearest_neighbor_order(matrix, start_index=1) == [2, 0]

    def test_two_opt_uncrosses_a_bad_line_order(self):
        # Points on a line: optimal open path is 0-1-2-3.
        points = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0), (0.0, 3.0)]
        matrix = routing.build_distance_matrix(points)
        improved = routing.two_opt_order(matrix, [0, 2, 1, 3], start_index=None)
        assert improved == [0, 1, 2, 3]

    def test_two_opt_keeps_a_fixed_start(self):
        points = [(0.0, 0.0), (0.0, 1.0), (0.0, 2.0), (0.0, 3.0)]
        matrix = routing.build_distance_matrix(points)
        improved = routing.two_opt_order(matrix, [1, 3, 2], start_index=0)
        assert improved == [1, 2, 3]

    def test_plan_orders_a_line_correctly(self):
        points = [(0.0, 3.0), (0.0, 1.0), (0.0, 0.0), (0.0, 2.0)]
        plan = routing.plan_open_route(points)
        # An open path is reversible; either direction is optimal, but the
        # visited longitudes must be monotonic and the length optimal.
        longitudes = [points[index][1] for index in plan.order]
        assert longitudes == sorted(longitudes) or longitudes == sorted(longitudes, reverse=True)
        assert plan.total_distance_km == pytest.approx(
            3 * routing.haversine_km((0.0, 0.0), (0.0, 1.0)), abs=0.01
        )
        assert plan.total_distance_km == pytest.approx(sum(plan.leg_distances_km), abs=1e-2)
        assert plan.leg_distances_km[0] == 0.0

    def test_plan_with_start_includes_first_leg(self):
        points = [(0.0, 1.0), (0.0, 2.0)]
        plan = routing.plan_open_route(points, start=(0.0, 0.0))
        assert plan.order == [0, 1]
        assert plan.leg_distances_km[0] == pytest.approx(
            routing.haversine_km((0.0, 0.0), points[0]), abs=1e-3
        )
        assert plan.total_distance_km == pytest.approx(sum(plan.leg_distances_km), abs=1e-3)

    def test_plan_never_worse_than_nearest_neighbor(self):
        points = [(0.0, 0.0), (1.0, 0.2), (0.2, 1.0), (1.2, 1.2), (0.6, 0.1)]
        matrix = routing.build_distance_matrix(points)
        nn = routing.nearest_neighbor_order(matrix, start_index=None)
        nn_distance = sum(matrix[a][b] for a, b in zip(nn, nn[1:]))
        plan = routing.plan_open_route(points)
        assert plan.total_distance_km <= nn_distance + 1e-2  # totals are rounded to 3 decimals

    def test_empty_and_single_bin_plans(self):
        assert routing.plan_open_route([]) == routing.RoutePlan([], 0.0, [])
        single = routing.plan_open_route([(1.0, 2.0)])
        assert single.order == [0]
        assert single.total_distance_km == 0.0
        assert single.leg_distances_km == [0.0]
        with_start = routing.plan_open_route([(1.0, 2.0)], start=(0.0, 0.0))
        assert with_start.order == [0]
        assert with_start.leg_distances_km[0] > 0


class TestPriority:
    def test_critical_high_fill_is_urgent(self):
        score, band = routing.compute_priority(90.0, BinStatus.CRITICAL)
        assert score == pytest.approx(85.0)
        assert band is PriorityBand.URGENT

    def test_monitor_mid_fill_is_medium(self):
        score, band = routing.compute_priority(60.0, BinStatus.MONITOR)
        assert score == pytest.approx(50.0)
        assert band is PriorityBand.MEDIUM

    def test_low_fill_normal_is_low(self):
        score, band = routing.compute_priority(0.0, BinStatus.NORMAL)
        assert score == pytest.approx(5.0)
        assert band is PriorityBand.LOW

    def test_score_is_capped_at_100(self):
        score, band = routing.compute_priority(100.0, BinStatus.CRITICAL, 5, 100.0)
        assert score == 100.0
        assert band is PriorityBand.URGENT

    def test_alerts_and_days_are_capped(self):
        score, _ = routing.compute_priority(10.0, BinStatus.NORMAL, 10, 100.0)
        assert score == pytest.approx(10 * 0.5 + 5 + 6 + 7)

    def test_missing_fill_and_status_fallback(self):
        score, band = routing.compute_priority(None, BinStatus.OFFLINE)
        assert score == pytest.approx(15.0)
        assert band is PriorityBand.LOW
        fallback, _ = routing.compute_priority(10.0, "NOT_A_STATUS")  # type: ignore[arg-type]
        assert fallback == pytest.approx(10 * 0.5 + 15.0)

    def test_bands_at_boundaries(self):
        assert routing.compute_priority(0.0, BinStatus.NORMAL)[1] is PriorityBand.LOW
        # 35 -> MEDIUM boundary: fill 60 NORMAL -> 30 + 5 = 35
        assert routing.compute_priority(60.0, BinStatus.NORMAL)[1] is PriorityBand.MEDIUM
        # 55 -> HIGH: fill 100 NORMAL -> 50 + 5 = 55
        assert routing.compute_priority(100.0, BinStatus.NORMAL)[1] is PriorityBand.HIGH
        # 75 -> URGENT: fill 70 CRITICAL -> 35 + 40 = 75
        assert routing.compute_priority(70.0, BinStatus.CRITICAL)[1] is PriorityBand.URGENT


class TestDuration:
    def test_travel_plus_service_time(self):
        assert routing.estimate_duration_minutes(
            10.0, 5, average_speed_kmh=20.0, service_minutes_per_stop=5
        ) == 55

    def test_zero_speed_means_service_only(self):
        assert routing.estimate_duration_minutes(
            10.0, 2, average_speed_kmh=0.0, service_minutes_per_stop=5
        ) == 10


class _FakeResponse:
    def __init__(self, body: bytes) -> None:
        self._body = body

    def read(self) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class TestOsrm:
    def test_not_configured_or_too_few_points_returns_none(self):
        assert routing.osrm_table_distances([(0.0, 0.0), (0.0, 1.0)], "") is None
        assert routing.osrm_table_distances([(0.0, 0.0)], "http://osrm.local") is None

    def test_table_is_parsed_in_metres_to_km(self, monkeypatch):
        captured = {}

        def fake_urlopen(url, timeout=None):
            captured["url"] = url
            captured["timeout"] = timeout
            body = {"distances": [[0.0, 1500.0], [1500.0, 0.0]]}
            return _FakeResponse(json.dumps(body).encode())

        monkeypatch.setattr(routing.urllib.request, "urlopen", fake_urlopen)
        matrix = routing.osrm_table_distances(
            [(0.0, 0.01), (0.0, 0.02)], "http://osrm.local:5000/"
        )
        assert matrix == [[0.0, 1.5], [1.5, 0.0]]
        assert "/table/v1/driving/0.010000,0.000000;0.020000,0.000000" in captured["url"]
        assert "annotations=distance" in captured["url"]

    def test_unreachable_pair_or_bad_payload_returns_none(self, monkeypatch):
        for body in (
            {"distances": [[0.0, None], [None, 0.0]]},
            {"code": "NoRoute"},
            {"distances": [[0.0]]},
        ):
            monkeypatch.setattr(
                routing.urllib.request,
                "urlopen",
                lambda url, timeout=None, body=body: _FakeResponse(json.dumps(body).encode()),
            )
            assert routing.osrm_table_distances([(0.0, 0.0), (0.0, 1.0)], "http://osrm") is None

    def test_network_failure_returns_none(self, monkeypatch):
        def boom(url, timeout=None):
            raise OSError("connection refused")

        monkeypatch.setattr(routing.urllib.request, "urlopen", boom)
        assert routing.osrm_table_distances([(0.0, 0.0), (0.0, 1.0)], "http://osrm") is None

    def test_plan_from_osrm_matrix_marks_legs(self):
        matrix = [
            [0.0, 3.0, 1.0],
            [3.0, 0.0, 2.0],
            [1.0, 2.0, 0.0],
        ]
        plan = routing.plan_open_route_from_matrix(matrix, has_start=True)
        assert plan.order == [1, 0]  # nearest to the start first (node 2), then node 1
        assert plan.total_distance_km == pytest.approx(1.0 + 2.0)
        assert math.isclose(sum(plan.leg_distances_km), plan.total_distance_km, abs_tol=1e-6)


class TestPlanningDistanceSource:
    def test_osrm_is_used_when_configured(self, monkeypatch):
        from app.config import Settings
        from app.services import collection_planning

        settings = Settings(
            database_url="postgresql+pg8000://user:pass@localhost:5432/db",
            osrm_base_url="http://osrm.local:5000",
        )
        fake = [[0.0, 2.5], [2.5, 0.0]]
        monkeypatch.setattr(
            collection_planning, "osrm_table_distances", lambda points, base_url: fake
        )
        matrix, method = collection_planning._resolve_matrix([(0.0, 0.0), (0.0, 1.0)], settings)
        assert method == "osrm"
        assert matrix == fake

    def test_haversine_fallback_when_osrm_unavailable(self, monkeypatch):
        from app.config import Settings
        from app.services import collection_planning

        settings = Settings(
            database_url="postgresql+pg8000://user:pass@localhost:5432/db",
            osrm_base_url="http://osrm.local:5000",
        )
        monkeypatch.setattr(
            collection_planning, "osrm_table_distances", lambda points, base_url: None
        )
        matrix, method = collection_planning._resolve_matrix([(0.0, 0.0), (0.0, 1.0)], settings)
        assert method == "haversine"
        assert matrix[0][1] == pytest.approx(111.19, abs=0.1)
