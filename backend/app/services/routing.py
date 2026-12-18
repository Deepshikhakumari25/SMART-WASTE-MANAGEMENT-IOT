"""Distance estimation, priority scoring and stop ordering for route planning.

Distances are **straight-line great-circle (Haversine) distances** by default.
They are a lower bound on real driving distance, not a road-network distance.
An optional OSRM table service (``OSRM_BASE_URL``) can supply real road
distances/durations; when it is not configured or fails, the planner falls back
to Haversine and the route records ``distance_method = "haversine"``.

Stop ordering is a metric-TSP heuristic on the chosen distance matrix:
nearest-neighbour construction followed by 2-opt improvement. It is not an
exact solver and it does not model traffic, one-way streets or time windows.
"""

from __future__ import annotations

import json
import logging
import math
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from app.utils.classification import BinStatus, PriorityBand

logger = logging.getLogger(__name__)

EARTH_RADIUS_KM = 6371.0088

# A point is (latitude, longitude) in degrees.
Point = tuple[float, float]

# Contribution of the current bin state to the collection priority score.
STATUS_PRIORITY_POINTS: dict[BinStatus, float] = {
    BinStatus.CRITICAL: 40.0,
    BinStatus.ALMOST_FULL: 30.0,
    BinStatus.MONITOR: 20.0,
    BinStatus.OFFLINE: 15.0,
    BinStatus.NORMAL: 5.0,
}

PRIORITY_URGENT_MIN = 75.0
PRIORITY_HIGH_MIN = 55.0
PRIORITY_MEDIUM_MIN = 35.0


def _validate_point(point: Point) -> Point:
    if len(point) != 2:
        raise ValueError("point must be (latitude, longitude)")
    latitude, longitude = float(point[0]), float(point[1])
    if not math.isfinite(latitude) or not -90.0 <= latitude <= 90.0:
        raise ValueError("latitude must be between -90 and 90")
    if not math.isfinite(longitude) or not -180.0 <= longitude <= 180.0:
        raise ValueError("longitude must be between -180 and 180")
    return latitude, longitude


def haversine_km(a: Point, b: Point) -> float:
    """Great-circle distance in kilometres between two (lat, lon) points."""
    lat1, lon1 = _validate_point(a)
    lat2, lon2 = _validate_point(b)
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = phi2 - phi1
    d_lambda = math.radians(lon2 - lon1)
    h = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def build_distance_matrix(
    points: Sequence[Point],
    distance_fn: Callable[[Point, Point], float] = haversine_km,
) -> list[list[float]]:
    """Symmetric distance matrix (km) for the given points."""
    validated = [_validate_point(point) for point in points]
    size = len(validated)
    matrix = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1, size):
            value = float(distance_fn(validated[i], validated[j]))
            if not math.isfinite(value) or value < 0:
                raise ValueError("distance function returned an invalid distance")
            matrix[i][j] = value
            matrix[j][i] = value
    return matrix


def osrm_table_distances(
    points: Sequence[Point],
    base_url: str,
    *,
    timeout: float = 5.0,
) -> list[list[float]] | None:
    """Fetch a road-distance matrix (km) from an OSRM ``/table`` service.

    Returns ``None`` when OSRM is not configured, unreachable, returns an
    unexpected payload or reports unreachable pairs, so the caller can fall
    back to Haversine. Coordinates are sent to the configured OSRM host.
    """
    if not base_url or len(points) < 2:
        return None
    validated = [_validate_point(point) for point in points]
    coordinates = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in validated)
    url = f"{base_url.rstrip('/')}/table/v1/driving/{coordinates}?annotations=distance"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:  # noqa: S310 - configured base URL
            payload = json.loads(response.read().decode("utf-8"))
        distances = payload["distances"]
        if len(distances) != len(validated):
            return None
        matrix: list[list[float]] = []
        for row in distances:
            if len(row) != len(validated) or any(value is None for value in row):
                return None
            matrix.append([float(value) / 1000.0 for value in row])
        return matrix
    except Exception as exc:  # pragma: no cover - network failures
        logger.warning(
            "osrm_table_failed",
            extra={"event": "osrm_table_failed", "error": type(exc).__name__},
        )
        return None


@dataclass(frozen=True)
class RoutePlan:
    """Optimised order of bins and the straight leg distances."""

    order: list[int]  # indices into the original bin list
    total_distance_km: float
    leg_distances_km: list[float]  # one per stop; first is 0 without a start point


def nearest_neighbor_order(matrix: Sequence[Sequence[float]], *, start_index: int | None) -> list[int]:
    """Greedy nearest-neighbour order over all nodes except ``start_index``."""
    size = len(matrix)
    remaining = set(range(size))
    if start_index is not None:
        remaining.discard(start_index)
    order: list[int] = []
    current = start_index
    while remaining:
        if current is None:
            nxt = min(remaining)
        else:
            nxt = min(remaining, key=lambda node: (matrix[current][node], node))
        order.append(nxt)
        remaining.remove(nxt)
        current = nxt
    return order


def two_opt_order(
    matrix: Sequence[Sequence[float]],
    order: Sequence[int],
    *,
    start_index: int | None,
) -> list[int]:
    """2-opt improvement of an open path, keeping a fixed start if present."""
    route = ([start_index] if start_index is not None else []) + list(order)
    offset = 1 if start_index is not None else 0
    improved = True
    while improved:
        improved = False
        for i in range(offset, len(route) - 1):
            for j in range(i + 1, len(route)):
                before = route[i - 1] if i > 0 else None
                after = route[j + 1] if j + 1 < len(route) else None
                old = (matrix[before][route[i]] if before is not None else 0.0) + (
                    matrix[route[j]][after] if after is not None else 0.0
                )
                new = (matrix[before][route[j]] if before is not None else 0.0) + (
                    matrix[route[i]][after] if after is not None else 0.0
                )
                if new < old - 1e-9:
                    route[i : j + 1] = reversed(route[i : j + 1])
                    improved = True
    return route[offset:]


def _path_length(matrix: Sequence[Sequence[float]], order: Sequence[int]) -> float:
    return sum(matrix[a][b] for a, b in zip(order, order[1:]))


def plan_open_route_from_matrix(
    matrix: Sequence[Sequence[float]], *, has_start: bool
) -> RoutePlan:
    """Order all nodes into an open path, optionally starting at node 0.

    With a fixed start only one nearest-neighbour construction is possible.
    Without one, every node is tried as the path start and the shortest
    construction is kept before 2-opt, which avoids the poor open-path
    endpoints a single arbitrary start can produce.
    """
    size = len(matrix)
    if size == 0 or (size == 1 and has_start):
        return RoutePlan(order=[], total_distance_km=0.0, leg_distances_km=[])
    if has_start:
        start_index: int | None = 0
        order = nearest_neighbor_order(matrix, start_index=start_index)
    else:
        start_index = None
        best_order: list[int] = []
        best_length = float("inf")
        for candidate_start in range(size):
            candidate = [candidate_start] + nearest_neighbor_order(
                matrix, start_index=candidate_start
            )
            length = _path_length(matrix, candidate)
            if length < best_length - 1e-12:
                best_length = length
                best_order = candidate
        order = best_order
    order = two_opt_order(matrix, order, start_index=start_index)

    legs: list[float] = []
    if has_start:
        previous = 0
        for node in order:
            legs.append(matrix[previous][node])
            previous = node
        offset = 1
    else:
        legs = [0.0] + [matrix[a][b] for a, b in zip(order, order[1:])]
        offset = 0
    total = round(sum(legs), 3)
    return RoutePlan(
        order=[node - offset for node in order],
        total_distance_km=total,
        leg_distances_km=[round(leg, 3) for leg in legs],
    )


def plan_open_route(
    bin_points: Sequence[Point],
    start: Point | None = None,
    distance_fn: Callable[[Point, Point], float] = haversine_km,
) -> RoutePlan:
    """Convenience wrapper: build the matrix then order the bins."""
    points = ([start] if start is not None else []) + list(bin_points)
    matrix = build_distance_matrix(points, distance_fn)
    return plan_open_route_from_matrix(matrix, has_start=start is not None)


def compute_priority(
    fill_percentage: float | None,
    status: str | BinStatus,
    active_alert_count: int = 0,
    days_since_last_collection: float = 0.0,
) -> tuple[float, PriorityBand]:
    """Score a bin 0–100 for collection priority and map it to a band.

    ``fill × 0.5 + status points + min(active alerts, 3) × 2 + min(days, 7)``
    clamped to 0–100. Bands: URGENT ≥ 75, HIGH ≥ 55, MEDIUM ≥ 35, else LOW.
    """
    try:
        status_enum = status if isinstance(status, BinStatus) else BinStatus(status)
    except ValueError:
        status_enum = BinStatus.OFFLINE
    fill = 0.0 if fill_percentage is None else max(0.0, min(100.0, float(fill_percentage)))
    alerts = max(0, min(int(active_alert_count), 3))
    days = max(0.0, min(float(days_since_last_collection), 7.0))
    score = fill * 0.5 + STATUS_PRIORITY_POINTS[status_enum] + alerts * 2.0 + days
    score = round(min(100.0, max(0.0, score)), 1)
    if score >= PRIORITY_URGENT_MIN:
        band = PriorityBand.URGENT
    elif score >= PRIORITY_HIGH_MIN:
        band = PriorityBand.HIGH
    elif score >= PRIORITY_MEDIUM_MIN:
        band = PriorityBand.MEDIUM
    else:
        band = PriorityBand.LOW
    return score, band


def estimate_duration_minutes(
    distance_km: float,
    stop_count: int,
    *,
    average_speed_kmh: float,
    service_minutes_per_stop: int,
) -> int:
    """Rough duration: travel time at an average speed plus per-stop service time."""
    travel_minutes = (distance_km / average_speed_kmh) * 60.0 if average_speed_kmh > 0 else 0.0
    return int(round(travel_minutes + max(0, stop_count) * service_minutes_per_stop))
