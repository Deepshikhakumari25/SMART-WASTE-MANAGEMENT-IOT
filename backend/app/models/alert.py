"""Alert history and active alert state."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.utils.classification import AlertType

if TYPE_CHECKING:
    from app.models.bin import Bin

_ALERT_TYPE_VALUES = ", ".join(f"'{alert.value}'" for alert in AlertType)


class Alert(Base):
    """An alert lifecycle record.

    ``resolved_at IS NULL`` marks the single active alert for a (bin, type)
    pair. A partial unique index enforces that invariant in PostgreSQL so
    repeated telemetry at the same status cannot create duplicate alerts.
    """

    __tablename__ = "alerts"
    __table_args__ = (
        CheckConstraint(
            f"alert_type IN ({_ALERT_TYPE_VALUES})", name="ck_alerts_alert_type"
        ),
        CheckConstraint(
            "fill_percentage IS NULL OR (fill_percentage >= 0 AND fill_percentage <= 100)",
            name="ck_alerts_fill",
        ),
        Index("ix_alerts_bin_created_at", "bin_id", sa.desc("created_at")),
        Index("ix_alerts_created_at", sa.desc("created_at")),
        Index(
            "uq_alerts_active_bin_type",
            "bin_id",
            "alert_type",
            unique=True,
            postgresql_where=text("resolved_at IS NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bin_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("bins.bin_id", name="fk_alerts_bin_id", ondelete="CASCADE"),
        nullable=False,
    )
    alert_type: Mapped[str] = mapped_column(String(20), nullable=False)
    fill_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    acknowledged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=sa.false()
    )
    acknowledged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    bin: Mapped["Bin"] = relationship(back_populates="alerts")

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Alert {self.bin_id} {self.alert_type} active={self.resolved_at is None}>"
