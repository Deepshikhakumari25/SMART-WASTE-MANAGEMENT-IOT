"""Bin emptying / collection records."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

if TYPE_CHECKING:
    from app.models.bin import Bin


class CollectionRecord(Base):
    """A recorded collection event (manual API entry or telemetry-detected reset)."""

    __tablename__ = "collection_records"
    __table_args__ = (
        CheckConstraint(
            "fill_before_percentage IS NULL OR "
            "(fill_before_percentage >= 0 AND fill_before_percentage <= 100)",
            name="ck_collection_records_fill_before",
        ),
        CheckConstraint(
            "fill_after_percentage IS NULL OR "
            "(fill_after_percentage >= 0 AND fill_after_percentage <= 100)",
            name="ck_collection_records_fill_after",
        ),
        CheckConstraint(
            "source IN ('manual', 'telemetry_detected')",
            name="ck_collection_records_source",
        ),
        Index("ix_collection_records_bin_collected_at", "bin_id", "collected_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    bin_id: Mapped[str] = mapped_column(
        String(32),
        ForeignKey("bins.bin_id", name="fk_collection_records_bin_id", ondelete="CASCADE"),
        nullable=False,
    )
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fill_before_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    fill_after_percentage: Mapped[float | None] = mapped_column(Float, nullable=True)
    collected_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    bin: Mapped["Bin"] = relationship(back_populates="collections")

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<CollectionRecord {self.bin_id} at={self.collected_at} source={self.source}>"
