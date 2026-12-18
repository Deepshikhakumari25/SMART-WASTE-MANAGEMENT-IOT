"""Collection planning API: vehicles, crews, schedules, routes and stops."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.models import CollectionRoute, CollectionSchedule, Crew, RouteStop, User, Vehicle
from app.schemas.collection_planning import (
    CrewCreate,
    CrewOut,
    CrewUpdate,
    RouteCreate,
    RouteDetailOut,
    RouteOut,
    RouteStopOut,
    RouteUpdate,
    ScheduleCreate,
    ScheduleOut,
    ScheduleUpdate,
    StopCollectRequest,
    StopSkipRequest,
    VehicleCreate,
    VehicleOut,
    VehicleUpdate,
)
from app.services import collection_planning as planning
from app.security.dependencies import require_admin, require_operator
from app.utils.classification import (
    BinStatus,
    PriorityBand,
    RouteStatus,
    StopStatus,
    VehicleStatus,
)

router = APIRouter(tags=["collection planning"])


def _entity_id(description: str = "Numeric entity identifier") -> Path:
    """Fresh Path field per parameter (a shared FieldInfo would be rebound)."""
    return Path(gt=0, description=description)


def _aware_query(value: datetime | None, name: str) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"{name} must include a timezone offset",
        )
    return value.astimezone(UTC)


def _stop_out(stop: RouteStop) -> RouteStopOut:
    return RouteStopOut(
        id=stop.id,
        sequence=stop.sequence,
        bin_id=stop.bin_id,
        location=stop.bin.location,
        latitude=stop.bin.latitude,
        longitude=stop.bin.longitude,
        priority_score=stop.priority_score,
        priority_band=PriorityBand(stop.priority_band),
        fill_at_planning=stop.fill_at_planning,
        current_fill_percentage=stop.bin.current_fill_percentage,
        current_status=BinStatus(stop.bin.current_status),
        status=StopStatus(stop.status),
        leg_distance_km=stop.leg_distance_km,
        collected_at=stop.collected_at,
        skipped_reason=stop.skipped_reason,
        collection_record_id=stop.collection_record_id,
    )


def _route_out(route: CollectionRoute) -> RouteOut:
    stops = route.stops
    return RouteOut(
        id=route.id,
        route_code=route.route_code,
        name=route.name,
        scheduled_for=route.scheduled_for,
        status=RouteStatus(route.status),
        schedule_id=route.schedule_id,
        vehicle_id=route.vehicle_id,
        vehicle_code=route.vehicle.vehicle_code if route.vehicle is not None else None,
        crew_id=route.crew_id,
        crew_name=route.crew.name if route.crew is not None else None,
        stop_count=len(stops),
        pending_stops=sum(1 for stop in stops if stop.status == StopStatus.PENDING.value),
        collected_stops=sum(1 for stop in stops if stop.status == StopStatus.COLLECTED.value),
        skipped_stops=sum(1 for stop in stops if stop.status == StopStatus.SKIPPED.value),
        total_distance_km=route.total_distance_km,
        estimated_duration_minutes=route.estimated_duration_minutes,
        optimization_method=route.optimization_method,
        distance_method=route.distance_method,
        notes=route.notes,
        started_at=route.started_at,
        completed_at=route.completed_at,
        created_at=route.created_at,
    )


def _route_detail(route: CollectionRoute) -> RouteDetailOut:
    base = _route_out(route)
    return RouteDetailOut(**base.model_dump(), stops=[_stop_out(stop) for stop in route.stops])


# -------------------------------------------------------------------- vehicles
@router.get("/vehicles", response_model=list[VehicleOut], summary="List collection vehicles")
def list_vehicles(
    vehicle_status: VehicleStatus | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[VehicleOut]:
    statement = select(Vehicle).order_by(Vehicle.vehicle_code)
    if vehicle_status is not None:
        statement = statement.where(Vehicle.status == vehicle_status.value)
    return [VehicleOut.model_validate(row) for row in db.scalars(statement).all()]


@router.post(
    "/vehicles",
    response_model=VehicleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a collection vehicle",
)
def create_vehicle(
    payload: VehicleCreate,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> VehicleOut:
    return VehicleOut.model_validate(planning.create_vehicle(db, payload))


@router.patch(
    "/vehicles/{vehicle_id}",
    response_model=VehicleOut,
    summary="Update a vehicle (status, depot, capacity, notes)",
)
def update_vehicle(
    payload: VehicleUpdate,
    vehicle_id: int = _entity_id(),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> VehicleOut:
    vehicle = planning.get_vehicle(db, vehicle_id)
    return VehicleOut.model_validate(planning.update_vehicle(db, vehicle, payload))


# ----------------------------------------------------------------------- crews
@router.get("/crews", response_model=list[CrewOut], summary="List collection crews")
def list_crews(
    active: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[CrewOut]:
    statement = select(Crew).order_by(Crew.crew_code)
    if active is not None:
        statement = statement.where(Crew.active.is_(active))
    return [CrewOut.model_validate(row) for row in db.scalars(statement).all()]


@router.post(
    "/crews",
    response_model=CrewOut,
    status_code=status.HTTP_201_CREATED,
    summary="Register a collection crew",
)
def create_crew(
    payload: CrewCreate,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CrewOut:
    return CrewOut.model_validate(planning.create_crew(db, payload))


@router.patch(
    "/crews/{crew_id}",
    response_model=CrewOut,
    summary="Update a crew",
)
def update_crew(
    payload: CrewUpdate,
    crew_id: int = _entity_id(),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> CrewOut:
    crew = planning.get_crew(db, crew_id)
    return CrewOut.model_validate(planning.update_crew(db, crew, payload))


# ------------------------------------------------------------------- schedules
@router.get(
    "/collection-schedules",
    response_model=list[ScheduleOut],
    summary="List recurring collection schedules",
)
def list_schedules(
    active: bool | None = Query(default=None),
    db: Session = Depends(get_db),
) -> list[ScheduleOut]:
    statement = select(CollectionSchedule).order_by(
        CollectionSchedule.day_of_week, CollectionSchedule.departure_time, CollectionSchedule.id
    )
    if active is not None:
        statement = statement.where(CollectionSchedule.active.is_(active))
    return [ScheduleOut.model_validate(row) for row in db.scalars(statement).all()]


@router.post(
    "/collection-schedules",
    response_model=ScheduleOut,
    status_code=status.HTTP_201_CREATED,
    summary="Create a recurring collection schedule",
)
def create_schedule(
    payload: ScheduleCreate,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ScheduleOut:
    return ScheduleOut.model_validate(planning.create_schedule(db, payload))


@router.patch(
    "/collection-schedules/{schedule_id}",
    response_model=ScheduleOut,
    summary="Update a schedule (including deactivating it)",
)
def update_schedule(
    payload: ScheduleUpdate,
    schedule_id: int = _entity_id(),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> ScheduleOut:
    schedule = planning.get_schedule(db, schedule_id)
    return ScheduleOut.model_validate(planning.update_schedule(db, schedule, payload))


@router.post(
    "/collection-schedules/{schedule_id}/routes",
    response_model=RouteDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Materialise the next occurrence of a schedule into a planned route",
)
def create_route_from_schedule(
    schedule_id: int = _entity_id(),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> RouteDetailOut:
    schedule = planning.get_schedule(db, schedule_id)
    route = planning.create_route_from_schedule(db, schedule, get_settings())
    return _route_detail(route)


# ---------------------------------------------------------------------- routes
@router.get(
    "/collection-routes",
    response_model=list[RouteOut],
    summary="List planned, active and historical routes",
)
def list_routes(
    route_status: RouteStatus | None = Query(default=None, alias="status"),
    scheduled_from: datetime | None = Query(default=None),
    scheduled_to: datetime | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> list[RouteOut]:
    routes = planning.list_routes(
        db,
        status_filter=route_status,
        scheduled_from=_aware_query(scheduled_from, "scheduled_from"),
        scheduled_to=_aware_query(scheduled_to, "scheduled_to"),
        limit=limit,
    )
    return [_route_out(route) for route in routes]


@router.post(
    "/collection-routes",
    response_model=RouteDetailOut,
    status_code=status.HTTP_201_CREATED,
    summary="Plan and optimise a collection route",
)
def create_route(
    payload: RouteCreate,
    _: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> RouteDetailOut:
    route = planning.create_route(db, payload, get_settings())
    return _route_detail(route)


@router.get(
    "/collection-routes/{route_id}",
    response_model=RouteDetailOut,
    summary="Get a route with ordered stops",
)
def get_route(route_id: int = _entity_id(), db: Session = Depends(get_db)) -> RouteDetailOut:
    return _route_detail(planning.get_route(db, route_id))


@router.patch(
    "/collection-routes/{route_id}",
    response_model=RouteDetailOut,
    summary="Update assignments, schedule or status of a route",
)
def update_route(
    payload: RouteUpdate,
    route_id: int = _entity_id(),
    _: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> RouteDetailOut:
    route = planning.get_route(db, route_id)
    return _route_detail(planning.update_route(db, route, payload))


@router.post(
    "/collection-routes/{route_id}/stops/{stop_id}/collect",
    response_model=RouteStopOut,
    summary="Mark a stop collected and record the collection",
)
def collect_stop(
    payload: StopCollectRequest,
    route_id: int = _entity_id(),
    stop_id: int = _entity_id(),
    _: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> RouteStopOut:
    route = planning.get_route(db, route_id)
    stop = planning.route_stop(db, route, stop_id)
    updated = planning.collect_stop(db, route, stop, payload, get_settings())
    return _stop_out(updated)


@router.post(
    "/collection-routes/{route_id}/stops/{stop_id}/skip",
    response_model=RouteStopOut,
    summary="Skip a stop with a reason",
)
def skip_stop(
    payload: StopSkipRequest,
    route_id: int = _entity_id(),
    stop_id: int = _entity_id(),
    _: User = Depends(require_operator),
    db: Session = Depends(get_db),
) -> RouteStopOut:
    route = planning.get_route(db, route_id)
    stop = planning.route_stop(db, route, stop_id)
    updated = planning.skip_stop(db, route, stop, payload.reason)
    return _stop_out(updated)
