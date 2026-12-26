"""Shared subprocess environment and user-local executable resolution helpers."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys


def _user_bin_dirs() -> tuple[Path, ...]:
    """Return standard user-local executable directories that systemd/cron often omit from PATH."""
    home = Path.home()
    return (
        Path(sys.executable).resolve().parent,
        home / ".local" / "bin",
        home / ".local" / "share" / "google-colab-cli" / "venv" / "bin",
    )


def build_subprocess_env(base_env: dict[str, str] | None = None) -> dict[str, str]:
    """Return a copy of the process environment with venv and ~/.local/bin ensured on PATH."""
    env = dict(os.environ if base_env is None else base_env)
    raw_path = env.get("PATH", "")
    parts = [p for p in raw_path.split(os.pathsep) if p]
    seen = set(parts)
    for candidate in _user_bin_dirs():
        c_str = str(candidate)
        if c_str not in seen and candidate.is_dir():
            parts.append(c_str)
            seen.add(c_str)
    env["PATH"] = os.pathsep.join(parts)
    return env


def resolve_executable(preferred: str, *, extra_candidates: tuple[Path, ...] = ()) -> str | None:
    """Resolve an executable from an explicit path, active venv, PATH, or user-local bin dirs."""
    raw = (preferred or "").strip()
    if not raw:
        return None

    # 1. Explicit path (absolute, relative with separator, or ~/...)
    if "/" in raw or raw.startswith("~"):
        explicit = Path(raw).expanduser()
        if explicit.is_file() and os.access(explicit, os.X_OK):
            return str(explicit)
        return None

    # 2. Active virtualenv bin directory
    venv_bin = Path(sys.executable).resolve().parent / raw
    if venv_bin.is_file() and os.access(venv_bin, os.X_OK):
        return str(venv_bin)

    # 3. Current PATH
    on_path = shutil.which(raw)
    if on_path:
        return on_path

    # 4. Standard user-local bin directories (e.g. ~/.local/bin under systemd/cron)
    for directory in (*_user_bin_dirs(), *extra_candidates):
        candidate = directory / raw if directory.is_dir() else directory
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)

    return None
