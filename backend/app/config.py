"""Application configuration loaded from environment variables / root .env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    """Runtime settings.

    ``DATABASE_URL`` is intentionally required: credentials are never hardcoded
    in source code. See ``.env.example`` for the complete variable list.
    """

    model_config = SettingsConfigDict(
        env_file=(ROOT_DIR / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Smart Waste Management & Bin Level Detection System"
    app_version: str = "1.0.0"
    environment: str = "development"
    log_level: str = "INFO"
    database_url: str
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    # Sensor / ingestion behaviour
    bin_offline_after_seconds: float = Field(default=30.0, gt=0)
    offline_check_interval_seconds: float = Field(default=5.0, gt=0)
    offline_monitor_enabled: bool = True
    max_clock_skew_seconds: int = Field(default=300, ge=0)
    sensor_median_window: int = Field(default=5, ge=1, le=51)
    collection_drop_threshold_percentage: float = Field(default=25.0, gt=0, le=100)

    # Collection planning
    osrm_base_url: str = ""
    route_average_speed_kmh: float = Field(default=20.0, gt=0, le=120)
    route_service_minutes_per_stop: int = Field(default=5, ge=0, le=120)

    # Authentication / security. JWT_SECRET is required for stable sessions;
    # when empty a random per-process secret is generated (see security.settings).
    jwt_secret: str = ""
    access_token_expire_minutes: int = Field(default=15, ge=1, le=1440)
    refresh_token_expire_days: int = Field(default=7, ge=1, le=90)
    auth_rate_limit_max: int = Field(default=10, ge=1, le=1000)
    auth_rate_limit_window_seconds: float = Field(default=60.0, gt=0, le=3600)

    # MQTT
    mqtt_enabled: bool = True
    mqtt_broker_host: str = "localhost"
    mqtt_port: int = Field(default=1883, ge=1, le=65535)
    mqtt_client_id: str = "smartwaste-backend"
    mqtt_username: str = ""
    mqtt_password: str = ""
    mqtt_data_topic: str = "smartwaste/bin/+/data"
    mqtt_alert_topic: str = "smartwaste/bin/+/alert"
    mqtt_keepalive: int = Field(default=30, ge=5, le=300)

    @field_validator("database_url")
    @classmethod
    def _validate_database_url(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("DATABASE_URL must not be empty")
        if not value.startswith(
            ("postgresql://", "postgresql+pg8000://", "postgresql+psycopg://")
        ):
            raise ValueError(
                "DATABASE_URL must be a PostgreSQL URL (postgresql+pg8000:// recommended)"
            )
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
