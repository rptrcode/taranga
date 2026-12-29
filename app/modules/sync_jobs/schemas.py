"""Pydantic v2 request schemas for the sync_jobs module."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class StartSyncJobRequest(BaseModel):
    """Payload for starting a background `taranga sync` job from the Web UI or CLI."""

    stages: list[str] = Field(default_factory=lambda: ["pull", "prep", "colab", "extract"])
    apply: bool = False
    date_mode: str = "all"  # "all" | "last_days" | "custom" | "today"
    last_days: int = 2
    dates: list[str] | str = Field(default_factory=list)
    stations: list[str] = Field(default_factory=list)
    gpu: str | None = None
    allow_t4_fallback: bool = False
    batch_days: int | None = None
    force: bool = False
    recheck_archive: bool = False
    keep_remote: bool = False
    include_today: bool = False
    today_min_age_min: int | None = None
    colab_include_past_wavs: bool | None = None
    keep_wav: bool = False
    verbose: bool = False


class CreateScheduleRequest(BaseModel):
    """Payload for creating a recurring daily, weekly, or staggered interval sync schedule."""

    name: str = Field(..., min_length=1, max_length=200)
    enabled: bool = True
    cadence: str = "daily"  # "daily" | "weekly" | "interval"
    time_hhmm: str = "06:30"
    weekday: int | None = None  # 0=Mon..6=Sun when cadence="weekly"
    interval_minutes: int | None = None  # e.g., 30 when cadence="interval"
    window_start_hhmm: str | None = None  # e.g., "07:00" when cadence="interval"
    window_end_hhmm: str | None = None  # e.g., "23:00" when cadence="interval"
    rotate_stations: bool = False
    params: dict[str, Any] = Field(default_factory=dict)


class UpdateScheduleRequest(BaseModel):
    """Payload for updating or toggling an existing recurring sync schedule."""

    name: str | None = None
    enabled: bool | None = None
    cadence: str | None = None
    time_hhmm: str | None = None
    weekday: int | None = None
    interval_minutes: int | None = None
    window_start_hhmm: str | None = None
    window_end_hhmm: str | None = None
    rotate_stations: bool | None = None
    rotation_index: int | None = None
    params: dict[str, Any] | None = None
