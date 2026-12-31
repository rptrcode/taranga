"""Pydantic v2 response schemas for the schedules module."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class ProgramCatalogResponse(BaseModel):
    """Response payload for GET /api/program-catalog."""

    stations: dict[str, dict[str, list[dict[str, Any]]]] = Field(default_factory=dict)
    headings: list[dict[str, str]] = Field(default_factory=list)
    common_program_headings: dict[str, list[str]] = Field(default_factory=dict)
    extra_english_headings: list[str] = Field(default_factory=list)
    carousel_topics: list[dict[str, Any]] = Field(default_factory=list)
    tag_translations: dict[str, dict[str, str]] = Field(default_factory=dict)
    ui_strings: dict[str, dict[str, str]] = Field(default_factory=dict)
    max_heading_chars: int = 50


class TranscriptBulletinResponse(BaseModel):
    """Single bulletin entry with available transcript variants."""

    station_id: str
    date: str | None = None
    name: str
    variants: dict[str, str] = Field(default_factory=dict)


class TranscriptListResponse(BaseModel):
    """Response payload for GET /api/schedule-transcripts."""

    transcripts: list[TranscriptBulletinResponse] = Field(default_factory=list)


class TranscriptTextResponse(BaseModel):
    """Response payload for GET /api/schedule-transcript."""

    text: str


class ScheduleSearchHitResponse(BaseModel):
    """Single cross-date/cross-station schedule search match."""

    station_id: str
    station_name: str
    station_name_kn: str
    date: str
    time: str
    kn: str = ""
    en: str = ""
    rom: str = ""
    configured_program_tag: str = ""
    archive_files: list[str] = Field(default_factory=list)
    syndicated_id: str | None = None
    syndicated_stations: list[str] = Field(default_factory=list)


class ScheduleSearchResponse(BaseModel):
    """Response payload for GET /api/schedules/search."""

    query: str
    total: int
    results: list[ScheduleSearchHitResponse] = Field(default_factory=list)


class OnNowSlotResponse(BaseModel):
    """Current or upcoming broadcast slot summary for a station."""

    time: str
    kn: str = ""
    en: str = ""
    rom: str = ""
    subheading: dict[str, str] = Field(default_factory=dict)


class OnNowStationResponse(BaseModel):
    """Single station entry in GET /api/schedules/on-now."""

    station_id: str
    name: str
    name_kn: str
    icon_svg: str = ""
    has_live_stream: bool = False
    current: OnNowSlotResponse | None = None
    next: OnNowSlotResponse | None = None


class OnNowResponse(BaseModel):
    """Response payload for GET /api/schedules/on-now."""

    date: str
    time: str
    stations: list[OnNowStationResponse] = Field(default_factory=list)


class TranscriptSearchHitResponse(BaseModel):
    """Single listener-facing spoken-transcript search hit linked to its broadcast slot."""

    station_id: str
    station_name: str
    station_name_kn: str
    date: str
    time: str
    lang: str
    filename: str
    line_no: int
    snippet: str
    match_ranges: list[list[int]] = Field(default_factory=list)
    program_kn: str = ""
    program_en: str = ""
    program_rom: str = ""
    archive_files: list[str] = Field(default_factory=list)
    has_recording: bool = False


class TranscriptSearchResponse(BaseModel):
    """Response for GET /api/schedules/transcript-search."""

    query: str
    count: int
    total_indexed_files: int = 0
    total_indexed_segments: int = 0
    results: list[TranscriptSearchHitResponse] = Field(default_factory=list)


class TranscriptReindexResponse(BaseModel):
    """Response for POST /api/schedules/transcript-search/reindex."""

    ok: bool = True
    files_indexed: int = 0
    files_skipped: int = 0
    files_pruned: int = 0
    total_files: int = 0
    total_segments: int = 0
    duration_ms: float = 0.0


class ResolveSlotResponse(BaseModel):
    """Response for GET /api/schedules/resolve-slot (live bookmark deferred hydration)."""

    status: str  # "resolved" | "pending"
    source: str  # "schedule" | "archive" | "none"
    station_id: str
    date: str
    time: str
    matched_slot_time: str = ""
    program_kn: str = ""
    program_en: str = ""
    program_rom: str = ""
    archive_files: list[str] = Field(default_factory=list)
    seek_seconds: int = 0
