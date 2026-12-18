"""Collection planning: vehicles, crews, schedules, routes and route stops.

A *schedule* is a recurring weekly template (day of week + departure time).
A *route* is one planned run on a date, optionally generated from a schedule,
assigned to a vehicle and crew. Its ordered *stops* reference registered bins
and track collection progress. Route planning never mutates bin readings or
historical collection records; collecting a stop additionally records a normal
``collection_records`` row.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    Time,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.utils.classification import (
    PriorityBand,
    RouteStatus,
    StopStatus,
    VehicleStatus,
)

if TYPE_CHECKING:
    from app.models.bin import Bin
    from app.models.collection import CollectionRecord

_VEHICLE_STATUS_VALUES = ", ".join(f"'{value.value}'" for value in VehicleStatus)
_ROUTE_STATUS_VALUES = ", ".join(f"'{value.value}'" for value in RouteStatus)
_STOP_STATUS_VALUES = ", ".join(f"'{value.value}'" for value in StopStatus)
_PRIORITY_BAND_VALUES = ", ".join(f"'{value.value}'" for value in PriorityBand)


class Vehicle(Base):
    """A collection vehicle (optionally with a depot used as route start)."""

    __tablename__ = "vehicles"
    __table_args__ = (
        CheckConstraint(f"status IN ({_VEHICLE_STATUS_VALUES})", name="ck_vehicles_status"),
        CheckConstraint("capacity_kg IS NULL OR capacity_kg > 0", name="ck_vehicles_capacity"),
        CheckConstraint(
            "depot_latitude IS NULL OR (depot_latitude >= -90 AND depot_latitude <= 90)",
            name="ck_vehicles_depot_latitude",
        ),
        CheckConstraint(
            "depot_longitude IS NULL OR (depot_longitude >= -180 AND depot_longitude <= 180)",
            name="ck_vehicles_depot_longitude",
        ),
        CheckConstraint(
            "(depot_latitude IS NULL) = (depot_longitude IS NULL)",
            name="ck_vehicles_depot_pair",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vehicle_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    capacity_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=VehicleStatus.AVAILABLE.value,
        server_default=VehicleStatus.AVAILABLE.value,
    )
    depot_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    depot_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    routes: Mapped[list["CollectionRoute"]] = relationship(back_populates="vehicle")
    schedules: Mapped[list["CollectionSchedule"]] = relationship(back_populates="vehicle")


class Crew(Base):
    """A collection crew that can be assigned to routes."""

    __tablename__ = "crews"
    __table_args__ = (Index("ix_crews_active", "active"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    crew_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    lead_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa.true()
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    routes: Mapped[list["CollectionRoute"]] = relationship(back_populates="crew")
    schedules: Mapped[list["CollectionSchedule"]] = relationship(back_populates="crew")


class CollectionSchedule(Base):
    """Recurring weekly collection plan (template for generating routes)."""

    __tablename__ = "collection_schedules"
    __table_args__ = (
        CheckConstraint("day_of_week >= 0 AND day_of_week <= 6", name="ck_schedules_day_of_week"),
        Index("ix_collection_schedules_active_day", "active", "day_of_week"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False)
    departure_time: Mapped[time] = mapped_column(Time, nullable=False)
    vehicle_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True
    )
    crew_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("crews.id", ondelete="SET NULL"), nullable=True
    )
    active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa.true()
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    vehicle: Mapped[Vehicle | None] = relationship(back_populates="schedules")
    crew: Mapped[Crew | None] = relationship(back_populates="schedules")
    routes: Mapped[list["CollectionRoute"]] = relationship(back_populates="schedule")


class CollectionRoute(Base):
    """One planned collection run with an ordered list of stops."""

    __tablename__ = "collection_routes"
    __table_args__ = (
        CheckConstraint(f"status IN ({_ROUTE_STATUS_VALUES})", name="ck_collection_routes_status"),
        CheckConstraint(
            "total_distance_km IS NULL OR total_distance_km >= 0",
            name="ck_collection_routes_distance",
        ),
        CheckConstraint(
            "estimated_duration_minutes IS NULL OR estimated_duration_minutes >= 0",
            name="ck_collection_routes_duration",
        ),
        Index("ix_collection_routes_status_scheduled", "status", "scheduled_for"),
        Index("ix_collection_routes_created_at", sa.desc("created_at")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    route_code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    schedule_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("collection_schedules.id", ondelete="SET NULL"), nullable=True
    )
    vehicle_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("vehicles.id", ondelete="SET NULL"), nullable=True
    )
    crew_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("crews.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=RouteStatus.PLANNED.value,
        server_default=RouteStatus.PLANNED.value,
    )
    optimization_method: Mapped[str] = mapped_column(
        String(40), nullable=False, default="nearest_neighbor_2opt"
    )
    distance_method: Mapped[str] = mapped_column(
        String(20), nullable=False, default="haversine"
    )
    total_distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_duration_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    schedule: Mapped[CollectionSchedule | None] = relationship(back_populates="routes")
    vehicle: Mapped[Vehicle | None] = relationship(back_populates="routes")
    crew: Mapped[Crew | None] = relationship(back_populates="routes")
    stops: Mapped[list["RouteStop"]] = relationship(
        back_populates="route",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="RouteStop.sequence",
    )


class RouteStop(Base):
    """One bin in a route, with planning-time priority and collection state."""

    __tablename__ = "route_stops"
    __table_args__ = (
        UniqueConstraint("route_id", "bin_id", name="uq_route_stops_route_bin"),
        UniqueConstraint("route_id", "sequence", name="uq_route_stops_route_sequence"),
        CheckConstraint("sequence >= 1", name="ck_route_stops_sequence"),
        CheckConstraint(
            "priority_score >= 0 AND priority_score <= 100", name="ck_route_stops_priority"
        ),
        CheckConstraint(
            f"priority_band IN ({_PRIORITY_BAND_VALUES})", name="ck_route_stops_priority_band"
        ),
        CheckConstraint(
            "fill_at_planning IS NULL OR (fill_at_planning >= 0 AND fill_at_planning <= 100)",
            name="ck_route_stops_fill",
        ),
        CheckConstraint(f"status IN ({_STOP_STATUS_VALUES})", name="ck_route_stops_status"),
        CheckConstraint(
            "leg_distance_km IS NULL OR leg_distance_km >= 0", name="ck_route_stops_leg_distance"
        ),
        Index("ix_route_stops_bin_id", "bin_id"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    route_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("collection_routes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # RESTRICT: a bin with route history cannot be hard-deleted, preserving history.
    bin_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("bins.bin_id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence: Mapped[int] = mapped_column(Integer, nullable=False)
    priority_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    priority_band: Mapped[str] = mapped_column(
        String(20), nullable=False, default=PriorityBand.LOW.value
    )
    fill_at_planning: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=StopStatus.PENDING.value,
        server_default=StopStatus.PENDING.value,
    )
    leg_distance_km: Mapped[float | None] = mapped_column(Float, nullable=True)
    collected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    skipped_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    collection_record_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("collection_records.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    route: Mapped[CollectionRoute] = relationship(back_populates="stops")
    bin: Mapped["Bin"] = relationship()
    collection_record: Mapped["CollectionRecord | None"] = relationship()
