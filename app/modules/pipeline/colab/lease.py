"""Durable Colab session lease tracking and `colab status` parser for idle-session reaping."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from typing import Any

from app.core.timezone import IST, format_ist_timestamp, now_ist

_SESSION_HEADER_RE = re.compile(
    r"^\s*\[([^\]]+)\].*?\bStatus:\s*([A-Za-z0-9_-]+)",
    re.IGNORECASE,
)
_SESSION_TS_RE = re.compile(r"(?P<ist>IST-)?(?P<timestamp>\d{8}-\d{6})$")
_COLAB_ENDPOINT_RE = re.compile(
    r"\b((?:gpu|tpu|cpu)-[a-z0-9]+(?:-[a-z0-9]+){2,})\b",
    re.IGNORECASE,
)


def extract_colab_endpoint(text: str | None) -> str | None:
    """Extract a server-assigned Colab VM endpoint ID (e.g. `gpu-t4-s-...`) from CLI output."""
    if not text:
        return None
    m = _COLAB_ENDPOINT_RE.search(text)
    return m.group(1) if m else None


def parse_colab_sessions_endpoints(output: str | None) -> set[str]:
    """Extract all server-assigned Colab VM endpoint IDs from `colab sessions` output."""
    if not output:
        return set()
    return {m.group(1) for m in _COLAB_ENDPOINT_RE.finditer(output)}


def append_session_audit_log(
    path: Path | None,
    *,
    event: str,
    session_name: str,
    endpoint: str | None = None,
    gpu: str | None = None,
    owner_pid: int | None = None,
    detail: str | None = None,
) -> None:
    """Append a durable one-line audit entry to `logs/colab_sessions.log` (best-effort)."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        now_str = format_ist_timestamp(now_ist())
        pid_val = owner_pid if owner_pid is not None else os.getpid()
        parts = [
            now_str,
            f"event={event}",
            f"session={session_name}",
            f"endpoint={endpoint or '-'}",
            f"gpu={gpu or '-'}",
            f"pid={pid_val}",
        ]
        if detail:
            parts.append(f"detail={detail.replace(chr(10), ' ').strip()}")
        with path.open("a", encoding="utf-8") as fh:
            fh.write(" | ".join(parts) + "\n")
    except OSError:
        pass


@dataclass(frozen=True)
class ColabSessionLease:
    """Durable on-disk lease written before `colab new` and cleared after verified `colab stop`."""

    session_name: str
    owner_pid: int
    started_at: float
    last_activity_at: float
    max_runtime_sec: float = 10800.0
    endpoint: str | None = None

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "session_name": self.session_name,
            "owner_pid": self.owner_pid,
            "started_at": self.started_at,
            "last_activity_at": self.last_activity_at,
            "max_runtime_sec": self.max_runtime_sec,
        }
        if self.endpoint:
            data["endpoint"] = self.endpoint
        return data

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ColabSessionLease | None:
        name = str(raw.get("session_name") or "").strip()
        if not name:
            return None
        try:
            owner_pid = int(raw.get("owner_pid") or 0)
            started_at = float(raw.get("started_at") or 0.0)
            last_activity_at = float(raw.get("last_activity_at") or started_at)
            max_runtime_sec = max(0.0, float(raw.get("max_runtime_sec") or 10800.0))
        except (TypeError, ValueError):
            return None
        endpoint_raw = str(raw.get("endpoint") or "").strip() or None
        return cls(
            session_name=name,
            owner_pid=owner_pid,
            started_at=started_at,
            last_activity_at=last_activity_at,
            max_runtime_sec=max_runtime_sec,
            endpoint=endpoint_raw,
        )


@dataclass(frozen=True)
class ColabStatusSession:
    """Parsed row from `colab status` output for a Taranga-managed session."""

    session_name: str
    status: str  # Uppercase, e.g. "IDLE" or "BUSY"
    started_at_utc: float | None = None


def is_pid_alive(pid: int) -> bool:
    """Return True if a local OS process with `pid` exists."""
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def read_session_lease(path: Path | None) -> ColabSessionLease | None:
    """Read the current Colab session lease from disk, returning None if absent or malformed."""
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    return ColabSessionLease.from_dict(data)


def write_session_lease(path: Path | None, lease: ColabSessionLease) -> None:
    """Atomically persist a Colab session lease to disk."""
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(lease.to_dict(), indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass


def touch_session_lease(path: Path | None, session_name: str, *, now_ts: float | None = None) -> None:
    """Update `last_activity_at` on the matching lease file without altering ownership."""
    lease = read_session_lease(path)
    if lease is None or lease.session_name != session_name:
        return
    ts = time.time() if now_ts is None else now_ts
    write_session_lease(
        path,
        ColabSessionLease(
            session_name=lease.session_name,
            owner_pid=lease.owner_pid,
            started_at=lease.started_at,
            last_activity_at=ts,
            max_runtime_sec=lease.max_runtime_sec,
        ),
    )


def clear_session_lease(path: Path | None, *, session_name: str | None = None) -> None:
    """Remove the lease file (optionally only if it still points to `session_name`)."""
    if path is None or not path.exists():
        return
    if session_name is not None:
        current = read_session_lease(path)
        if current is not None and current.session_name != session_name:
            return
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def parse_session_started_utc(session_name: str) -> float | None:
    """Parse an IST or legacy UTC epoch from a Colab session name."""
    match = _SESSION_TS_RE.search(session_name)
    if not match:
        return None
    try:
        tz = IST if match.group("ist") else timezone.utc
        dt = datetime.strptime(match.group("timestamp"), "%Y%m%d-%H%M%S").replace(tzinfo=tz)
        return dt.timestamp()
    except ValueError:
        return None


def parse_colab_status_sessions(stdout: str, *, session_prefix: str) -> list[ColabStatusSession]:
    """Extract all `<session_prefix>-*` sessions and their statuses from `colab status` output."""
    prefix = f"{session_prefix.strip()}-"
    found: list[ColabStatusSession] = []
    seen: set[str] = set()
    for line in (stdout or "").splitlines():
        match = _SESSION_HEADER_RE.match(line)
        if not match:
            continue
        name = match.group(1).strip()
        if not name.startswith(prefix) or name in seen:
            continue
        seen.add(name)
        status = match.group(2).strip().upper()
        found.append(
            ColabStatusSession(
                session_name=name,
                status=status,
                started_at_utc=parse_session_started_utc(name),
            )
        )
    return found


def is_lease_protecting_session(
    lease: ColabSessionLease | None,
    session_name: str,
    *,
    now_ts: float,
    idle_grace_sec: float,
    max_runtime_sec: float,
    pid_alive_fn=is_pid_alive,
) -> bool:
    """Return True if a live local owner recently touched this session and is within max runtime."""
    if lease is None or lease.session_name != session_name:
        return False
    if not pid_alive_fn(lease.owner_pid):
        return False
    eff_max_rt = max_runtime_sec if max_runtime_sec > 0 else lease.max_runtime_sec
    if eff_max_rt > 0 and (now_ts - lease.started_at) > eff_max_rt:
        return False
    if idle_grace_sec > 0 and (now_ts - lease.last_activity_at) > idle_grace_sec:
        return False
    return True
