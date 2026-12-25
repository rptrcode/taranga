"""Thread-safe, in-memory-cached atomic JSON file store for small runtime state."""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
from typing import Any, Callable, TypeVar

_LOG = logging.getLogger(__name__)
_T = TypeVar("_T")


class JsonFileStore:
    """Thread-safe JSON persistence with zero-I/O cached reads and atomic writes.

    Intended for small, low-write runtime state (such as sync job history,
    recurring sync schedules, UI setting overrides, and listener display names).
    Reads are served from memory after initial load so background polling loops
    never touch the filesystem while idle.
    """

    def __init__(
        self,
        path: Path,
        *,
        default_factory: Callable[[], dict[str, Any]],
    ) -> None:
        self.path = Path(path)
        self._default_factory = default_factory
        self._lock = threading.Lock()
        self._loaded = False
        self._cache: dict[str, Any] = {}

    def read(self) -> dict[str, Any]:
        """Return a deep copy of the current state (loads from disk only once)."""
        with self._lock:
            self._ensure_loaded_locked()
            return copy.deepcopy(self._cache)

    def mutate(self, updater: Callable[[dict[str, Any]], _T]) -> _T:
        """Apply `updater` under a lock and atomically persist to disk if state changed."""
        with self._lock:
            self._ensure_loaded_locked()
            working = copy.deepcopy(self._cache)
            result = updater(working)
            if working != self._cache:
                self._write_atomic_locked(working)
                self._cache = working
            return result

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        if self.path.is_file():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._cache = raw
                    self._loaded = True
                    return
                _LOG.warning(
                    "Ignoring non-object JSON state at %s; using default state",
                    self.path,
                )
            except (OSError, ValueError) as exc:
                _LOG.warning(
                    "Failed to load JSON state at %s (%s); using default state",
                    self.path,
                    exc,
                )
        self._cache = self._default_factory()
        self._loaded = True

    def _write_atomic_locked(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
        tmp_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=str(self.path.parent),
                prefix=f".{self.path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                handle.write(serialized)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_path, self.path)
            tmp_path = None
        finally:
            if tmp_path is not None and tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
