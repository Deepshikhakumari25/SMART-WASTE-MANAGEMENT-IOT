"""Stale-telemetry detection and OFFLINE state transitions."""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import Bin
from app.services.alerts import apply_offline_alerts
from app.utils.classification import BinStatus, SensorStatus
from app.utils.time import utc_now

logger = logging.getLogger(__name__)


def mark_stale_bins_offline(
    session: Session,
    *,
    now: datetime,
    offline_after_seconds: float,
) -> list[str]:
    """Transition stale bins to OFFLINE and create OFFLINE alerts idempotently.

    A bin is stale when it has reported at least once and ``last_seen_at`` is
    older than the configured timeout. Newly registered bins that have never
    reported stay OFFLINE without an alert. Rows are locked with SKIP LOCKED so
    concurrent API/ingestion transactions are not blocked. Caller commits.
    """
    cutoff = now - timedelta(seconds=offline_after_seconds)
    rows = session.scalars(
        select(Bin)
        .where(
            Bin.active_status.is_(True),
            Bin.last_seen_at.is_not(None),
            Bin.last_seen_at < cutoff,
        )
        .with_for_update(skip_locked=True)
    ).all()

    changed: list[str] = []
    for bin_row in rows:
        already_offline = (
            bin_row.current_status == BinStatus.OFFLINE.value
            and bin_row.current_sensor_status == SensorStatus.NO_DATA.value
        )
        if already_offline:
            continue
        apply_offline_alerts(
            session, bin_row, now=now, offline_after_seconds=offline_after_seconds
        )
        changed.append(bin_row.bin_id)
    return changed


class OfflineMonitor:
    """Periodic asyncio task marking bins with stale telemetry as OFFLINE."""

    def __init__(
        self,
        session_factory: Callable[[], Session],
        settings: Settings,
        *,
        now_fn: Callable[[], datetime] = utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._now = now_fn
        self._lock = threading.Lock()
        self._running = False
        self._last_run_at: datetime | None = None
        self._last_marked = 0

    def run_once(self) -> int:
        now = self._now().astimezone(UTC)
        with self._session_factory() as session:
            changed = mark_stale_bins_offline(
                session,
                now=now,
                offline_after_seconds=self._settings.bin_offline_after_seconds,
            )
            session.commit()
        with self._lock:
            self._last_run_at = now
            self._last_marked = len(changed)
        if changed:
            logger.info(
                "bins_marked_offline",
                extra={"event": "bins_marked_offline", "bins": changed},
            )
        return len(changed)

    async def run(self, stop_event: asyncio.Event) -> None:
        with self._lock:
            self._running = True
        try:
            while not stop_event.is_set():
                try:
                    await asyncio.to_thread(self.run_once)
                except Exception:  # pragma: no cover - resilience loop
                    logger.exception(
                        "offline_monitor_cycle_failed", extra={"event": "offline_monitor_cycle_failed"}
                    )
                try:
                    await asyncio.wait_for(
                        stop_event.wait(), timeout=self._settings.offline_check_interval_seconds
                    )
                except TimeoutError:
                    pass
        finally:
            with self._lock:
                self._running = False

    def status(self) -> dict[str, object]:
        with self._lock:
            return {
                "enabled": self._settings.offline_monitor_enabled,
                "running": self._running,
                "interval_seconds": self._settings.offline_check_interval_seconds,
                "offline_after_seconds": self._settings.bin_offline_after_seconds,
                "last_run_at": self._last_run_at,
                "last_marked_offline": self._last_marked,
            }
