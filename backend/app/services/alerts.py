"""Alert lifecycle state machine.

Rules
-----
* A threshold alert is created only when a valid reading moves the bin into a
  different fill band (MONITOR / ALMOST_FULL / CRITICAL).
* Entering NORMAL resolves active threshold alerts (bin emptied / reset).
* Connectivity alerts (OFFLINE / SENSOR_ERROR) are managed separately from
  threshold alerts, so a critical fill state survives a temporary outage and
  does not raise a duplicate CRITICAL alert when the bin reconnects unchanged.
* At most one active alert per (bin_id, alert_type) exists; the database
  enforces this with a partial unique index.
"""

from __future__ import annotations

from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models import Alert, Bin
from app.schemas.telemetry import AlertPayload
from app.utils.classification import (
    CONNECTIVITY_ALERT_TYPES,
    THRESHOLD_ALERT_TYPES,
    AlertType,
    BinStatus,
    SensorStatus,
    alert_type_to_status,
    status_to_threshold_alert_type,
)

ALERT_MESSAGES: dict[AlertType, str] = {
    AlertType.MONITOR: (
        "{bin_id} reached MONITOR level at {fill:.2f}% fill (50-79%). Plan a collection."
    ),
    AlertType.ALMOST_FULL: (
        "{bin_id} is ALMOST_FULL at {fill:.2f}% fill (80-89%). Schedule collection soon."
    ),
    AlertType.CRITICAL: (
        "{bin_id} is CRITICAL at {fill:.2f}% fill (90-100%). Immediate collection required."
    ),
}


def build_threshold_message(bin_id: str, alert_type: AlertType, fill: float) -> str:
    template = ALERT_MESSAGES.get(
        alert_type, "{bin_id} changed to {alert_type} at {fill:.2f}% fill."
    )
    return template.format(bin_id=bin_id, fill=fill, alert_type=alert_type.value)


def resolve_active_alerts(
    session: Session,
    bin_id: str,
    alert_types: tuple[AlertType, ...] | None = None,
    *,
    resolved_at: datetime,
) -> int:
    """Resolve active alerts for a bin (optionally limited to given types)."""
    statement = update(Alert).where(
        Alert.bin_id == bin_id, Alert.resolved_at.is_(None)
    )
    if alert_types is not None:
        statement = statement.where(
            Alert.alert_type.in_([alert_type.value for alert_type in alert_types])
        )
    statement = statement.values(resolved_at=resolved_at).execution_options(
        synchronize_session=False
    )
    result = session.execute(statement)
    return int(result.rowcount or 0)


def get_active_alert(session: Session, bin_id: str, alert_type: AlertType) -> Alert | None:
    return session.scalar(
        select(Alert).where(
            Alert.bin_id == bin_id,
            Alert.alert_type == alert_type.value,
            Alert.resolved_at.is_(None),
        )
    )


def create_alert_if_absent(
    session: Session,
    bin_id: str,
    alert_type: AlertType,
    *,
    fill_percentage: float | None,
    message: str,
    created_at: datetime,
) -> Alert | None:
    """Create an active alert unless the same (bin, type) is already active."""
    if get_active_alert(session, bin_id, alert_type) is not None:
        return None
    alert = Alert(
        bin_id=bin_id,
        alert_type=alert_type.value,
        fill_percentage=fill_percentage,
        message=message,
        acknowledged=False,
        created_at=created_at,
    )
    session.add(alert)
    session.flush()
    return alert


def apply_valid_reading_alerts(
    session: Session,
    bin: Bin,
    new_status: BinStatus,
    fill_percentage: float,
    event_time: datetime,
) -> list[Alert]:
    """Apply alert transitions for a valid reading. Caller commits."""
    created: list[Alert] = []

    # Receiving valid telemetry proves the device and sensor path recovered.
    resolve_active_alerts(session, bin.bin_id, CONNECTIVITY_ALERT_TYPES, resolved_at=event_time)

    previous = (
        BinStatus(bin.last_threshold_status) if bin.last_threshold_status is not None else None
    )
    alert_type = status_to_threshold_alert_type(new_status)

    if previous != new_status:
        # Leaving the previous band resolves its active alert (acknowledged or not).
        resolve_active_alerts(session, bin.bin_id, THRESHOLD_ALERT_TYPES, resolved_at=event_time)
        if alert_type is not None:
            alert = create_alert_if_absent(
                session,
                bin.bin_id,
                alert_type,
                fill_percentage=fill_percentage,
                message=build_threshold_message(bin.bin_id, alert_type, fill_percentage),
                created_at=event_time,
            )
            if alert is not None:
                created.append(alert)
    elif alert_type is not None:
        # Same band: ensure exactly one active alert exists (self-healing) but
        # never create a second alert for repeated readings.
        alert = create_alert_if_absent(
            session,
            bin.bin_id,
            alert_type,
            fill_percentage=fill_percentage,
            message=build_threshold_message(bin.bin_id, alert_type, fill_percentage),
            created_at=event_time,
        )
        if alert is not None:
            created.append(alert)

    bin.last_threshold_status = new_status.value
    return created


def apply_sensor_error_alerts(
    session: Session,
    bin: Bin,
    sensor_status: str,
    event_time: datetime,
) -> Alert | None:
    """Apply connectivity state for a telemetry message reporting a sensor error."""
    # The device is reachable, so any stale-link OFFLINE alert is superseded.
    resolve_active_alerts(
        session, bin.bin_id, (AlertType.OFFLINE,), resolved_at=event_time
    )
    disabled_sensor = SensorStatus(sensor_status)
    status_label = (
        disabled_sensor.value
        if disabled_sensor != SensorStatus.OK
        else SensorStatus.ERROR.value
    )
    return create_alert_if_absent(
        session,
        bin.bin_id,
        AlertType.SENSOR_ERROR,
        fill_percentage=None,
        message=(
            f"{bin.bin_id} reported a sensor error ({status_label}). "
            "No valid fill measurement is available."
        ),
        created_at=event_time,
    )


def apply_offline_alerts(
    session: Session,
    bin: Bin,
    *,
    now: datetime,
    offline_after_seconds: float,
) -> Alert | None:
    """Mark a stale bin OFFLINE and raise the OFFLINE alert once.

    Any active threshold alert is intentionally kept active: an offline bin
    that was CRITICAL before the outage is still a critical collection risk.
    """
    resolve_active_alerts(
        session, bin.bin_id, (AlertType.SENSOR_ERROR,), resolved_at=now
    )
    alert = create_alert_if_absent(
        session,
        bin.bin_id,
        AlertType.OFFLINE,
        fill_percentage=None,
        message=(
            f"{bin.bin_id} has not reported telemetry for more than "
            f"{offline_after_seconds:.0f} seconds."
        ),
        created_at=now,
    )
    bin.current_status = BinStatus.OFFLINE.value
    bin.current_sensor_status = SensorStatus.NO_DATA.value
    return alert


def reset_alerts_on_collection(
    session: Session,
    bin: Bin,
    *,
    resolved_at: datetime,
) -> int:
    """Resolve all active alerts and reset the threshold state after collection.

    Current fill/status are deliberately left untouched: only the next sensor
    reading may change measured state.
    """
    resolved = resolve_active_alerts(session, bin.bin_id, None, resolved_at=resolved_at)
    bin.last_threshold_status = BinStatus.NORMAL.value
    return resolved


def reconcile_device_alert(
    session: Session,
    bin: Bin,
    payload: AlertPayload,
    *,
    now: datetime,
) -> tuple[str, Alert | None, str | None]:
    """Reconcile an alert-topic message with the server-owned state machine.

    The data topic is authoritative for threshold transitions. A device alert is
    stored only when it matches the bin's current server state and no active
    alert of that type already exists. Returns ``(outcome, alert, reason)``.
    """
    alert_type = payload.alert_type.value  # type: ignore[assignment]
    alert_type_enum = AlertType(alert_type)

    if alert_type_enum == AlertType.OFFLINE:
        return "ignored", None, "offline_detection_is_server_managed"

    if alert_type_enum == AlertType.SENSOR_ERROR:
        if not (
            bin.current_status == BinStatus.OFFLINE.value
            and bin.current_sensor_status == payload.sensor_status.value
            and payload.sensor_status != SensorStatus.OK
        ):
            return "ignored", None, "state_mismatch"
        alert = create_alert_if_absent(
            session,
            bin.bin_id,
            AlertType.SENSOR_ERROR,
            fill_percentage=None,
            message=payload.message,
            created_at=now,
        )
        return ("created", alert, None) if alert is not None else ("deduplicated", None, None)

    expected_status = alert_type_to_status(alert_type_enum)
    if expected_status is None:
        return "ignored", None, "state_mismatch"
    if (
        bin.last_threshold_status != expected_status.value
        or bin.current_status != expected_status.value
        or bin.current_sensor_status != SensorStatus.OK.value
        or payload.sensor_status != SensorStatus.OK
    ):
        return "ignored", None, "state_mismatch"

    alert = create_alert_if_absent(
        session,
        bin.bin_id,
        alert_type_enum,
        fill_percentage=payload.fill_percentage,
        message=payload.message,
        created_at=now,
    )
    return ("created", alert, None) if alert is not None else ("deduplicated", None, None)
