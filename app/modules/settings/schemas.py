"""Pydantic v2 request and response schemas for the settings module."""

from __future__ import annotations

from pydantic import BaseModel, Field


class UpdateSettingsRequest(BaseModel):
    """Payload for PUT/POST /api/settings."""

    settings: dict[str, str | int | float | bool] = Field(default_factory=dict)


class SettingsResponse(BaseModel):
    """Response for GET /api/settings."""

    settings: dict[str, str]


class SettingsMutationResponse(BaseModel):
    """Response for PUT/POST /api/settings and POST /api/settings/reset."""

    ok: bool = True
    settings: dict[str, str]
