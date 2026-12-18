"""Collection planning service: vehicles, crews, schedules, routes and stops.

Distances come from :mod:`app.services.routing` (Haversine by default, OSRM
when configured). Priorities are snapshotted on each stop at planning time so
later fill changes do not rewrite history.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.models import (
    Alert,
    Bin,
    CollectionRecord,
    CollectionRoute,
    CollectionSchedule,
    Crew,
    RouteStop,
    Vehicle,
)
from app.schemas.bin import CollectionCreate
from app.schemas.collection_planning import (
    CrewCreate,
    CrewUpdate,
    RouteCreate,
    RouteUpdate,
    ScheduleCreate,
    ScheduleUpdate,
    StopCollectRequest,
    VehicleCreate,
    VehicleUpdate,
)
from app.services.collections import create_manual_collection
from app.services.routing import (
    build_distance_matrix,
    compute_priority,
    estimate_duration_minutes,
    osrm_table_distances,
    plan_open_route_from_matrix,
)
from app.utils.classification import (
    PriorityBand,
    RouteStatus,
    StopStatus,
    VehicleStatus,
)
from app.utils.time import utc_now

logger = logging.getLogger(__name__)

OPTIMIZATION_METHOD = "nearest_neighbor_2opt"
MANUAL_ORDER_METHOD = "manual_priority_order"


class PlanningError(ValueError):
    """Invalid planning input or state (HTTP 422)."""

    http_status = 422


class PlanningNotFound(PlanningError):
    """Referenced planning entity does not exist (HTTP 404)."""

    http_status = 404


class PlanningConflict(PlanningError):
    """Request conflicts with current state (HTTP 409)."""

    http_status = 409


_ALLOWED_ROUTE_TRANSITIONS: dict[RouteStatus, set[RouteStatus]] = {
    RouteStatus.PLANNED: {RouteStatus.IN_PROGRESS, RouteStatus.CANCELLED},
    RouteStatus.IN_PROGRESS: {RouteStatus.COMPLETED, RouteStatus.CANCELLED},
    RouteStatus.COMPLETED: set(),
    RouteStatus.CANCELLED: set(),
}


# ------------------------------------------------------------------ CRUD helpers
def _get_or_404(session: Session, model: type, entity_id: int, label: str):
    row = session.get(model, entity_id)
    if row is None:
        raise PlanningNotFound(f"{label} {entity_id} not found")
    return row


def get_vehicle(session: Session, vehicle_id: int) -> Vehicle:
    return _get_or_404(session, Vehicle, vehicle_id, "Vehicle")


def get_crew(session: Session, crew_id: int) -> Crew:
    return _get_or_404(session, Crew, crew_id, "Crew")


def get_schedule(session: Session, schedule_id: int) -> CollectionSchedule:
    return _get_or_404(session, CollectionSchedule, schedule_id, "Schedule")


def get_route(session: Session, route_id: int, *, with_stops: bool = True) -> CollectionRoute:
    statement = select(CollectionRoute).where(CollectionRoute.id == route_id)
    if with_stops:
        statement = statement.options(
            selectinload(CollectionRoute.stops).selectinload(RouteStop.bin),
            selectinload(CollectionRoute.vehicle),
            selectinload(CollectionRoute.crew),
        )
    route = session.scalar(statement)
    if route is None:
        raise PlanningNotFound(f"Route {route_id} not found")
    return route


def create_vehicle(session: Session, payload: VehicleCreate) -> Vehicle:
    vehicle = Vehicle(**payload.model_dump())
    session.add(vehicle)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise PlanningConflict(f"Vehicle '{payload.vehicle_code}' already exists") from None
    session.refresh(vehicle)
    return vehicle


def update_vehicle(session: Session, vehicle: Vehicle, payload: VehicleUpdate) -> Vehicle:
    data = payload.model_dump(exclude_unset=True)
    for field, value in data.items():
        setattr(vehicle, field, value)
    session.commit()
    session.refresh(vehicle)
    return vehicle


def create_crew(session: Session, payload: CrewCreate) -> Crew:
    crew = Crew(**payload.model_dump())
    session.add(crew)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise PlanningConflict(f"Crew '{payload.crew_code}' already exists") from None
    session.refresh(crew)
    return crew


def update_crew(session: Session, crew: Crew, payload: CrewUpdate) -> Crew:
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(crew, field, value)
    session.commit()
    session.refresh(crew)
    return crew


def create_schedule(session: Session, payload: ScheduleCreate) -> CollectionSchedule:
    if payload.vehicle_id is not None:
        get_vehicle(session, payload.vehicle_id)
    if payload.crew_id is not None:
        get_crew(session, payload.crew_id)
    schedule = CollectionSchedule(**payload.model_dump())
    session.add(schedule)
    session.commit()
    session.refresh(schedule)
    return schedule


def update_schedule(
    session: Session, schedule: CollectionSchedule, payload: ScheduleUpdate
) -> CollectionSchedule:
    data = payload.model_dump(exclude_unset=True)
    if data.get("vehicle_id") is not None:
        get_vehicle(session, data["vehicle_id"])
    if data.get("crew_id") is not None:
        get_crew(session, data["crew_id"])
    for field, value in data.items():
        setattr(schedule, field, value)
    session.commit()
    session.refresh(schedule)
    return schedule


# ------------------------------------------------------------------- priority
def _priority_inputs(
    session: Session, bin_ids: list[str], now: datetime
) -> dict[str, tuple[int, float]]:
    """Active alert count and days since last collection for each bin."""
    if not bin_ids:
        return {}
    alert_counts = dict(
        session.execute(
            select(Alert.bin_id, func.count(Alert.id))
            .where(Alert.resolved_at.is_(None), Alert.bin_id.in_(bin_ids))
            .group_by(Alert.bin_id)
        ).all()
    )
    last_collections = dict(
        session.execute(
            select(CollectionRecord.bin_id, func.max(CollectionRecord.collected_at))
            .where(CollectionRecord.bin_id.in_(bin_ids))
            .group_by(CollectionRecord.bin_id)
        ).all()
    )
    result: dict[str, tuple[int, float]] = {}
    for bin_id in bin_ids:
        last = last_collections.get(bin_id)
        days = 0.0
        if last is not None:
            last_aware = last if last.tzinfo is not None else last.replace(tzinfo=UTC)
            days = max(0.0, (now - last_aware).total_seconds() / 86400.0)
        result[bin_id] = (int(alert_counts.get(bin_id, 0)), days)
    return result


def _priorities(
    session: Session, bins: list[Bin], now: datetime
) -> dict[int, tuple[float, PriorityBand]]:
    inputs = _priority_inputs(session, [row.bin_id for row in bins], now)
    priorities: dict[int, tuple[float, PriorityBand]] = {}
    for index, row in enumerate(bins):
        alerts, days = inputs.get(row.bin_id, (0, 0.0))
        priorities[index] = compute_priority(
            row.current_fill_percentage, row.current_status, alerts, days
        )
    return priorities


# --------------------------------------------------------------------- routes
def _resolve_matrix(points, settings: Settings) -> tuple[list[list[float]], str]:
    if settings.osrm_base_url:
        matrix = osrm_table_distances(points, settings.osrm_base_url)
        if matrix is not None:
            return matrix, "osrm"
        logger.warning(
            "osrm_unavailable_falling_back",
            extra={"event": "osrm_unavailable_falling_back", "method": "haversine"},
        )
    return build_distance_matrix(points), "haversine"


def _legs_for_order(
    matrix: list[list[float]], order: list[int], *, has_start: bool
) -> list[float]:
    """Leg distances for absolute matrix indices in ``order``."""
    if has_start:
        legs: list[float] = []
        previous = 0
        for node in order:
            legs.append(matrix[previous][node])
            previous = node
        return [round(leg, 3) for leg in legs]
    return [0.0] + [round(matrix[a][b], 3) for a, b in zip(order, order[1:])]


def create_route(
    session: Session,
    payload: RouteCreate,
    settings: Settings,
    *,
    now: datetime | None = None,
    schedule: CollectionSchedule | None = None,
) -> CollectionRoute:
    """Plan a route over active bins, optimise it and persist ordered stops."""
    now = now or utc_now()
    vehicle = get_vehicle(session, payload.vehicle_id) if payload.vehicle_id else None
    crew = get_crew(session, payload.crew_id) if payload.crew_id else None
    if vehicle is not None and vehicle.status == VehicleStatus.MAINTENANCE.value:
        raise PlanningConflict(
            f"Vehicle '{vehicle.vehicle_code}' is under maintenance and cannot be assigned"
        )

    statement = select(Bin).where(Bin.active_status.is_(True)).order_by(Bin.bin_id)
    if payload.bin_ids is not None:
        if not payload.bin_ids:
            raise PlanningError("bin_ids must not be empty when provided")
        bins = list(session.scalars(statement.where(Bin.bin_id.in_(payload.bin_ids))).all())
        found = {row.bin_id for row in bins}
        missing = sorted(set(payload.bin_ids) - found)
        if missing:
            raise PlanningNotFound(f"Unknown or inactive bin(s): {', '.join(missing)}")
    else:
        bins = list(session.scalars(statement).all())
    if not bins:
        raise PlanningError("No active bins available for planning")

    start: tuple[float, float] | None = None
    if payload.start_latitude is not None and payload.start_longitude is not None:
        start = (payload.start_latitude, payload.start_longitude)
    elif vehicle is not None and vehicle.depot_latitude is not None:
        start = (vehicle.depot_latitude, vehicle.depot_longitude)  # type: ignore[arg-type]

    priorities = _priorities(session, bins, now)
    points = [(row.latitude, row.longitude) for row in bins]
    matrix, distance_method = _resolve_matrix(
        ([start] if start is not None else []) + points, settings
    )
    has_start = start is not None
    plan = plan_open_route_from_matrix(matrix, has_start=has_start)

    if payload.optimize:
        order = plan.order
        optimization_method = OPTIMIZATION_METHOD
    else:
        order = sorted(
            range(len(bins)),
            key=lambda index: (-priorities[index][0], bins[index].bin_id),
        )
        optimization_method = MANUAL_ORDER_METHOD

    offset = 1 if has_start else 0
    absolute_order = [offset + index for index in order]
    legs = _legs_for_order(matrix, absolute_order, has_start=has_start)
    total_distance = round(sum(legs), 3)
    duration = estimate_duration_minutes(
        total_distance,
        len(order),
        average_speed_kmh=settings.route_average_speed_kmh,
        service_minutes_per_stop=settings.route_service_minutes_per_stop,
    )

    route = CollectionRoute(
        route_code="pending",
        name=payload.name,
        scheduled_for=payload.scheduled_for,
        schedule_id=schedule.id if schedule is not None else None,
        vehicle_id=vehicle.id if vehicle is not None else None,
        crew_id=crew.id if crew is not None else None,
        status=RouteStatus.PLANNED.value,
        optimization_method=optimization_method,
        distance_method=distance_method,
        total_distance_km=total_distance,
        estimated_duration_minutes=duration,
        notes=payload.notes,
    )
    session.add(route)
    session.flush()
    route.route_code = f"RT-{route.id:05d}"

    for sequence, (bin_index, leg) in enumerate(zip(order, legs), start=1):
        score, band = priorities[bin_index]
        session.add(
            RouteStop(
                route_id=route.id,
                bin_id=bins[bin_index].bin_id,
                sequence=sequence,
                priority_score=score,
                priority_band=band.value,
                fill_at_planning=bins[bin_index].current_fill_percentage,
                leg_distance_km=leg,
                status=StopStatus.PENDING.value,
            )
        )
    session.commit()
    return get_route(session, route.id)


def create_route_from_schedule(
    session: Session,
    schedule: CollectionSchedule,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> CollectionRoute:
    """Materialise a schedule's next occurrence into a planned route."""
    now = now or utc_now()
    days_ahead = (schedule.day_of_week - now.weekday()) % 7
    candidate = datetime.combine(
        now.date() + timedelta(days=days_ahead), schedule.departure_time, tzinfo=UTC
    )
    if candidate <= now:
        candidate += timedelta(days=7)
    payload = RouteCreate(
        name=f"{schedule.name} - {candidate.date().isoformat()}",
        scheduled_for=candidate,
        vehicle_id=schedule.vehicle_id,
        crew_id=schedule.crew_id,
    )
    return create_route(session, payload, settings, now=now, schedule=schedule)


def list_routes(
    session: Session,
    *,
    status_filter: RouteStatus | None = None,
    scheduled_from: datetime | None = None,
    scheduled_to: datetime | None = None,
    limit: int = 50,
) -> list[CollectionRoute]:
    statement = (
        select(CollectionRoute)
        .options(
            selectinload(CollectionRoute.stops),
            selectinload(CollectionRoute.vehicle),
            selectinload(CollectionRoute.crew),
        )
        .order_by(CollectionRoute.created_at.desc(), CollectionRoute.id.desc())
        .limit(limit)
    )
    if status_filter is not None:
        statement = statement.where(CollectionRoute.status == status_filter.value)
    if scheduled_from is not None:
        statement = statement.where(CollectionRoute.scheduled_for >= scheduled_from)
    if scheduled_to is not None:
        statement = statement.where(CollectionRoute.scheduled_for <= scheduled_to)
    return list(session.scalars(statement).all())


def _apply_route_status(
    session: Session, route: CollectionRoute, new_status: RouteStatus, now: datetime
) -> None:
    current = RouteStatus(route.status)
    if new_status == current:
        return
    if new_status not in _ALLOWED_ROUTE_TRANSITIONS[current]:
        raise PlanningConflict(f"Cannot change route status from {current.value} to {new_status.value}")
    if new_status == RouteStatus.IN_PROGRESS:
        if route.vehicle is not None and route.vehicle.status == VehicleStatus.MAINTENANCE.value:
            raise PlanningConflict(
                f"Vehicle '{route.vehicle.vehicle_code}' is under maintenance and cannot start a route"
            )
        route.started_at = now
        if route.vehicle is not None:
            route.vehicle.status = VehicleStatus.IN_USE.value
    if new_status == RouteStatus.COMPLETED:
        if any(stop.status == StopStatus.PENDING.value for stop in route.stops):
            raise PlanningConflict("Cannot complete a route with pending stops")
        route.completed_at = now
    if new_status in (RouteStatus.COMPLETED, RouteStatus.CANCELLED):
        if route.vehicle is not None and route.vehicle.status == VehicleStatus.IN_USE.value:
            route.vehicle.status = VehicleStatus.AVAILABLE.value
    route.status = new_status.value


def update_route(
    session: Session,
    route: CollectionRoute,
    payload: RouteUpdate,
    *,
    now: datetime | None = None,
) -> CollectionRoute:
    now = now or utc_now()
    data = payload.model_dump(exclude_unset=True)
    if data.get("vehicle_id") is not None:
        vehicle = get_vehicle(session, data["vehicle_id"])
        if vehicle.status == VehicleStatus.MAINTENANCE.value:
            raise PlanningConflict(
                f"Vehicle '{vehicle.vehicle_code}' is under maintenance and cannot be assigned"
            )
    if data.get("crew_id") is not None:
        get_crew(session, data["crew_id"])
    new_status = data.pop("status", None)
    for field, value in data.items():
        setattr(route, field, value)
    if new_status is not None:
        _apply_route_status(session, route, RouteStatus(new_status), now)
    session.commit()
    return get_route(session, route.id)


def collect_stop(
    session: Session,
    route: CollectionRoute,
    stop: RouteStop,
    payload: StopCollectRequest,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> RouteStop:
    """Mark a stop collected and record a real collection record for its bin."""
    now = now or utc_now()
    if route.status != RouteStatus.IN_PROGRESS.value:
        raise PlanningConflict("Route must be IN_PROGRESS before collecting stops")
    if stop.status != StopStatus.PENDING.value:
        raise PlanningConflict(f"Stop {stop.id} is already {stop.status}")
    collected_by = payload.collected_by or (route.crew.name if route.crew is not None else None)
    record = create_manual_collection(
        session,
        stop.bin,
        CollectionCreate(
            collected_at=payload.collected_at,
            fill_after_percentage=payload.fill_after_percentage,
            collected_by=collected_by,
            notes=payload.notes or f"Collected on route {route.route_code}",
        ),
        now=now,
        max_clock_skew_seconds=settings.max_clock_skew_seconds,
        commit=False,
    )
    stop.status = StopStatus.COLLECTED.value
    stop.collected_at = record.collected_at
    stop.collection_record_id = record.id
    session.commit()
    session.refresh(stop)
    return stop


def skip_stop(
    session: Session,
    route: CollectionRoute,
    stop: RouteStop,
    reason: str,
) -> RouteStop:
    if route.status != RouteStatus.IN_PROGRESS.value:
        raise PlanningConflict("Route must be IN_PROGRESS before skipping stops")
    if stop.status != StopStatus.PENDING.value:
        raise PlanningConflict(f"Stop {stop.id} is already {stop.status}")
    stop.status = StopStatus.SKIPPED.value
    stop.skipped_reason = reason
    session.commit()
    session.refresh(stop)
    return stop


def route_stop(session: Session, route: CollectionRoute, stop_id: int) -> RouteStop:
    stop = next((row for row in route.stops if row.id == stop_id), None)
    if stop is None:
        raise PlanningNotFound(f"Stop {stop_id} not found on route {route.id}")
    return stop
