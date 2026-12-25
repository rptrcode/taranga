"""Pydantic request schemas for the tags, auto-tag rules, and exclusions API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class AddTagRequest(BaseModel):
    """Payload for attaching one or more topic tags to a scheduled program."""

    station_id: str = Field(..., min_length=1)
    station_name: str = ""
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)
    tag: str = ""
    tags: list[str] | None = None
    program_kn: str = ""
    program_en: str = ""
    archive_files: list[dict[str, Any]] = Field(default_factory=list)


class DeleteTagRequest(BaseModel):
    """Payload for detaching a single topic tag from a scheduled program."""

    station_id: str = Field(..., min_length=1)
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)
    tag: str = Field(..., min_length=1)


class RenameTagRequest(BaseModel):
    """Payload for renaming (or merging) a tag across manual tags, rules, and exclusions."""

    old_tag: str = Field(..., min_length=1)
    new_tag: str = Field(..., min_length=1)


class TagRuleRequest(BaseModel):
    """Payload for creating or dry-run previewing a live auto-tag rule."""

    tag: str = Field(..., min_length=1)
    keywords: str | list[str] = ""
    station_id: str = ""
    slot_time: str = ""
    time_tolerance_min: int = Field(default=5, ge=0, le=180)
    weekday: str = ""
    enabled: bool = True


class UpdateTagRuleRequest(BaseModel):
    """Payload for updating or toggling an existing live auto-tag rule."""

    tag: str | None = None
    keywords: str | list[str] | None = None
    station_id: str | None = None
    slot_time: str | None = None
    time_tolerance_min: int | None = Field(default=None, ge=0, le=180)
    weekday: str | None = None
    enabled: bool | None = None


class AddTagExclusionRequest(BaseModel):
    """Payload for hiding an auto-tag on one specific broadcast."""

    station_id: str = Field(..., min_length=1)
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)
    tag: str = Field(..., min_length=1)
