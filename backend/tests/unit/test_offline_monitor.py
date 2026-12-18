"""Tests for stale-telemetry detection and OFFLINE transitions."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.models import Alert, Bin
from app.services.alerts import apply_valid_reading_alerts
from app.services.offline_monitor import OfflineMonitor, mark_stale_bins_offline
from app.utils.classification import BinStatus
from tests.helpers import create_bin

NOW = datetime(2026, 12, 17, 12, 0, tzinfo=UTC)


def active_types(session, bin_id: str = "BIN001") -> list[str]:
    session.expire_all()
    return list(
        session.scalars(
            select(Alert.alert_type)
            .where(Alert.bin_id == bin_id, Alert.resolved_at.is_(None))
            .order_by(Alert.id)
        ).all()
    )


def make_live_bin(session, bin_id: str = "BIN001", *, seconds_ago: float, **overrides) -> Bin:
    values = {
        "current_status": "CRITICAL",
        "current_sensor_status": "OK",
        "current_fill_percentage": 92.0,
        "last_distance_cm": 2.4,
        "last_threshold_status": "CRITICAL",
        "last_seen_at": NOW - timedelta(seconds=seconds_ago),
        "last_reading_at": NOW - timedelta(seconds=seconds_ago),
    }
    values.update(overrides)
    return create_bin(session, bin_id, **values)


class TestStaleBinMarking:
    def test_stale_bin_is_marked_offline_and_alerted_while_critical_alert_stays(self, db_session):
        bin_row = make_live_bin(db_session, seconds_ago=31)
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.CRITICAL, 92.0, NOW - timedelta(seconds=31))
        db_session.commit()

        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == ["BIN001"]

        db_session.refresh(bin_row)
        assert bin_row.current_status == "OFFLINE"
        assert bin_row.current_sensor_status == "NO_DATA"
        assert bin_row.last_threshold_status == "CRITICAL"
        assert bin_row.current_fill_percentage == 92.0  # last known fill survives for context
        assert active_types(db_session) == ["CRITICAL", "OFFLINE"]

    def test_fresh_bin_is_not_marked_offline(self, db_session):
        bin_row = make_live_bin(db_session, seconds_ago=5)
        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == []
        db_session.refresh(bin_row)
        assert bin_row.current_status == "CRITICAL"
        assert active_types(db_session) == []

    def test_cutoff_is_strictly_older_than_timeout(self, db_session):
        make_live_bin(db_session, "BIN001", seconds_ago=30)  # exactly at cutoff: fresh enough
        make_live_bin(db_session, "BIN002", seconds_ago=30.001)  # just older: stale
        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == ["BIN002"]

    def test_bin_that_never_reported_is_left_untouched_without_alert(self, db_session):
        bin_row = create_bin(
            db_session,
            current_status="OFFLINE",
            current_sensor_status="UNKNOWN",
            last_seen_at=None,
        )
        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == []
        assert active_types(db_session) == []
        db_session.refresh(bin_row)
        assert bin_row.current_sensor_status == "UNKNOWN"

    def test_already_offline_no_data_bin_is_not_processed_again(self, db_session):
        make_live_bin(
            db_session,
            current_status="OFFLINE",
            current_sensor_status="NO_DATA",
            current_fill_percentage=None,
            seconds_ago=120,
        )
        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == []
        assert active_types(db_session) == []

    def test_sensor_error_bin_going_stale_resolves_sensor_error_and_raises_offline(self, db_session):
        bin_row = make_live_bin(
            db_session,
            seconds_ago=60,
            current_status="OFFLINE",
            current_sensor_status="NO_ECHO",
            current_fill_percentage=None,
            last_threshold_status="MONITOR",
        )
        apply_valid_reading_alerts(db_session, bin_row, BinStatus.MONITOR, 60.0, NOW - timedelta(minutes=5))
        bin_row.current_status = "OFFLINE"
        bin_row.current_sensor_status = "NO_ECHO"
        from app.services.alerts import apply_sensor_error_alerts

        apply_sensor_error_alerts(db_session, bin_row, "NO_ECHO", NOW - timedelta(seconds=60))
        db_session.commit()
        assert sorted(active_types(db_session)) == ["MONITOR", "SENSOR_ERROR"]

        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == ["BIN001"]
        assert sorted(active_types(db_session)) == ["MONITOR", "OFFLINE"]
        db_session.refresh(bin_row)
        assert bin_row.current_sensor_status == "NO_DATA"

    def test_inactive_bins_are_not_marked(self, db_session):
        make_live_bin(db_session, active_status=False, seconds_ago=300)
        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert changed == []

    def test_multiple_stale_bins_are_handled(self, db_session):
        make_live_bin(db_session, "BIN001", seconds_ago=40)
        make_live_bin(db_session, "BIN002", seconds_ago=50)
        make_live_bin(db_session, "BIN003", seconds_ago=2)
        changed = mark_stale_bins_offline(db_session, now=NOW, offline_after_seconds=30)
        db_session.commit()
        assert sorted(changed) == ["BIN001", "BIN002"]


class TestOfflineMonitor:
    def test_run_once_marks_stale_bins_and_updates_status(self, session_factory, settings, db_session):
        make_live_bin(db_session, seconds_ago=settings.bin_offline_after_seconds + 5)
        monitor = OfflineMonitor(session_factory, settings, now_fn=lambda: NOW)
        assert monitor.status()["last_run_at"] is None
        assert monitor.status()["running"] is False

        assert monitor.run_once() == 1
        status = monitor.status()
        assert status["last_run_at"] == NOW
        assert status["last_marked_offline"] == 1
        assert status["offline_after_seconds"] == settings.bin_offline_after_seconds

        # Second pass: nothing left to mark.
        assert monitor.run_once() == 0
        assert monitor.status()["last_marked_offline"] == 0

    def test_run_loop_processes_and_stops_cleanly(self, session_factory, settings, db_session):
        make_live_bin(db_session, seconds_ago=settings.bin_offline_after_seconds + 5)
        monitor = OfflineMonitor(session_factory, settings, now_fn=lambda: NOW)

        async def scenario() -> None:
            stop = asyncio.Event()
            task = asyncio.create_task(monitor.run(stop))
            for _ in range(100):
                if monitor.status()["last_run_at"] is not None:
                    break
                await asyncio.sleep(0.01)
            assert monitor.status()["running"] is True
            stop.set()
            await asyncio.wait_for(task, timeout=2.0)

        asyncio.run(scenario())
        assert monitor.status()["running"] is False
        assert monitor.status()["last_marked_offline"] == 1
