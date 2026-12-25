"""Pydantic request and response schemas for the favorites API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class FavoriteProgramRequest(BaseModel):
    """Payload for saving or toggling a favorite scheduled program."""

    station_id: str = Field(..., min_length=1)
    station_name: str = ""
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)
    program_kn: str = ""
    program_en: str = ""
    program_rom: str = ""
    archive_files: list[dict[str, Any]] = Field(default_factory=list)


class DeleteFavoriteRequest(BaseModel):
    """Payload for removing a broadcast from saved favorites."""

    station_id: str = Field(..., min_length=1)
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)


class FavoritesListResponse(BaseModel):
    """Response shape for GET /api/favorites."""

    favorites: list[dict[str, Any]]
    keys: list[str]


class FavoriteMutationResponse(BaseModel):
    """Response shape for POST/DELETE favorite mutations."""

    ok: bool = True
    favorited: bool
    key: str
    removed: bool | None = None
    favorites: list[dict[str, Any]]
    keys: list[str]
