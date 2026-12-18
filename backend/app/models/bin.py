"""Bin registry and current-state table."""

from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.utils.classification import BinStatus, SensorStatus

if TYPE_CHECKING:
    from app.models.alert import Alert
    from app.models.collection import CollectionRecord
    from app.models.reading import BinReading

_BIN_STATUS_VALUES = ", ".join(f"'{status.value}'" for status in BinStatus)
_SENSOR_STATUS_VALUES = ", ".join(f"'{status.value}'" for status in SensorStatus)


class Bin(Base):
    """A registered smart bin and its latest known state."""

    __tablename__ = "bins"
    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_bins_latitude"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="ck_bins_longitude"),
        CheckConstraint("bin_depth_cm > 0 AND bin_depth_cm <= 400", name="ck_bins_depth"),
        CheckConstraint("sensor_min_cm >= 0", name="ck_bins_sensor_min"),
        CheckConstraint("sensor_max_cm > sensor_min_cm", name="ck_bins_sensor_range"),
        CheckConstraint("sensor_min_cm < bin_depth_cm", name="ck_bins_sensor_min_depth"),
        CheckConstraint(
            f"current_status IN ({_BIN_STATUS_VALUES})", name="ck_bins_current_status"
        ),
        CheckConstraint(
            f"current_sensor_status IN ({_SENSOR_STATUS_VALUES})",
            name="ck_bins_current_sensor_status",
        ),
        CheckConstraint(
            "last_threshold_status IS NULL OR last_threshold_status IN "
            "('NORMAL', 'MONITOR', 'ALMOST_FULL', 'CRITICAL')",
            name="ck_bins_last_threshold_status",
        ),
        CheckConstraint(
            "current_fill_percentage IS NULL OR "
            "(current_fill_percentage >= 0 AND current_fill_percentage <= 100)",
            name="ck_bins_current_fill",
        ),
        CheckConstraint(
            "last_distance_cm IS NULL OR last_distance_cm >= 0",
            name="ck_bins_last_distance",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    bin_id: Mapped[str] = mapped_column(String(32), nullable=False, unique=True, index=True)
    location: Mapped[str] = mapped_column(String(255), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    installation_date: Mapped[date] = mapped_column(Date, nullable=False)
    active_status: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa.true()
    )

    # Sensor configuration used for server-side validation of incoming readings.
    bin_depth_cm: Mapped[float] = mapped_column(Float, nullable=False)
    sensor_min_cm: Mapped[float] = mapped_column(Float, nullable=False, default=2.0)
    sensor_max_cm: Mapped[float] = mapped_column(Float, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default=sa.true()
    )

    # Denormalised latest state for fast dashboards and offline detection.
    current_fill_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=BinStatus.OFFLINE.value,
        server_default=BinStatus.OFFLINE.value,
    )
    current_sensor_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default=SensorStatus.UNKNOWN.value,
        server_default=SensorStatus.UNKNOWN.value,
    )
    # Last fill-band status from a valid reading. Kept across OFFLINE periods so
    # reconnecting at the same fill band does not raise a duplicate alert.
    last_threshold_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    last_distance_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_reading_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )

    readings: Mapped[list["BinReading"]] = relationship(
        back_populates="bin", cascade="all, delete-orphan", passive_deletes=True
    )
    alerts: Mapped[list["Alert"]] = relationship(
        back_populates="bin", cascade="all, delete-orphan", passive_deletes=True
    )
    collections: Mapped[list["CollectionRecord"]] = relationship(
        back_populates="bin", cascade="all, delete-orphan", passive_deletes=True
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Bin {self.bin_id} status={self.current_status} fill={self.current_fill_percentage}>"
