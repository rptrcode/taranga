"""Domain models, validation constants, and pure helpers for the schedules module."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import re
from typing import Any

TRANSCRIPT_STATION_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
# Romanized output remains available to schedule extraction and search.
TRANSCRIPT_SOURCE_PATTERN = r"^[^./\\][^/\\]*_(clean_kannada|english|vaani_medium_kannada)\.txt$"
SCHEDULE_DATA_FILENAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*\.json$"

TRANSCRIPT_VARIANTS: dict[str, str] = {
    "clean_kannada": "kn",
    "english": "en",
}

_ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)")
_COMPACT_DATE_RE = re.compile(r"(?<!\d)(\d{4})(\d{2})(\d{2})(?!\d)")
_DMY_DATE_RE = re.compile(r"(?<!\d)(\d{2})[-_](\d{2})[-_](\d{4})(?!\d)")
_DMY6_DATE_RE = re.compile(r"(?<!\d)(\d{2})(\d{2})(\d{2})(?!\d)")
_TIME_HHMM_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*$")


@dataclass(frozen=True)
class TranscriptBulletin:
    """Metadata for a single broadcast bulletin and its readable transcript variants."""

    station_id: str
    date: str | None
    name: str
    variants: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "station_id": self.station_id,
            "date": self.date,
            "name": self.name,
            "variants": dict(self.variants),
        }


@dataclass(frozen=True)
class ProgramCatalog:
    """Canonical recurring show headings, slot catalogs, and carousel topic themes from YAML configs."""

    stations: dict[str, dict[str, list[dict[str, Any]]]]
    headings: list[dict[str, str]]
    common_program_headings: dict[str, list[str]]
    extra_english_headings: list[str] = field(default_factory=list)
    carousel_topics: list[dict[str, Any]] = field(default_factory=list)
    tag_translations: dict[str, dict[str, str]] = field(default_factory=dict)
    ui_strings: dict[str, dict[str, str]] = field(default_factory=dict)
    max_heading_chars: int = 50

    def to_dict(self) -> dict[str, Any]:
        return {
            "stations": self.stations,
            "headings": self.headings,
            "common_program_headings": self.common_program_headings,
            "extra_english_headings": list(self.extra_english_headings),
            "carousel_topics": list(self.carousel_topics),
            "tag_translations": dict(self.tag_translations),
            "ui_strings": {lang: dict(vals) for lang, vals in self.ui_strings.items()},
            "max_heading_chars": self.max_heading_chars,
        }


def parse_broadcast_date_from_filename(path: Path) -> date | None:
    """Extract a valid broadcast date from a transcript filename, or None if absent."""
    name = path.name
    for pattern, order in (
        (_ISO_DATE_RE, "ymd"),
        (_COMPACT_DATE_RE, "ymd"),
        (_DMY_DATE_RE, "dmy"),
        (_DMY6_DATE_RE, "dmy6"),
    ):
        match = pattern.search(name)
        if not match:
            continue
        try:
            if order == "ymd":
                return date(int(match[1]), int(match[2]), int(match[3]))
            if order == "dmy6":
                return date(2000 + int(match[3]), int(match[2]), int(match[1]))
            return date(int(match[3]), int(match[2]), int(match[1]))
        except ValueError:
            continue
    return None


def parse_time_to_minutes(time_str: str | None) -> int | None:
    """Convert an HH:MM (or HH:MM:SS) clock string to minutes since midnight."""
    if not time_str:
        return None
    match = _TIME_HHMM_RE.match(str(time_str))
    if not match:
        return None
    hours, minutes = int(match[1]), int(match[2])
    if 0 <= hours <= 23 and 0 <= minutes <= 59:
        return hours * 60 + minutes
    return None


def iter_schedule_days(payload: dict[str, Any]) -> list[tuple[str, list[dict[str, Any]]]]:
    """Normalize both dict-keyed (`days: {iso: {slots}}`) and list-shaped (`days: [{date, slots}]`) schedules."""
    raw_days = payload.get("days")
    out: list[tuple[str, list[dict[str, Any]]]] = []
    if isinstance(raw_days, dict):
        for iso_key, entry in raw_days.items():
            if isinstance(entry, dict):
                date_str = str(entry.get("date") or iso_key).strip()
                slots = entry.get("slots") if isinstance(entry.get("slots"), list) else []
            elif isinstance(entry, list):
                date_str = str(iso_key).strip()
                slots = entry
            else:
                continue
            if date_str:
                out.append((date_str, [s for s in slots if isinstance(s, dict)]))
    elif isinstance(raw_days, list):
        for entry in raw_days:
            if not isinstance(entry, dict):
                continue
            date_str = str(entry.get("date") or "").strip()
            slots = entry.get("slots") if isinstance(entry.get("slots"), list) else []
            if date_str:
                out.append((date_str, [s for s in slots if isinstance(s, dict)]))
    return out
