"""Domain models for authentication, presence tracking, and Now Playing."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AdminSessionStatus:
    """Admin authentication availability and current session state."""

    configured: bool
    authenticated: bool


@dataclass(frozen=True)
class PresenceWindow:
    """In-memory snapshot of an open browser window and its validated recording paths."""

    last_seen: float
    is_page: bool
    playing: bool
    recordings: tuple[str, ...]
    username: str = ""


@dataclass(frozen=True)
class PresenceCounts:
    """Aggregate anonymous counts of open schedule windows and active listener profiles."""

    open_pages: int
    playing_users: int


@dataclass(frozen=True)
class NowPlayingRecording:
    """Active archive recording with listener counts and participating listener IDs/usernames."""

    station_id: str
    filename: str
    recording_path: str
    listeners: int
    browser_ids: tuple[str, ...]
    usernames: tuple[str, ...] = ()


@dataclass(frozen=True)
class ListenerProfile:
    """Present listener profile with username, display name, and playback state."""

    browser_id: str
    display_name: str
    playing: bool
    username: str = ""


@dataclass(frozen=True)
class NowPlayingSnapshot:
    """Combined admin view of active recordings and online browser profiles."""

    recordings: tuple[NowPlayingRecording, ...]
    profiles: tuple[ListenerProfile, ...]
