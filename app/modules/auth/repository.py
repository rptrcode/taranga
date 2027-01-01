"""JSON runtime repository and filesystem adapters for the auth module."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.json_store import JsonFileStore

_SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".m4a"}


class RememberTokenRepository:
    """Persist only hashed admin remember credentials in atomic runtime state."""

    def __init__(self, state_path: Path) -> None:
        self._store = JsonFileStore(Path(state_path), default_factory=lambda: {"tokens": {}})

    def add(self, token_hash: str, expires_at: float, now: float) -> None:
        """Store a new token digest and prune expired credentials."""

        def update(state: dict[str, Any]) -> None:
            tokens = state.get("tokens")
            if not isinstance(tokens, dict):
                tokens = {}
                state["tokens"] = tokens
            for key, expiry in list(tokens.items()):
                if not isinstance(expiry, (int, float)) or expiry <= now:
                    tokens.pop(key, None)
            tokens[token_hash] = expires_at

        self._store.mutate(update)

    def rotate(self, token_hash: str, replacement_hash: str, now: float) -> float | None:
        """Atomically consume a valid digest and store its rotated replacement."""
        result: float | None = None

        def update(state: dict[str, Any]) -> None:
            nonlocal result
            tokens = state.get("tokens")
            if not isinstance(tokens, dict):
                tokens = {}
                state["tokens"] = tokens
            raw_expiry = tokens.pop(token_hash, None)
            if isinstance(raw_expiry, (int, float)) and raw_expiry > now:
                result = float(raw_expiry)
                tokens[replacement_hash] = result
            for key, expiry in list(tokens.items()):
                if not isinstance(expiry, (int, float)) or expiry <= now:
                    tokens.pop(key, None)

        self._store.mutate(update)
        return result

    def revoke(self, token_hash: str) -> None:
        """Remove a token digest if it exists."""

        def update(state: dict[str, Any]) -> None:
            tokens = state.get("tokens")
            if isinstance(tokens, dict):
                tokens.pop(token_hash, None)

        self._store.mutate(update)


class ListenerNameRepository:
    """Thread-safe JSON persistence for admin-assigned browser display names (`listener_names.json`)."""

    def __init__(self, state_path: Path) -> None:
        self._store = JsonFileStore(
            Path(state_path),
            default_factory=lambda: {"names": {}, "updated_at": {}},
        )

    def get_all(self) -> dict[str, str]:
        """Return all non-empty listener display names keyed by browser_id."""
        data = self._store.read()
        raw = data.get("names")
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in sorted(raw.items()) if str(v).strip()}

    def set_name(self, browser_id: str, display_name: str) -> None:
        """Persist a display name, or remove the entry when cleared."""
        cleaned = display_name.strip()
        now_iso = datetime.now(timezone.utc).isoformat()

        def _apply(state: dict[str, Any]) -> None:
            names = state.setdefault("names", {})
            updated_at = state.setdefault("updated_at", {})
            if not cleaned:
                names.pop(browser_id, None)
                updated_at.pop(browser_id, None)
                return
            names[browser_id] = cleaned
            updated_at[browser_id] = now_iso

        self._store.mutate(_apply)


class FileSystemArchivePathValidator:
    """Validates archive-relative audio paths against the configured archive root."""

    def __init__(self, archive_dir: Path) -> None:
        self._archive_dir = Path(archive_dir)

    def validate(self, rel_path: str) -> str | None:
        """Return normalized POSIX relative path if it points to an existing supported audio file."""
        if not rel_path or rel_path.startswith("/") or "\x00" in rel_path:
            return None
        root = self._archive_dir.resolve()
        try:
            target = (root / rel_path).resolve()
        except OSError:
            return None
        if not target.is_relative_to(root) or not target.is_file():
            return None
        if target.suffix.lower() not in _SUPPORTED_AUDIO_EXTENSIONS:
            return None
        return target.relative_to(root).as_posix()


class YamlStationIdsProvider:
    """Reads configured station IDs live (mtime-cached) from config/stations.yaml."""

    def __init__(self, station_config_path: Path) -> None:
        self._path = Path(station_config_path)
        self._lock = threading.Lock()
        self._cached_mtime_ns: int | None = None
        self._cached_ids: set[str] = set()

    def get_station_ids(self) -> set[str]:
        """Return station IDs defined under the top-level `stations` mapping."""
        try:
            mtime_ns = self._path.stat().st_mtime_ns
        except OSError:
            with self._lock:
                self._cached_mtime_ns = None
                self._cached_ids = set()
            return set()

        with self._lock:
            if self._cached_mtime_ns == mtime_ns:
                return set(self._cached_ids)

        data = load_yaml_mapping(self._path)
        stations = data.get("stations")
        ids = set(stations.keys()) if isinstance(stations, dict) else set()
        with self._lock:
            self._cached_mtime_ns = mtime_ns
            self._cached_ids = ids
            return set(ids)
