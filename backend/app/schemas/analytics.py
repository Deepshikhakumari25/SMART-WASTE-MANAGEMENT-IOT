"""Analytics and system response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.utils.classification import BinStatus


class HighestFillBin(BaseModel):
    bin_id: str
    location: str
    fill_percentage: float
    status: BinStatus


class OverviewOut(BaseModel):
    total_bins: int
    active_bins: int
    simulated_bins: int
    hardware_bins: int
    by_status: dict[str, int]
    average_fill_percentage: float | None
    highest_fill_bin: HighestFillBin | None
    total_readings: int
    readings_last_24h: int
    active_alerts: int
    unacknowledged_active_alerts: int
    collections_last_7_days: int
    data_mode: str
    last_updated: datetime


class DailyTrendPoint(BaseModel):
    date: str
    average_fill_percentage: float
    min_fill_percentage: float
    max_fill_percentage: float
    reading_count: int


class BinSeriesPoint(BaseModel):
    date: str
    average_fill_percentage: float


class BinSeries(BaseModel):
    bin_id: str
    location: str
    points: list[BinSeriesPoint]


class WasteGenerationPoint(BaseModel):
    date: str
    estimated_waste_generated_pp: float


class BinComparisonRow(BaseModel):
    bin_id: str
    location: str
    average_fill_percentage: float | None
    latest_fill_percentage: float | None
    max_fill_percentage: float | None
    reading_count: int
    current_status: BinStatus


class FillTrendsOut(BaseModel):
    period_days: int
    bin_id: str | None
    generated_at: datetime
    daily_trends: list[DailyTrendPoint]
    bin_series: list[BinSeries]
    daily_waste_generation: list[WasteGenerationPoint]
    bin_comparison: list[BinComparisonRow]


class PredictionOut(BaseModel):
    bin_id: str
    location: str
    current_fill_percentage: float | None
    fill_rate_pp_per_hour: float | None
    remaining_capacity_percentage: float | None
    estimated_hours_to_full: float | None
    estimated_full_at: datetime | None
    readings_used: int
    confidence: str
    state: str
    reason: str | None
    is_prediction: bool = True


class PredictionsOut(BaseModel):
    generated_at: datetime
    window_hours: int
    method: str
    methodology: str
    predictions: list[PredictionOut]


class DatabaseHealth(BaseModel):
    connected: bool
    error: str | None = None


class MqttHealth(BaseModel):
    enabled: bool
    connected: bool
    broker: str
    port: int
    client_id: str
    topics: list[str]
    last_connected_at: datetime | None = None
    last_disconnected_at: datetime | None = None
    last_error: str | None = None
    metrics: dict[str, int] = Field(default_factory=dict)


class OfflineMonitorHealth(BaseModel):
    enabled: bool
    running: bool
    interval_seconds: float
    offline_after_seconds: float
    last_run_at: datetime | None = None
    last_marked_offline: int = 0


class HealthOut(BaseModel):
    status: str
    service: str
    version: str
    environment: str
    timestamp: datetime
    database: DatabaseHealth
    mqtt: MqttHealth
    offline_monitor: OfflineMonitorHealth


class AppConfigOut(BaseModel):
    app_name: str
    version: str
    environment: str
    data_mode: str
    status_thresholds: list[dict[str, Any]]
    offline_after_seconds: float
    sensor_median_window: int
    collection_drop_threshold_percentage: float
    mqtt_topics: dict[str, str]
    realtime_transport: str
    notes: list[str]
