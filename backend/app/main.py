"""FastAPI application entry point."""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.config import get_settings
from app.database import SessionLocal
from app.logging_config import configure_logging
from app.mqtt.subscriber import MqttSubscriber
from app.routes import alerts, analytics, auth, bins, collection_planning, health, readings
from app.security.dependencies import get_current_user
from app.security.settings import using_ephemeral_secret
from app.services.collection_planning import PlanningError
from app.services.ingestion import TelemetryIngestor
from app.services.offline_monitor import OfflineMonitor

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    if using_ephemeral_secret():
        logger.warning(
            "jwt_secret_not_configured",
            extra={
                "event": "jwt_secret_not_configured",
                "note": "using an ephemeral per-process secret; set JWT_SECRET for persistent sessions",
            },
        )

    ingestor = TelemetryIngestor(SessionLocal, settings)
    subscriber = MqttSubscriber(settings, ingestor)
    monitor = OfflineMonitor(SessionLocal, settings)
    app.state.ingestor = ingestor
    app.state.mqtt_subscriber = subscriber
    app.state.offline_monitor = monitor

    subscriber.start()
    stop_event = asyncio.Event()
    monitor_task: asyncio.Task[None] | None = None
    if settings.offline_monitor_enabled:
        monitor_task = asyncio.create_task(monitor.run(stop_event), name="offline-monitor")

    logger.info(
        "backend_started",
        extra={
            "event": "backend_started",
            "environment": settings.environment,
            "mqtt_enabled": settings.mqtt_enabled,
            "offline_monitor_enabled": settings.offline_monitor_enabled,
        },
    )
    try:
        yield
    finally:
        stop_event.set()
        if monitor_task is not None:
            try:
                await monitor_task
            except Exception:  # pragma: no cover - shutdown best effort
                logger.exception("offline_monitor_shutdown_error")
        subscriber.stop()
        logger.info("backend_stopped", extra={"event": "backend_stopped"})


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description=(
            "IoT backend for bin registry, MQTT telemetry ingestion, alert automation, "
            "historical analytics and statistical time-to-full predictions. "
            "Simulation and physical ESP32 nodes publish the same MQTT payload format."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Accept"],
    )

    app.include_router(auth.router, prefix="/api")
    app.include_router(health.router, prefix="/api")
    app.include_router(bins.router, prefix="/api", dependencies=[Depends(get_current_user)])
    app.include_router(readings.router, prefix="/api", dependencies=[Depends(get_current_user)])
    app.include_router(alerts.router, prefix="/api", dependencies=[Depends(get_current_user)])
    app.include_router(analytics.router, prefix="/api", dependencies=[Depends(get_current_user)])
    app.include_router(
        collection_planning.router, prefix="/api", dependencies=[Depends(get_current_user)]
    )

    @app.get("/", include_in_schema=False)
    def root() -> dict[str, object]:
        return {
            "service": settings.app_name,
            "version": __version__,
            "docs": "/docs",
            "health": "/api/health",
        }

    @app.exception_handler(PlanningError)
    async def planning_error_handler(request: Request, exc: PlanningError) -> JSONResponse:
        return JSONResponse(status_code=exc.http_status, content={"detail": str(exc)})

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_request_error",
            extra={"event": "unhandled_request_error", "path": request.url.path},
        )
        return JSONResponse(status_code=500, content={"detail": "Internal server error"})

    return app


app = create_app()
