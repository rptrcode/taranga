"""Shared timezone helpers for user-visible timestamps."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def now_ist() -> datetime:
    """Return the current time as an aware Indian Standard Time value."""
    return datetime.now(IST)


def format_ist_timestamp(value: datetime | str) -> str:
    """Format a timestamp as `YYYY-MM-DD HH:MM:SS IST`, treating naive input as IST."""
    if isinstance(value, str):
        raw = value.strip()
        if raw.endswith("Z"):
            raw = f"{raw[:-1]}+00:00"
        value = datetime.fromisoformat(raw)
    if value.tzinfo is None:
        value = value.replace(tzinfo=IST)
    return f"{value.astimezone(IST):%Y-%m-%d %H:%M:%S} IST"
