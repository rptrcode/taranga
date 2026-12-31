"""Domain models and normalization helpers for the tags module."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any

from app.core.exceptions import ValidationError

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")
_WHITESPACE_RE = re.compile(r"\s+")
_MAX_TAG_LEN = 80

_WEEKDAY_ALIASES = {
    "mon": "Monday",
    "monday": "Monday",
    "tue": "Tuesday",
    "tues": "Tuesday",
    "tuesday": "Tuesday",
    "wed": "Wednesday",
    "wednesday": "Wednesday",
    "thu": "Thursday",
    "thur": "Thursday",
    "thurs": "Thursday",
    "thursday": "Thursday",
    "fri": "Friday",
    "friday": "Friday",
    "sat": "Saturday",
    "saturday": "Saturday",
    "sun": "Sunday",
    "sunday": "Sunday",
}


def make_program_key(station_id: str, schedule_date: str, slot_time: str) -> str:
    """Build the canonical composite broadcast key (`station_id|YYYY-MM-DD|HH:MM`)."""
    return f"{station_id.strip()}|{schedule_date.strip()}|{slot_time.strip()}"


def normalize_tag(raw: str) -> str:
    """Trim and collapse internal whitespace in a topic tag."""
    cleaned = _WHITESPACE_RE.sub(" ", (raw or "").strip())
    if len(cleaned) > _MAX_TAG_LEN:
        raise ValidationError(f"Tag exceeds maximum length of {_MAX_TAG_LEN} characters.")
    return cleaned


def parse_tags_input(raw: str | list[str]) -> list[str]:
    """Parse a comma-separated string or list of tags into deduplicated canonical names."""
    parts = raw if isinstance(raw, list) else str(raw or "").split(",")
    seen: dict[str, str] = {}
    for item in parts:
        cleaned = normalize_tag(str(item))
        if cleaned and cleaned.lower() not in seen:
            seen[cleaned.lower()] = cleaned
    return list(seen.values())


def parse_keywords_input(raw: str | list[str]) -> list[str]:
    """Parse a comma-separated string or list of rule keywords into deduplicated terms."""
    parts = raw if isinstance(raw, list) else str(raw or "").split(",")
    seen: dict[str, str] = {}
    for item in parts:
        cleaned = _WHITESPACE_RE.sub(" ", str(item or "").strip())
        if cleaned and cleaned.lower() not in seen:
            seen[cleaned.lower()] = cleaned
    return list(seen.values())


def normalize_weekday(raw: str) -> str:
    """Normalize a weekday filter to canonical English name (Monday..Sunday) or empty string."""
    text = (raw or "").strip()
    if not text:
        return ""
    canonical = _WEEKDAY_ALIASES.get(text.lower())
    if not canonical:
        raise ValidationError(f"Invalid weekday filter: {raw!r}")
    return canonical


def validate_slot_identity(station_id: str, schedule_date: str, slot_time: str) -> tuple[str, str, str]:
    """Validate and normalize (station_id, schedule_date, slot_time)."""
    st_id = (station_id or "").strip()
    sched_date = (schedule_date or "").strip()
    s_time = (slot_time or "").strip()
    if not st_id:
        raise ValidationError("station_id is required.")
    if not _DATE_RE.fullmatch(sched_date):
        raise ValidationError("schedule_date must be in YYYY-MM-DD format.")
    if not _TIME_RE.fullmatch(s_time):
        raise ValidationError("slot_time must be in HH:MM (24-hour) format.")
    return st_id, sched_date, s_time


def validate_optional_slot_time(slot_time: str) -> str:
    """Validate an optional HH:MM time filter."""
    text = (slot_time or "").strip()
    if not text:
        return ""
    if not _TIME_RE.fullmatch(text):
        raise ValidationError("slot_time must be in HH:MM (24-hour) format.")
    return text


def time_to_minutes(hhmm: str) -> int | None:
    """Convert HH:MM to minutes since midnight, returning None if invalid."""
    if not _TIME_RE.fullmatch(hhmm):
        return None
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def date_to_weekday(iso_date: str) -> str:
    """Return canonical English weekday name (Monday..Sunday) for an ISO date, or empty string."""
    try:
        return date.fromisoformat(iso_date).strftime("%A")
    except ValueError:
        return ""


@dataclass(frozen=True)
class ManualTagRecord:
    """A manually attached topic tag stored in SQLite."""

    station_id: str
    station_name: str
    schedule_date: str
    slot_time: str
    tag: str
    program_kn: str = ""
    program_en: str = ""
    archive_files: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""

    @property
    def key(self) -> str:
        return make_program_key(self.station_id, self.schedule_date, self.slot_time)


@dataclass(frozen=True)
class TagRuleRecord:
    """A declarative auto-tag rule stored in SQLite."""

    id: int
    tag: str
    keywords: list[str] = field(default_factory=list)
    station_id: str = ""
    slot_time: str = ""
    time_tolerance_min: int = 5
    weekday: str = ""
    enabled: bool = True
    created_at: str = ""
    updated_at: str = ""

    def to_dict(self, *, match_count: int | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "tag": self.tag,
            "keywords": list(self.keywords),
            "station_id": self.station_id,
            "slot_time": self.slot_time,
            "time_tolerance_min": self.time_tolerance_min,
            "weekday": self.weekday,
            "enabled": self.enabled,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
        if match_count is not None:
            payload["match_count"] = match_count
        return payload


@dataclass(frozen=True)
class TagExclusionRecord:
    """A single-date exclusion suppressing an auto-applied tag on one broadcast."""

    id: int
    station_id: str
    schedule_date: str
    slot_time: str
    tag: str
    created_at: str = ""

    @property
    def key(self) -> str:
        return make_program_key(self.station_id, self.schedule_date, self.slot_time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "key": self.key,
            "station_id": self.station_id,
            "schedule_date": self.schedule_date,
            "slot_time": self.slot_time,
            "tag": self.tag,
            "created_at": self.created_at,
        }


@dataclass(frozen=True)
class ScheduleBroadcast:
    """A single broadcast slot loaded from `web/data/<station_id>.json` for rule evaluation."""

    station_id: str
    station_name: str
    schedule_date: str
    slot_time: str
    program_kn: str = ""
    program_en: str = ""
    program_rom: str = ""
    heading: dict[str, str] = field(default_factory=dict)
    subheading: dict[str, str] = field(default_factory=dict)
    archive_files: list[dict[str, Any]] = field(default_factory=list)
    syndicated_id: str = ""

    @property
    def key(self) -> str:
        return make_program_key(self.station_id, self.schedule_date, self.slot_time)
