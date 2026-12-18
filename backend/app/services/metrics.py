"""Thread-safe ingestion counters exposed through the health endpoint."""

from __future__ import annotations

import threading

OUTCOME_KEYS: tuple[str, ...] = (
    "accepted",
    "historical",
    "duplicate",
    "rejected_invalid",
    "rejected_future",
    "unknown_bin",
    "invalid_topic",
    "device_alert_created",
    "device_alert_deduplicated",
    "device_alert_ignored",
    "processing_error",
)

METRIC_KEYS: tuple[str, ...] = ("received",) + OUTCOME_KEYS


class IngestionMetrics:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {key: 0 for key in METRIC_KEYS}

    def increment(self, key: str, amount: int = 1) -> None:
        if key not in self._counts:
            raise KeyError(f"unknown metric key: {key}")
        with self._lock:
            self._counts[key] += amount

    def record_outcome(self, outcome: str) -> None:
        """Record one handled message outcome (``processing_error`` fallback)."""
        key = outcome if outcome in OUTCOME_KEYS else "processing_error"
        self.increment(key)

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)
