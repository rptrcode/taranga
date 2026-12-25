"""Domain models and key helpers for the favorites module."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def make_program_key(station_id: str, schedule_date: str, slot_time: str) -> str:
    """Build the canonical program composite key shared by favorites and tags."""
    return f"{station_id.strip()}|{schedule_date.strip()}|{slot_time.strip()}"


@dataclass(frozen=True)
class FavoriteProgram:
    """A saved favorite broadcast slot stored in SQLite."""

    station_id: str
    station_name: str
    schedule_date: str
    slot_time: str
    program_kn: str = ""
    program_en: str = ""
    program_rom: str = ""
    archive_files: list[dict[str, Any]] = field(default_factory=list)
    created_at: str = ""

    @property
    def key(self) -> str:
        return make_program_key(self.station_id, self.schedule_date, self.slot_time)

    def to_dict(self) -> dict[str, Any]:
        """Serialize to the legacy `/api/favorites` item contract."""
        return {
            "key": self.key,
            "station_id": self.station_id,
            "station_name": self.station_name,
            "schedule_date": self.schedule_date,
            "slot_time": self.slot_time,
            "program_kn": self.program_kn,
            "program_en": self.program_en,
            "program_rom": self.program_rom,
            "archive_files": list(self.archive_files),
            "created_at": self.created_at,
        }
