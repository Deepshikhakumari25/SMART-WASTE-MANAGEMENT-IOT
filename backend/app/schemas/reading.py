"""Reading response schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.utils.classification import BinStatus, SensorStatus


class ReadingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    bin_id: str
    distance_cm: float | None
    raw_distance_cm: float | None
    fill_percentage: float | None
    temperature: float | None
    humidity: float | None
    sensor_status: SensorStatus
    status: BinStatus
    recorded_at: datetime
    received_at: datetime


class ReadingPage(BaseModel):
    items: list[ReadingOut]
    total: int
    page: int
    page_size: int
    pages: int
