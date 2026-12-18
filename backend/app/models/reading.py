"""Time-series sensor readings."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.utils.classification import BinStatus, SensorStatus

if TYPE_CHECKING:
    from app.models.bin import Bin

_BIN_STATUS_VALUES = ", ".join(f"'{status.value}'" for status in BinStatus)
_SENSOR_STATUS_VALUES = ", ".join(f"'{status.value}'" for status in SensorStatus)


class BinReading(Base):
    """One accepted telemetry message (valid measurement or sensor-error event)."""

    __tablename__ = "bin_readings"
    __table_args__ = (
        UniqueConstraint("message_key", name="uq_bin_readings_message_key"),
        CheckConstraint(
            "distance_cm IS NULL OR (distance_cm >= 0 AND distance_cm <= 400)",
            name="ck_bin_readings_distance",
        ),
        CheckConstraint(
            "raw_distance_cm IS NULL OR (raw_distance_cm >= 0 AND raw_distance_cm <= 400)",
            name="ck_bin_readings_raw_distance",
        ),
        CheckConstraint(
            "fill_percentage IS NULL OR (fill_percentage >= 0 AND fill_percentage <= 100)",
            name="ck_bin_readings_fill",
        ),
        CheckConstraint(
            "temperature IS NULL OR (temperature >= -50 AND temperature <= 125)",
            name="ck_bin_readings_temperature",
        ),
        CheckConstraint(
            "humidity IS NULL OR (humidity >= 0 AND humidity <= 100)",
            name="ck_bin_readings_humidity",
        ),
        CheckConstraint(
            f"status IN ({_BIN_STATUS_VALUES})", name="ck_bin_readings_status"
        ),
        CheckConstraint(
            f"sensor_status IN ({_SENSOR_STATUS_VALUES})",
            name="ck_bin_readings_sensor_status",
        ),
        Index("ix_bin_readings_bin_recorded_at", "bin_id", sa.desc("recorded_at")),
        Index("ix_bin_readings_recorded_at", "recorded_at"),
        Index("ix_bin_readings_bin_status", "bin_id", "sensor_status"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bin_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("bins.bin_id", name="fk_bin_readings_bin_id", ondelete="CASCADE"),
        nullable=False,
    )
    # Filtered distance used for the fill calculation (NULL for error events).
    distance_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Last raw distance from the payload before rolling median filtering.
    raw_distance_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    fill_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    temperature: Mapped[float | None] = mapped_column(Float, nullable=True)
    humidity: Mapped[float | None] = mapped_column(Float, nullable=True)
    sensor_status: Mapped[str] = mapped_column(String(20), nullable=False)
    # Portal/operational status at the moment the reading was processed.
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    # Deterministic deduplication key derived from message_id or payload hash.
    message_key: Mapped[str] = mapped_column(String(64), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    bin: Mapped["Bin"] = relationship(back_populates="readings")

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<BinReading {self.bin_id} {self.status} fill={self.fill_percentage} at={self.recorded_at}>"
