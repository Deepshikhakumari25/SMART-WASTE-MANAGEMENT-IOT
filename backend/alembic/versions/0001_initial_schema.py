"""initial schema

Revision ID: 0001_initial_schema
Revises:
Create Date: 2026-12-17
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial_schema"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

BIN_STATUS_VALUES = "'NORMAL', 'MONITOR', 'ALMOST_FULL', 'CRITICAL', 'OFFLINE'"
SENSOR_STATUS_VALUES = (
    "'OK', 'ERROR', 'NO_ECHO', 'OUT_OF_RANGE', 'TIMEOUT', 'NO_DATA', 'UNKNOWN'"
)
ALERT_TYPE_VALUES = "'MONITOR', 'ALMOST_FULL', 'CRITICAL', 'OFFLINE', 'SENSOR_ERROR'"


def upgrade() -> None:
    op.create_table(
        "bins",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("bin_id", sa.String(length=32), nullable=False),
        sa.Column("location", sa.String(length=255), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("installation_date", sa.Date(), nullable=False),
        sa.Column(
            "active_status", sa.Boolean(), server_default=sa.true(), nullable=False
        ),
        sa.Column("bin_depth_cm", sa.Float(), nullable=False),
        sa.Column("sensor_min_cm", sa.Float(), nullable=False),
        sa.Column("sensor_max_cm", sa.Float(), nullable=False),
        sa.Column("is_simulated", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("current_fill_percentage", sa.Float(), nullable=True),
        sa.Column(
            "current_status",
            sa.String(length=20),
            server_default="OFFLINE",
            nullable=False,
        ),
        sa.Column(
            "current_sensor_status",
            sa.String(length=20),
            server_default="UNKNOWN",
            nullable=False,
        ),
        sa.Column("last_threshold_status", sa.String(length=20), nullable=True),
        sa.Column("last_distance_cm", sa.Float(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_reading_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "latitude >= -90 AND latitude <= 90", name="ck_bins_latitude"
        ),
        sa.CheckConstraint(
            "longitude >= -180 AND longitude <= 180", name="ck_bins_longitude"
        ),
        sa.CheckConstraint(
            "bin_depth_cm > 0 AND bin_depth_cm <= 400", name="ck_bins_depth"
        ),
        sa.CheckConstraint("sensor_min_cm >= 0", name="ck_bins_sensor_min"),
        sa.CheckConstraint(
            "sensor_max_cm > sensor_min_cm", name="ck_bins_sensor_range"
        ),
        sa.CheckConstraint(
            "sensor_min_cm < bin_depth_cm", name="ck_bins_sensor_min_depth"
        ),
        sa.CheckConstraint(
            f"current_status IN ({BIN_STATUS_VALUES})", name="ck_bins_current_status"
        ),
        sa.CheckConstraint(
            f"current_sensor_status IN ({SENSOR_STATUS_VALUES})",
            name="ck_bins_current_sensor_status",
        ),
        sa.CheckConstraint(
            "last_threshold_status IS NULL OR last_threshold_status IN "
            "('NORMAL', 'MONITOR', 'ALMOST_FULL', 'CRITICAL')",
            name="ck_bins_last_threshold_status",
        ),
        sa.CheckConstraint(
            "current_fill_percentage IS NULL OR "
            "(current_fill_percentage >= 0 AND current_fill_percentage <= 100)",
            name="ck_bins_current_fill",
        ),
        sa.CheckConstraint(
            "last_distance_cm IS NULL OR last_distance_cm >= 0",
            name="ck_bins_last_distance",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_bins_bin_id", "bins", ["bin_id"], unique=True)

    op.create_table(
        "bin_readings",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("bin_id", sa.String(length=32), nullable=False),
        sa.Column("distance_cm", sa.Float(), nullable=True),
        sa.Column("raw_distance_cm", sa.Float(), nullable=True),
        sa.Column("fill_percentage", sa.Float(), nullable=True),
        sa.Column("temperature", sa.Float(), nullable=True),
        sa.Column("humidity", sa.Float(), nullable=True),
        sa.Column("sensor_status", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("message_key", sa.String(length=64), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "distance_cm IS NULL OR (distance_cm >= 0 AND distance_cm <= 400)",
            name="ck_bin_readings_distance",
        ),
        sa.CheckConstraint(
            "raw_distance_cm IS NULL OR (raw_distance_cm >= 0 AND raw_distance_cm <= 400)",
            name="ck_bin_readings_raw_distance",
        ),
        sa.CheckConstraint(
            "fill_percentage IS NULL OR (fill_percentage >= 0 AND fill_percentage <= 100)",
            name="ck_bin_readings_fill",
        ),
        sa.CheckConstraint(
            "temperature IS NULL OR (temperature >= -50 AND temperature <= 125)",
            name="ck_bin_readings_temperature",
        ),
        sa.CheckConstraint(
            "humidity IS NULL OR (humidity >= 0 AND humidity <= 100)",
            name="ck_bin_readings_humidity",
        ),
        sa.CheckConstraint(
            f"status IN ({BIN_STATUS_VALUES})", name="ck_bin_readings_status"
        ),
        sa.CheckConstraint(
            f"sensor_status IN ({SENSOR_STATUS_VALUES})",
            name="ck_bin_readings_sensor_status",
        ),
        sa.ForeignKeyConstraint(
            ["bin_id"], ["bins.bin_id"], name="fk_bin_readings_bin_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("message_key", name="uq_bin_readings_message_key"),
    )
    op.create_index(
        "ix_bin_readings_bin_recorded_at",
        "bin_readings",
        ["bin_id", sa.text("recorded_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_bin_readings_recorded_at", "bin_readings", ["recorded_at"], unique=False
    )
    op.create_index(
        "ix_bin_readings_bin_status", "bin_readings", ["bin_id", "sensor_status"], unique=False
    )

    op.create_table(
        "alerts",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("bin_id", sa.String(length=32), nullable=False),
        sa.Column("alert_type", sa.String(length=20), nullable=False),
        sa.Column("fill_percentage", sa.Float(), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "acknowledged", sa.Boolean(), server_default=sa.false(), nullable=False
        ),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            f"alert_type IN ({ALERT_TYPE_VALUES})", name="ck_alerts_alert_type"
        ),
        sa.CheckConstraint(
            "fill_percentage IS NULL OR (fill_percentage >= 0 AND fill_percentage <= 100)",
            name="ck_alerts_fill",
        ),
        sa.ForeignKeyConstraint(
            ["bin_id"], ["bins.bin_id"], name="fk_alerts_bin_id", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_alerts_bin_created_at",
        "alerts",
        ["bin_id", sa.text("created_at DESC")],
        unique=False,
    )
    op.create_index(
        "ix_alerts_created_at", "alerts", [sa.text("created_at DESC")], unique=False
    )
    op.create_index(
        "uq_alerts_active_bin_type",
        "alerts",
        ["bin_id", "alert_type"],
        unique=True,
        postgresql_where=sa.text("resolved_at IS NULL"),
    )

    op.create_table(
        "collection_records",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("bin_id", sa.String(length=32), nullable=False),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("fill_before_percentage", sa.Float(), nullable=True),
        sa.Column("fill_after_percentage", sa.Float(), nullable=True),
        sa.Column("collected_by", sa.String(length=100), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "fill_before_percentage IS NULL OR "
            "(fill_before_percentage >= 0 AND fill_before_percentage <= 100)",
            name="ck_collection_records_fill_before",
        ),
        sa.CheckConstraint(
            "fill_after_percentage IS NULL OR "
            "(fill_after_percentage >= 0 AND fill_after_percentage <= 100)",
            name="ck_collection_records_fill_after",
        ),
        sa.CheckConstraint(
            "source IN ('manual', 'telemetry_detected')",
            name="ck_collection_records_source",
        ),
        sa.ForeignKeyConstraint(
            ["bin_id"],
            ["bins.bin_id"],
            name="fk_collection_records_bin_id",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_collection_records_bin_collected_at",
        "collection_records",
        ["bin_id", "collected_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_collection_records_bin_collected_at", table_name="collection_records"
    )
    op.drop_table("collection_records")

    op.drop_index("uq_alerts_active_bin_type", table_name="alerts")
    op.drop_index("ix_alerts_created_at", table_name="alerts")
    op.drop_index("ix_alerts_bin_created_at", table_name="alerts")
    op.drop_table("alerts")

    op.drop_index("ix_bin_readings_bin_status", table_name="bin_readings")
    op.drop_index("ix_bin_readings_recorded_at", table_name="bin_readings")
    op.drop_index("ix_bin_readings_bin_recorded_at", table_name="bin_readings")
    op.drop_table("bin_readings")

    op.drop_index("ix_bins_bin_id", table_name="bins")
    op.drop_table("bins")
