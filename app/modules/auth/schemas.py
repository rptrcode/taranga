"""Pydantic v2 request and response schemas for the auth module."""

from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, Field, model_validator

_PRESENCE_ID_PATTERN = r"^[0-9a-f]{32}$"


class AdminLoginRequest(BaseModel):
    """Payload for POST /api/admin/session."""

    password: str = Field(min_length=1, max_length=256)
    remember: bool = False


class AdminSessionStatusResponse(BaseModel):
    """Response for GET /api/admin/session."""

    configured: bool
    authenticated: bool


class AdminAuthResultResponse(BaseModel):
    """Response for POST and DELETE /api/admin/session."""

    authenticated: bool


class PresenceUpdateRequest(BaseModel):
    """Window heartbeat payload for POST /api/presence."""

    username: str | None = Field(default=None, max_length=80)
    browser_id: str | None = Field(default=None, pattern=_PRESENCE_ID_PATTERN, max_length=32)
    window_id: str = Field(pattern=_PRESENCE_ID_PATTERN, max_length=32)
    is_page: bool
    playing: bool
    closed: bool = False
    playback_started: bool = False
    recordings: list[Annotated[str, Field(max_length=1024)]] = Field(
        default_factory=list,
        max_length=16,
    )
    recording_titles: dict[
        Annotated[str, Field(max_length=1024)],
        Annotated[str, Field(max_length=240)],
    ] = Field(default_factory=dict, max_length=16)

    @model_validator(mode="after")
    def _validate_identity(self) -> PresenceUpdateRequest:
        if self.username is not None:
            cleaned = self.username.strip()
            self.username = cleaned or None
        if not self.username and not self.browser_id:
            raise ValueError("Either username or browser_id is required")
        return self


class PresenceCountsResponse(BaseModel):
    """Aggregate open page and active listener counts."""

    open_pages: int
    playing_users: int


class ListenerNameUpdateRequest(BaseModel):
    """Admin-assigned display name update for a listener profile."""

    browser_id: str = Field(min_length=1, max_length=80)
    display_name: str = Field(max_length=80)


class ListenerNameResponse(BaseModel):
    """Saved display name response."""

    display_name: str


class NowPlayingRecordingResponse(BaseModel):
    """Active archive recording entry in Now Playing."""

    station_id: str
    filename: str
    recording_path: str
    listeners: int
    browser_ids: list[str]
    usernames: list[str] = Field(default_factory=list)


class ListenerProfileResponse(BaseModel):
    """Present listener profile entry in Now Playing."""

    browser_id: str
    username: str = ""
    display_name: str
    playing: bool


class NowPlayingResponse(BaseModel):
    """Response for GET /api/admin/now-playing."""

    recordings: list[NowPlayingRecordingResponse]
    profiles: list[ListenerProfileResponse]
