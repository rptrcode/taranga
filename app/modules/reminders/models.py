"""Domain models for program reminders and native Android Calendar sync."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

VALID_WEEKDAYS: tuple[str, ...] = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
VALID_REPEAT_TYPES: tuple[str, ...] = (
    "once",
    "daily",
    "weekdays",
    "weekends",
    "weekly",
    "monthly",
)


@dataclass(frozen=True)
class RemindersConfig:
    """Live YAML-backed configuration for reminders and iCalendar feeds."""

    timezone: str = "Asia/Kolkata"
    calendar_name: str = "Taranga Radio Reminders"
    calendar_description: str = "Program reminders from Taranga (All India Radio / Akashvani)"
    calendar_refresh_minutes: int = 30
    default_duration_minutes: int = 30
    min_duration_minutes: int = 5
    max_duration_minutes: int = 240
    default_lead_minutes: int = 10
    lead_minutes_presets: tuple[int, ...] = (0, 5, 10, 15, 30, 60)
    repeat_types: tuple[str, ...] = VALID_REPEAT_TYPES
    public_base_url: str = ""
    max_reminders: int = 200

    def to_dict(self) -> dict[str, Any]:
        return {
            "timezone": self.timezone,
            "calendar_name": self.calendar_name,
            "calendar_description": self.calendar_description,
            "calendar_refresh_minutes": self.calendar_refresh_minutes,
            "default_duration_minutes": self.default_duration_minutes,
            "min_duration_minutes": self.min_duration_minutes,
            "max_duration_minutes": self.max_duration_minutes,
            "default_lead_minutes": self.default_lead_minutes,
            "lead_minutes_presets": list(self.lead_minutes_presets),
            "repeat_types": list(self.repeat_types),
            "public_base_url": self.public_base_url,
            "max_reminders": self.max_reminders,
        }


@dataclass(frozen=True)
class ProgramReminder:
    """A one-time or recurring radio program reminder synced via RFC 5545 .ics."""

    id: int
    station_id: str
    station_name: str = ""
    program_kn: str = ""
    program_en: str = ""
    program_rom: str = ""
    schedule_date: str = ""  # YYYY-MM-DD (first/only occurrence date)
    slot_time: str = ""  # HH:MM (24h IST)
    duration_minutes: int = 30
    repeat_type: str = "once"  # once | daily | weekdays | weekends | weekly | monthly
    repeat_days: tuple[str, ...] = field(default_factory=tuple)  # e.g. ("MO", "WE", "FR")
    repeat_until: str = ""  # Optional YYYY-MM-DD end date for recurring reminders
    lead_minutes: int = 10
    enabled: bool = True
    notes: str = ""
    sequence: int = 0
    created_at: str = ""
    updated_at: str = ""

    def display_title(self) -> str:
        """Return the best available title for calendar summaries."""
        for candidate in (self.program_kn, self.program_en, self.program_rom):
            text = (candidate or "").strip()
            if text:
                return text
        return f"Taranga Program ({self.slot_time})"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "station_id": self.station_id,
            "station_name": self.station_name,
            "program_kn": self.program_kn,
            "program_en": self.program_en,
            "program_rom": self.program_rom,
            "schedule_date": self.schedule_date,
            "slot_time": self.slot_time,
            "duration_minutes": self.duration_minutes,
            "repeat_type": self.repeat_type,
            "repeat_days": list(self.repeat_days),
            "repeat_until": self.repeat_until,
            "lead_minutes": self.lead_minutes,
            "enabled": self.enabled,
            "notes": self.notes,
            "sequence": self.sequence,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
