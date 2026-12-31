"""Pydantic v2 response schemas for the read-only regular_programs module."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class RegularProgramItemResponse(BaseModel):
    """Single recurring show entry returned by GET /api/regular-programs."""

    station_id: str
    time: str
    source_program: dict[str, str] = Field(default_factory=dict)
    program: dict[str, str] = Field(default_factory=dict)
    title_parts: dict[str, dict[str, str]] = Field(default_factory=dict)
    tags: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    days_count: int = 0
    weekdays: list[str] = Field(default_factory=list)
    recorded_dates: list[str] = Field(default_factory=list)
    recorded_days_count: int = 0
    yaml_configured: bool = False
    syndicated_id: str | None = None
    syndicated_stations: list[str] = Field(default_factory=list)


class RegularProgramTimeGroupResponse(BaseModel):
    """Recurring shows grouped under one 24-hour start time."""

    time: str
    programs: list[RegularProgramItemResponse] = Field(default_factory=list)


class RegularProgramsListResponse(BaseModel):
    """Read-only response payload for GET /api/regular-programs."""

    station_id: str = ""
    programs: list[RegularProgramItemResponse] = Field(default_factory=list)
    groups: list[RegularProgramTimeGroupResponse] = Field(default_factory=list)
    regular_episodes: dict[str, dict[str, Any]] = Field(default_factory=dict)
    regular_episode_title_parts: dict[str, dict[str, dict[str, str]]] = Field(default_factory=dict)
