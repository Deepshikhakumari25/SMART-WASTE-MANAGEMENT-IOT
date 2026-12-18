"""Domain enums, fill-level thresholds and status classification."""

from __future__ import annotations

import math
from enum import Enum


class BinStatus(str, Enum):
    NORMAL = "NORMAL"
    MONITOR = "MONITOR"
    ALMOST_FULL = "ALMOST_FULL"
    CRITICAL = "CRITICAL"
    OFFLINE = "OFFLINE"


class SensorStatus(str, Enum):
    OK = "OK"
    ERROR = "ERROR"
    NO_ECHO = "NO_ECHO"
    OUT_OF_RANGE = "OUT_OF_RANGE"
    TIMEOUT = "TIMEOUT"
    NO_DATA = "NO_DATA"
    UNKNOWN = "UNKNOWN"


class AlertType(str, Enum):
    MONITOR = "MONITOR"
    ALMOST_FULL = "ALMOST_FULL"
    CRITICAL = "CRITICAL"
    OFFLINE = "OFFLINE"
    SENSOR_ERROR = "SENSOR_ERROR"


class CollectionSource(str, Enum):
    MANUAL = "manual"
    TELEMETRY_DETECTED = "telemetry_detected"


class UserRole(str, Enum):
    ADMIN = "ADMIN"
    OPERATOR = "OPERATOR"
    VIEWER = "VIEWER"


class VehicleStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    IN_USE = "IN_USE"
    MAINTENANCE = "MAINTENANCE"


class RouteStatus(str, Enum):
    PLANNED = "PLANNED"
    IN_PROGRESS = "IN_PROGRESS"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class StopStatus(str, Enum):
    PENDING = "PENDING"
    COLLECTED = "COLLECTED"
    SKIPPED = "SKIPPED"


class PriorityBand(str, Enum):
    URGENT = "URGENT"
    HIGH = "HIGH"
    MEDIUM = "MEDIUM"
    LOW = "LOW"


# (status, lower bound inclusive, upper bound exclusive)
FILL_BANDS: tuple[tuple[BinStatus, float, float], ...] = (
    (BinStatus.NORMAL, 0.0, 50.0),
    (BinStatus.MONITOR, 50.0, 80.0),
    (BinStatus.ALMOST_FULL, 80.0, 90.0),
    (BinStatus.CRITICAL, 90.0, 100.0001),
)

THRESHOLD_STATUSES: tuple[BinStatus, ...] = (
    BinStatus.NORMAL,
    BinStatus.MONITOR,
    BinStatus.ALMOST_FULL,
    BinStatus.CRITICAL,
)

# Alerts that represent a fill-band transition (NORMAL never creates an alert;
# entering NORMAL resolves the previous band's alert).
THRESHOLD_ALERT_TYPES: tuple[AlertType, ...] = (
    AlertType.MONITOR,
    AlertType.ALMOST_FULL,
    AlertType.CRITICAL,
)

CONNECTIVITY_ALERT_TYPES: tuple[AlertType, ...] = (
    AlertType.OFFLINE,
    AlertType.SENSOR_ERROR,
)

ALL_ALERT_TYPES: tuple[AlertType, ...] = THRESHOLD_ALERT_TYPES + CONNECTIVITY_ALERT_TYPES


def _as_finite_number(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{name} must be finite")
    return number


def classify_fill(fill_percentage: float) -> BinStatus:
    """Classify a fill percentage into an operational threshold status.

    Bands: NORMAL [0, 50), MONITOR [50, 80), ALMOST_FULL [80, 90),
    CRITICAL [90, 100]. Values outside 0..100 raise ``ValueError``.
    """
    fill = _as_finite_number(fill_percentage, "fill_percentage")
    if fill < 0.0 or fill > 100.0:
        raise ValueError("fill_percentage must be between 0 and 100")

    if fill < 50.0:
        return BinStatus.NORMAL
    if fill < 80.0:
        return BinStatus.MONITOR
    if fill < 90.0:
        return BinStatus.ALMOST_FULL
    return BinStatus.CRITICAL


def status_to_threshold_alert_type(status: BinStatus) -> AlertType | None:
    """Map a threshold status to the alert it should raise (NORMAL -> None)."""
    if status == BinStatus.MONITOR:
        return AlertType.MONITOR
    if status == BinStatus.ALMOST_FULL:
        return AlertType.ALMOST_FULL
    if status == BinStatus.CRITICAL:
        return AlertType.CRITICAL
    return None


def alert_type_to_status(alert_type: AlertType) -> BinStatus | None:
    """Return the threshold status for a threshold alert type."""
    if alert_type == AlertType.MONITOR:
        return BinStatus.MONITOR
    if alert_type == AlertType.ALMOST_FULL:
        return BinStatus.ALMOST_FULL
    if alert_type == AlertType.CRITICAL:
        return BinStatus.CRITICAL
    return None
