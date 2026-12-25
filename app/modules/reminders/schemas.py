"""Pydantic v2 request/response schemas for the reminders API."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ReminderCreateRequest(BaseModel):
    """Payload for creating a new one-time or recurring program reminder."""

    model_config = ConfigDict(extra="ignore")

    station_id: str = Field(min_length=1, max_length=64)
    station_name: str = Field(default="", max_length=128)
    program_kn: str = Field(default="", max_length=300)
    program_en: str = Field(default="", max_length=300)
    program_rom: str = Field(default="", max_length=300)
    schedule_date: str = Field(min_length=10, max_length=10)
    slot_time: str = Field(min_length=4, max_length=5)
    duration_minutes: int | None = Field(default=None, ge=1, le=600)
    repeat_type: str = Field(default="once", max_length=24)
    repeat_days: list[str] = Field(default_factory=list)
    repeat_until: str = Field(default="", max_length=10)
    lead_minutes: int | None = Field(default=None, ge=0, le=1440)
    enabled: bool = Field(default=True)
    notes: str = Field(default="", max_length=500)


class ReminderUpdateRequest(BaseModel):
    """Partial update payload for an existing program reminder."""

    model_config = ConfigDict(extra="ignore")

    station_id: str | None = Field(default=None, min_length=1, max_length=64)
    station_name: str | None = Field(default=None, max_length=128)
    program_kn: str | None = Field(default=None, max_length=300)
    program_en: str | None = Field(default=None, max_length=300)
    program_rom: str | None = Field(default=None, max_length=300)
    schedule_date: str | None = Field(default=None, min_length=10, max_length=10)
    slot_time: str | None = Field(default=None, min_length=4, max_length=5)
    duration_minutes: int | None = Field(default=None, ge=1, le=600)
    repeat_type: str | None = Field(default=None, max_length=24)
    repeat_days: list[str] | None = Field(default=None)
    repeat_until: str | None = Field(default=None, max_length=10)
    lead_minutes: int | None = Field(default=None, ge=0, le=1440)
    enabled: bool | None = Field(default=None)
    notes: str | None = Field(default=None, max_length=500)


class ReminderItemResponse(BaseModel):
    """Serialized program reminder with calendar export links."""

    id: int
    station_id: str
    station_name: str
    program_kn: str
    program_en: str
    program_rom: str
    schedule_date: str
    slot_time: str
    duration_minutes: int
    repeat_type: str
    repeat_days: list[str]
    repeat_until: str
    lead_minutes: int
    enabled: bool
    notes: str
    sequence: int
    created_at: str
    updated_at: str
    ics_url: str = ""
    google_calendar_url: str = ""


class RemindersConfigResponse(BaseModel):
    """YAML-configured reminder defaults and presets exposed to the Web UI."""

    timezone: str
    calendar_name: str
    calendar_description: str
    calendar_refresh_minutes: int
    default_duration_minutes: int
    min_duration_minutes: int
    max_duration_minutes: int
    default_lead_minutes: int
    lead_minutes_presets: list[int]
    repeat_types: list[str]
    public_base_url: str
    max_reminders: int


class RemindersListResponse(BaseModel):
    """Response for GET /api/reminders."""

    reminders: list[ReminderItemResponse]
    count: int
    enabled_count: int
    feed_url: str
    webcal_url: str
    config: RemindersConfigResponse


class ReminderMutationResponse(BaseModel):
    """Response for POST/PUT/DELETE reminder mutations."""

    reminder: ReminderItemResponse | None = None
    deleted_id: int | None = None
    count: int
    enabled_count: int
    feed_url: str
    webcal_url: str
