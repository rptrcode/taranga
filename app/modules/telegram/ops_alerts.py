"""Pure health evaluators & formatters for #38 Proactive Telegram Ops Alerts."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
import re
import shutil
from typing import Any, Callable
from zoneinfo import ZoneInfo

import httpx

_IST_TZ = ZoneInfo("Asia/Kolkata")
_QUIET_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")
_HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_AUDIO_SUFFIXES: frozenset[str] = frozenset({".mp3", ".m4a", ".wav", ".ogg", ".aac"})


def is_within_quiet_hours(quiet_hours_ist: str, now_ist: datetime) -> bool:
    """Return True if `now_ist` falls inside an `HH:MM-HH:MM` window (supports overnight wrap)."""
    match = _QUIET_RE.fullmatch((quiet_hours_ist or "").strip())
    if not match:
        return False
    start_m = int(match.group(1)) * 60 + int(match.group(2))
    end_m = int(match.group(3)) * 60 + int(match.group(4))
    cur_m = now_ist.hour * 60 + now_ist.minute
    if start_m == end_m:
        return False
    if start_m < end_m:
        return start_m <= cur_m < end_m
    return cur_m >= start_m or cur_m < end_m


def is_past_hhmm(target_hhmm: str, now_ist: datetime) -> bool:
    """Return True if `now_ist` is at or after `HH:MM` on the current IST day."""
    match = _HHMM_RE.fullmatch((target_hhmm or "").strip())
    if not match:
        return False
    target_m = int(match.group(1)) * 60 + int(match.group(2))
    return (now_ist.hour * 60 + now_ist.minute) >= target_m


def check_disk_space(
    archive_dir: Path,
    *,
    min_free_gb: float,
    max_used_pct: float,
) -> dict[str, Any] | None:
    """Return a finding dict if free disk GB or used % breaches configured thresholds."""
    if min_free_gb <= 0 and max_used_pct <= 0:
        return None
    probe_dir = archive_dir if archive_dir.exists() else archive_dir.parent
    if not probe_dir.exists():
        return None
    try:
        usage = shutil.disk_usage(probe_dir)
    except OSError:
        return None
    total_gb = usage.total / (1024**3) if usage.total else 0.0
    free_gb = usage.free / (1024**3)
    used_pct = (usage.used / usage.total * 100.0) if usage.total else 0.0

    low_free = min_free_gb > 0 and free_gb < min_free_gb
    high_used = max_used_pct > 0 and used_pct >= max_used_pct
    if not (low_free or high_used):
        return None
    return {
        "key": "disk_space",
        "severity": "critical",
        "summary": f"Low disk space: {free_gb:.1f} GB free ({used_pct:.1f}% used of {total_gb:.0f} GB)",
        "free_gb": round(free_gb, 2),
        "used_pct": round(used_pct, 1),
    }


def check_stale_stations(
    archive_dir: Path,
    *,
    station_ids: list[str],
    stale_hours: float,
    ignored_stations: tuple[str, ...] = (),
    now_ts: float | None = None,
) -> dict[str, Any] | None:
    """Return a finding dict if any non-ignored station has no archive recording newer than `stale_hours`."""
    if stale_hours <= 0 or not station_ids or not archive_dir.is_dir():
        return None
    ignored = {s.strip() for s in ignored_stations if s.strip()}
    targets = [s for s in station_ids if s not in ignored]
    if not targets:
        return None

    latest_mtime_by_station: dict[str, float] = {}
    target_set = set(targets)
    for path in archive_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in _AUDIO_SUFFIXES:
            continue
        matched_st = next((part for part in path.parts if part in target_set), None)
        if not matched_st:
            continue
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime > latest_mtime_by_station.get(matched_st, 0.0):
            latest_mtime_by_station[matched_st] = mtime

    ref_ts = datetime.now(_IST_TZ).timestamp() if now_ts is None else float(now_ts)
    cutoff_sec = stale_hours * 3600.0
    stale_list: list[str] = []
    for st_id in targets:
        latest = latest_mtime_by_station.get(st_id)
        if latest is None:
            stale_list.append(f"{st_id} (no recordings)")
        elif (ref_ts - latest) > cutoff_sec:
            age_h = (ref_ts - latest) / 3600.0
            stale_list.append(f"{st_id} ({age_h:.0f}h ago)")

    if not stale_list:
        return None
    return {
        "key": "stale_stations",
        "severity": "warning",
        "summary": f"Stale stations (>{stale_hours:.0f}h): {', '.join(stale_list)}",
        "stations": stale_list,
    }


def check_pending_wavs(pending_wavs_dir: Path, *, max_pending_wavs: int) -> dict[str, Any] | None:
    """Return a finding dict if `pending_wavs_dir` contains more than `max_pending_wavs` `.wav` files."""
    if max_pending_wavs <= 0 or not pending_wavs_dir.is_dir():
        return None
    count = sum(1 for p in pending_wavs_dir.rglob("*.wav") if p.is_file())
    if count <= max_pending_wavs:
        return None
    return {
        "key": "pending_wavs",
        "severity": "warning",
        "summary": f"Pending WAV backlog: {count} files (threshold: {max_pending_wavs})",
        "count": count,
    }


def check_colab_cu(
    colab_usage: dict[str, Any] | None,
    *,
    min_colab_cu: float,
) -> dict[str, Any] | None:
    """Return a finding dict if Colab CU balance is available and below `min_colab_cu`."""
    if min_colab_cu <= 0 or not isinstance(colab_usage, dict) or not colab_usage.get("available"):
        return None
    raw_bal = colab_usage.get("balance_cu")
    try:
        balance = float(raw_bal)
    except (TypeError, ValueError):
        return None
    if balance >= min_colab_cu:
        return None
    return {
        "key": "colab_cu",
        "severity": "warning",
        "summary": f"Low Colab CU balance: {balance:.1f} CU remaining (threshold: {min_colab_cu:.1f} CU)",
        "balance_cu": balance,
    }


def probe_stream_url(url: str, timeout_seconds: float = 8.0) -> tuple[bool, str]:
    """Perform a lightweight GET/HEAD check on a live `.m3u8` URL."""
    try:
        with httpx.Client(timeout=timeout_seconds, follow_redirects=True) as client:
            resp = client.get(url)
            if resp.status_code >= 400:
                return False, f"HTTP {resp.status_code}"
            return True, f"HTTP {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        return False, exc.__class__.__name__


def check_live_streams(
    stations_manifest: list[dict[str, Any]],
    *,
    timeout_seconds: float = 8.0,
    probe_fn: Callable[[str, float], tuple[bool, str]] = probe_stream_url,
) -> dict[str, Any] | None:
    """Probe each configured live `.m3u8` URL and report broken/rotated streams."""
    broken: list[str] = []
    for st in stations_manifest:
        url = str(st.get("live_stream_url") or "").strip()
        if not url:
            continue
        ok, detail = probe_fn(url, timeout_seconds)
        if not ok:
            broken.append(f"{st.get('id', '?')} ({detail})")
    if not broken:
        return None
    return {
        "key": "live_streams",
        "severity": "warning",
        "summary": f"Live stream issue(s): {', '.join(broken)}",
        "broken": broken,
    }


def build_daily_digest(
    *,
    archive_dir: Path,
    pending_wavs_dir: Path,
    colab_usage: dict[str, Any] | None,
    active_listeners: int,
    now_ist: datetime | None = None,
) -> str:
    """Build a compact 1-message morning health digest for Telegram (sent silently)."""
    now = now_ist or datetime.now(_IST_TZ)
    yesterday = (now - timedelta(days=1)).date()
    y_prefix = yesterday.strftime("%d%m%y")

    y_files = 0
    y_stations: set[str] = set()
    if archive_dir.is_dir():
        for path in archive_dir.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in _AUDIO_SUFFIXES:
                continue
            if any(part.startswith(y_prefix) for part in path.parts):
                y_files += 1
                if len(path.parts) >= 2:
                    y_stations.add(path.parent.name)

    pending_wavs = (
        sum(1 for p in pending_wavs_dir.rglob("*.wav") if p.is_file())
        if pending_wavs_dir.is_dir()
        else 0
    )

    disk_text = "n/a"
    probe_dir = archive_dir if archive_dir.exists() else archive_dir.parent
    if probe_dir.exists():
        try:
            u = shutil.disk_usage(probe_dir)
            free_gb = u.free / (1024**3)
            used_pct = (u.used / u.total * 100.0) if u.total else 0.0
            disk_text = f"{free_gb:.1f} GB free ({used_pct:.0f}% used)"
        except OSError:
            pass

    colab_text = "unavailable"
    if isinstance(colab_usage, dict) and colab_usage.get("available"):
        bal = colab_usage.get("balance_cu")
        colab_text = f"{bal} CU" if bal is not None else "ok"

    lines = [
        f"☀️ Taranga Daily Health Digest ({now.strftime('%d %b %Y')})",
        f"- Yesterday ({yesterday.isoformat()}): {y_files} audio file(s) across {len(y_stations)} station(s)",
        f"- Disk: {disk_text}",
        f"- Pending WAVs: {pending_wavs}",
        f"- Colab Quota: {colab_text}",
        f"- Active Listeners: {active_listeners}",
    ]
    return "\n".join(lines)
