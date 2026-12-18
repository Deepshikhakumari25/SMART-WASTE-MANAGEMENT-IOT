"""Health, runtime configuration and system diagnostics endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics.predictions import METHOD_DESCRIPTION
from app.config import get_settings
from app.database import check_database_connection, get_db
from app.models import Bin, User
from app.schemas.analytics import AppConfigOut, HealthOut
from app.security.dependencies import get_current_user
from app.utils.classification import FILL_BANDS
from app.utils.time import utc_now

router = APIRouter(tags=["system"])


def compute_data_mode(bins: list[Bin]) -> str:
    """Describe whether registered data comes from simulation, hardware or both."""
    has_simulated = any(bin_row.is_simulated for bin_row in bins)
    has_hardware = any(not bin_row.is_simulated for bin_row in bins)
    if has_simulated and has_hardware:
        return "mixed"
    if has_hardware:
        return "hardware"
    return "simulation"


@router.get(
    "/health",
    response_model=HealthOut,
    summary="Service, database, MQTT and offline-monitor health",
)
def health(request: Request, response: Response, db: Session = Depends(get_db)) -> HealthOut:
    del db  # dependency ensures the session lifecycle is managed per request
    settings = get_settings()
    db_ok, db_error = check_database_connection()

    subscriber = getattr(request.app.state, "mqtt_subscriber", None)
    if subscriber is not None:
        mqtt_status = subscriber.status()
    else:
        mqtt_status = {
            "enabled": settings.mqtt_enabled,
            "connected": False,
            "broker": settings.mqtt_broker_host,
            "port": settings.mqtt_port,
            "client_id": settings.mqtt_client_id,
            "topics": [settings.mqtt_data_topic, settings.mqtt_alert_topic],
            "last_connected_at": None,
            "last_disconnected_at": None,
            "last_error": "subscriber_not_started",
            "metrics": {},
        }

    monitor = getattr(request.app.state, "offline_monitor", None)
    if monitor is not None:
        monitor_status = monitor.status()
    else:
        monitor_status = {
            "enabled": settings.offline_monitor_enabled,
            "running": False,
            "interval_seconds": settings.offline_check_interval_seconds,
            "offline_after_seconds": settings.bin_offline_after_seconds,
            "last_run_at": None,
            "last_marked_offline": 0,
        }

    mqtt_ready = bool(mqtt_status["connected"]) or not bool(mqtt_status["enabled"])
    if not db_ok:
        status = "unhealthy"
        response.status_code = 503
    elif mqtt_ready:
        status = "ok"
    else:
        status = "degraded"

    return HealthOut(
        status=status,
        service=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        timestamp=utc_now(),
        database={"connected": db_ok, "error": db_error},
        mqtt=mqtt_status,
        offline_monitor=monitor_status,
    )


@router.get(
    "/config",
    response_model=AppConfigOut,
    summary="Read-only runtime configuration used by the dashboard",
)
def runtime_config(
    db: Session = Depends(get_db), _: User = Depends(get_current_user)
) -> AppConfigOut:
    settings = get_settings()
    bins = list(db.scalars(select(Bin).where(Bin.active_status.is_(True))).all())
    threshold_ranges = [
        {"status": "NORMAL", "min_fill": 0, "max_fill": 49, "label": "0-49%"},
        {"status": "MONITOR", "min_fill": 50, "max_fill": 79, "label": "50-79%"},
        {"status": "ALMOST_FULL", "min_fill": 80, "max_fill": 89, "label": "80-89%"},
        {"status": "CRITICAL", "min_fill": 90, "max_fill": 100, "label": "90-100%"},
    ]
    # FILL_BANDS and threshold_ranges describe the same bands; guard against drift.
    assert len(FILL_BANDS) == len(threshold_ranges)
    return AppConfigOut(
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.environment,
        data_mode=compute_data_mode(bins),
        status_thresholds=threshold_ranges,
        offline_after_seconds=settings.bin_offline_after_seconds,
        sensor_median_window=settings.sensor_median_window,
        collection_drop_threshold_percentage=settings.collection_drop_threshold_percentage,
        mqtt_topics={
            "data": settings.mqtt_data_topic,
            "alert": settings.mqtt_alert_topic,
        },
        realtime_transport="HTTP polling",
        notes=[
            "Fill percentages 0-49 are NORMAL, 50-79 MONITOR, 80-89 ALMOST_FULL and 90-100 CRITICAL.",
            "Invalid sensor readings are stored as sensor-error events and never as full bins.",
            "Time-to-full values are statistical predictions from historical readings, not machine learning.",
            f"Estimator method: {METHOD_DESCRIPTION}.",
            "Sample locations and coordinates are for software simulation demonstration.",
        ],
    )
