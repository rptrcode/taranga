"""JSON runtime repository and live ui_settings.yaml provider for the settings module."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import threading
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.json_store import JsonFileStore


class SettingsRepository:
    """Thread-safe JSON persistence for shared UI setting overrides (`user_settings.json`)."""

    def __init__(self, state_path: Path) -> None:
        self._store = JsonFileStore(
            Path(state_path),
            default_factory=lambda: {"settings": {}, "updated_at": {}},
        )

    def get_all(self) -> dict[str, str]:
        """Return all saved user setting overrides sorted by key."""
        data = self._store.read()
        raw = data.get("settings")
        if not isinstance(raw, dict):
            return {}
        return {str(k): str(v) for k, v in sorted(raw.items())}

    def upsert_many(self, updates: dict[str, str]) -> None:
        """Insert or update multiple settings in a single atomic JSON write."""
        if not updates:
            return
        now_iso = datetime.now(timezone.utc).isoformat()

        def _apply(state: dict[str, Any]) -> None:
            settings = state.setdefault("settings", {})
            updated_at = state.setdefault("updated_at", {})
            for key, value in updates.items():
                settings[str(key)] = str(value)
                updated_at[str(key)] = now_iso

        self._store.mutate(_apply)

    def clear_except(self, preserved_keys: frozenset[str]) -> None:
        """Delete saved overrides while keeping any keys listed in preserved_keys."""

        def _apply(state: dict[str, Any]) -> None:
            settings = state.get("settings")
            updated_at = state.get("updated_at")
            if not isinstance(settings, dict):
                state["settings"] = {}
                state["updated_at"] = {}
                return
            state["settings"] = {
                str(k): str(v) for k, v in settings.items() if str(k) in preserved_keys
            }
            if isinstance(updated_at, dict):
                state["updated_at"] = {
                    str(k): str(v) for k, v in updated_at.items() if str(k) in preserved_keys
                }
            else:
                state["updated_at"] = {}

        self._store.mutate(_apply)


class YamlSettingsProvider:
    """Reads config/ui_settings.yaml live (mtime-cached) without requiring a server restart."""

    def __init__(self, yaml_path: Path) -> None:
        self._yaml_path = Path(yaml_path)
        self._lock = threading.Lock()
        self._cached_sig: tuple[int, int] | None = None
        self._cached_defaults: dict[str, str] = {}

    def load_defaults(self) -> dict[str, str]:
        """Parse scalar settings from ui_settings.yaml into string values."""
        try:
            stat = self._yaml_path.stat()
            sig = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            with self._lock:
                self._cached_sig = None
                self._cached_defaults = {}
            return {}

        with self._lock:
            if self._cached_sig == sig:
                return dict(self._cached_defaults)

        raw = load_yaml_mapping(self._yaml_path)
        out: dict[str, str] = {}
        for key, value in raw.items():
            if value is None or isinstance(value, (dict, list)):
                continue
            clean_key = str(key).strip()
            if not clean_key:
                continue
            if isinstance(value, bool):
                out[clean_key] = "true" if value else "false"
            else:
                out[clean_key] = str(value).strip()

        with self._lock:
            self._cached_sig = sig
            self._cached_defaults = out
            return dict(out)
