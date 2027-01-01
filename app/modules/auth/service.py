"""Pure domain services for admin authentication, presence tracking, and Now Playing."""

from __future__ import annotations

from collections import deque
from hashlib import sha256
from hmac import compare_digest
import logging
from pathlib import Path
import re
from secrets import token_urlsafe
import threading
import time
from typing import Callable

from app.core.exceptions import (
    ServiceUnavailableError,
    TooManyRequestsError,
    UnauthorizedError,
)

from .interfaces import (
    ArchivePathValidatorProtocol,
    ListenerNameRepositoryProtocol,
    RememberTokenStoreProtocol,
    StationIdsProviderProtocol,
)
from .models import (
    AdminSessionStatus,
    ListenerProfile,
    NowPlayingRecording,
    NowPlayingSnapshot,
    PresenceCounts,
    PresenceWindow,
)

_LOG = logging.getLogger(__name__)

ADMIN_COOKIE_NAME = "taranga_admin_session"
REMEMBER_COOKIE_NAME = "taranga_admin_remember"
SESSION_TTL_SECONDS = 8 * 60 * 60
REMEMBER_TTL_SECONDS = 30 * 24 * 60 * 60
LOGIN_WINDOW_SECONDS = 60.0
MAX_FAILED_LOGINS = 10
PRESENCE_TTL_SECONDS = 150.0

# Matches legacy flat filenames such as AIR_Mysuru_2026-11-13_06-00.mp3 when no station folder exists.
_LEGACY_STATION_NAME_RE = re.compile(r"^(?P<station>(?:AIR|FM|VB)_[A-Za-z0-9]+)_.*")


class _MemoryRememberTokenStore:
    """Ephemeral remember-token store used when a persistence adapter is not supplied."""

    def __init__(self) -> None:
        self._tokens: dict[str, float] = {}

    def add(self, token_hash: str, expires_at: float, now: float) -> None:
        self._tokens = {key: expiry for key, expiry in self._tokens.items() if expiry > now}
        self._tokens[token_hash] = expires_at

    def rotate(self, token_hash: str, replacement_hash: str, now: float) -> float | None:
        expiry = self._tokens.pop(token_hash, None)
        if expiry is None or expiry <= now:
            return None
        self._tokens[replacement_hash] = expiry
        return expiry

    def revoke(self, token_hash: str) -> None:
        self._tokens.pop(token_hash, None)


class AuthService:
    """Manage admin password verification, rate limiting, and opaque sessions."""

    def __init__(
        self,
        admin_password: str | None,
        *,
        session_ttl_seconds: int = SESSION_TTL_SECONDS,
        remember_ttl_seconds: int = REMEMBER_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        remember_token_store: RememberTokenStoreProtocol | None = None,
    ) -> None:
        self._password_digest = (
            sha256(admin_password.encode("utf-8")).digest() if admin_password else None
        )
        self._session_ttl_seconds = session_ttl_seconds
        self._remember_ttl_seconds = remember_ttl_seconds
        self._clock = clock
        self._wall_clock = wall_clock
        self._remember_token_store = remember_token_store or _MemoryRememberTokenStore()
        self._sessions: dict[str, float] = {}
        self._failed_logins: deque[float] = deque()
        self._lock = threading.Lock()

    @property
    def is_configured(self) -> bool:
        """Return True when an admin password is set."""
        return self._password_digest is not None

    @property
    def session_ttl_seconds(self) -> int:
        """Session lifetime in seconds for cookie max_age."""
        return self._session_ttl_seconds

    def is_authenticated(self, token: str | None) -> bool:
        """Validate an opaque session token against its monotonic expiry."""
        if not token:
            return False
        now = self._clock()
        with self._lock:
            expiry = self._sessions.get(token, 0.0)
            if expiry > now:
                return True
            self._sessions.pop(token, None)
            return False

    def get_session_status(self, token: str | None) -> AdminSessionStatus:
        """Return whether admin auth is configured and whether the given token is valid."""
        return AdminSessionStatus(
            configured=self.is_configured,
            authenticated=self.is_authenticated(token),
        )

    def login(
        self,
        password: str,
        *,
        previous_token: str | None = None,
        previous_remember_token: str | None = None,
        remember: bool = False,
    ) -> tuple[str, str | None]:
        """Verify admin password, enforce throttling, and issue a fresh session token."""
        if self._password_digest is None:
            raise ServiceUnavailableError("Admin password is not configured")

        supplied_digest = sha256(password.encode("utf-8")).digest()
        now = self._clock()
        with self._lock:
            # Sliding-window throttle shared across all callers so reverse proxies cannot bypass it.
            while self._failed_logins and self._failed_logins[0] <= now - LOGIN_WINDOW_SECONDS:
                self._failed_logins.popleft()
            if len(self._failed_logins) >= MAX_FAILED_LOGINS:
                _LOG.warning("Admin login throttled after %d failed attempts", len(self._failed_logins))
                raise TooManyRequestsError(
                    "Too many sign-in attempts",
                    headers={"Retry-After": str(int(LOGIN_WINDOW_SECONDS))},
                )
            if not compare_digest(self._password_digest, supplied_digest):
                self._failed_logins.append(now)
                _LOG.info("Rejected invalid admin login attempt")
                raise UnauthorizedError("Incorrect admin password")

            self._purge_expired_locked(now)
            if previous_token:
                self._sessions.pop(previous_token, None)
            if previous_remember_token:
                self._remember_token_store.revoke(
                    sha256(previous_remember_token.encode("utf-8")).hexdigest()
                )
            token = token_urlsafe(32)
            self._sessions[token] = now + self._session_ttl_seconds
            remember_token = None
            if remember:
                remember_token = token_urlsafe(32)
                issued_at = self._wall_clock()
                self._remember_token_store.add(
                    sha256(remember_token.encode("utf-8")).hexdigest(),
                    issued_at + self._remember_ttl_seconds,
                    issued_at,
                )
            return token, remember_token

    def resume_remembered_session(self, remember_token: str | None) -> tuple[str, str] | None:
        """Rotate a valid remember token and issue a fresh short-lived session."""
        if not remember_token:
            return None
        token_hash = sha256(remember_token.encode("utf-8")).hexdigest()
        now = self._wall_clock()
        with self._lock:
            replacement = token_urlsafe(32)
            expiry = self._remember_token_store.rotate(
                token_hash,
                sha256(replacement.encode("utf-8")).hexdigest(),
                now,
            )
            if expiry is None:
                return None
            session = token_urlsafe(32)
            self._sessions[session] = self._clock() + self._session_ttl_seconds
            return session, replacement

    def logout(self, token: str | None, remember_token: str | None = None) -> None:
        """Revoke an existing session token if present."""
        with self._lock:
            if token:
                self._sessions.pop(token, None)
            if remember_token:
                self._remember_token_store.revoke(
                    sha256(remember_token.encode("utf-8")).hexdigest()
                )

    def _purge_expired_locked(self, now: float) -> None:
        expired = [tok for tok, expiry in self._sessions.items() if expiry <= now]
        for tok in expired:
            del self._sessions[tok]


class PresenceService:
    """Tracks active browser windows, Now Playing recordings, and admin-assigned listener names."""

    def __init__(
        self,
        listener_names: ListenerNameRepositoryProtocol,
        archive_validator: ArchivePathValidatorProtocol,
        station_ids_provider: StationIdsProviderProtocol,
        *,
        ttl_seconds: float = PRESENCE_TTL_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        on_listener_active: Callable[[], None] | None = None,
    ) -> None:
        self._listener_names = listener_names
        self._archive_validator = archive_validator
        self._station_ids_provider = station_ids_provider
        self._ttl_seconds = ttl_seconds
        self._clock = clock
        self._on_listener_active = on_listener_active
        self._windows: dict[tuple[str, str], PresenceWindow] = {}
        self._lock = threading.Lock()

    def set_on_listener_active(self, callback: Callable[[], None] | None) -> None:
        """Register or clear the callback invoked when active listeners transition from 0 to >0."""
        self._on_listener_active = callback

    def update_presence(
        self,
        *,
        browser_id: str | None = None,
        username: str | None = None,
        window_id: str,
        is_page: bool,
        playing: bool,
        closed: bool = False,
        recordings: list[str] | None = None,
    ) -> PresenceCounts:
        """Record or remove a browser window heartbeat and return aggregate counts."""
        cleaned_username = (username or "").strip()
        listener_id = cleaned_username or (browser_id or "").strip()
        now = self._clock()
        validated_recordings: tuple[str, ...] = ()
        if not closed and playing and recordings:
            seen: dict[str, None] = {}
            for raw_path in recordings:
                canonical = self._archive_validator.validate(raw_path)
                if canonical is not None:
                    seen[canonical] = None
            validated_recordings = tuple(seen.keys())

        should_notify_active = False
        with self._lock:
            self._prune_locked(now)
            had_active = any(w.playing for w in self._windows.values())
            key = (listener_id, window_id)
            if closed:
                self._windows.pop(key, None)
            elif listener_id:
                self._windows[key] = PresenceWindow(
                    last_seen=now,
                    is_page=is_page,
                    playing=playing,
                    recordings=validated_recordings,
                    username=cleaned_username,
                )
            has_active = any(w.playing for w in self._windows.values())
            should_notify_active = (not had_active) and has_active
            open_pages = sum(1 for w in self._windows.values() if w.is_page)
            playing_users = len({lid for (lid, _), w in self._windows.items() if w.playing})
            counts = PresenceCounts(open_pages=open_pages, playing_users=playing_users)

        if should_notify_active and self._on_listener_active is not None:
            try:
                self._on_listener_active()
            except Exception:
                pass
        return counts

    def get_now_playing(self) -> NowPlayingSnapshot:
        """Build an admin snapshot of active archive recordings and online listener profiles."""
        now = self._clock()
        listeners: dict[str, set[str]] = {}
        profiles: dict[str, bool] = {}
        usernames_by_id: dict[str, str] = {}

        with self._lock:
            self._prune_locked(now)
            for (listener_id, _), window in self._windows.items():
                profiles[listener_id] = profiles.get(listener_id, False) or window.playing
                if window.username:
                    usernames_by_id[listener_id] = window.username
                for recording in window.recordings:
                    listeners.setdefault(recording, set()).add(listener_id)

        station_ids = self._station_ids_provider.get_station_ids()
        saved_names = self._listener_names.get_all() if profiles else {}

        recording_items = tuple(
            self._build_recording_item(rec_path, browsers, station_ids, saved_names, usernames_by_id)
            for rec_path, browsers in sorted(listeners.items())
        )
        profile_items = tuple(
            ListenerProfile(
                browser_id=listener_id,
                username=usernames_by_id.get(listener_id, ""),
                display_name=saved_names.get(listener_id) or usernames_by_id.get(listener_id, ""),
                playing=is_playing,
            )
            for listener_id, is_playing in sorted(profiles.items())
        )
        return NowPlayingSnapshot(recordings=recording_items, profiles=profile_items)

    def set_listener_name(self, browser_id: str, display_name: str) -> str:
        """Save or clear a browser's display name and return the normalized value."""
        cleaned = display_name.strip()
        self._listener_names.set_name(browser_id, cleaned)
        return cleaned

    def _prune_locked(self, now: float) -> None:
        stale = [
            key
            for key, window in self._windows.items()
            if now - window.last_seen >= self._ttl_seconds
        ]
        for key in stale:
            del self._windows[key]

    @staticmethod
    def _build_recording_item(
        recording_path: str,
        browsers: set[str],
        station_ids: set[str],
        saved_names: dict[str, str],
        usernames_by_id: dict[str, str],
    ) -> NowPlayingRecording:
        path = Path(recording_path)
        station = next(
            (part for part in path.parts[:-1] if part in station_ids or part.startswith("AIR_")),
            "",
        )
        if not station:
            legacy = _LEGACY_STATION_NAME_RE.fullmatch(path.name)
            if legacy:
                station = legacy.group("station")
        sorted_ids = tuple(sorted(browsers))
        resolved_names = tuple(
            saved_names.get(lid) or usernames_by_id.get(lid) or lid for lid in sorted_ids
        )
        return NowPlayingRecording(
            station_id=station,
            filename=path.name,
            recording_path=recording_path,
            listeners=len(browsers),
            browser_ids=sorted_ids,
            usernames=resolved_names,
        )
