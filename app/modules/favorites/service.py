"""Pure domain service for shared/legacy favorites."""

from __future__ import annotations

import logging
import re
from typing import Any

from app.core.exceptions import ValidationError

from .interfaces import FavoritesRepositoryProtocol, ScheduleDataLookupProtocol
from .models import FavoriteProgram, make_program_key

_LOG = logging.getLogger(__name__)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def _validate_slot_identity(station_id: str, schedule_date: str, slot_time: str) -> tuple[str, str, str]:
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


class FavoritesService:
    """Manages shared/legacy favorites and enriches entries from live schedule data when available."""

    def __init__(
        self,
        repository: FavoritesRepositoryProtocol,
        schedule_lookup: ScheduleDataLookupProtocol | None = None,
    ) -> None:
        self._repo = repository
        self._schedule_lookup = schedule_lookup

    def list_favorites(self) -> dict[str, Any]:
        """Return all saved favorites (enriched with live schedule metadata if present) and their keys."""
        items = self._repo.list_all()
        schedule_cache: dict[str, dict[str, Any] | None] = {}
        enriched: list[dict[str, Any]] = []

        for item in items:
            payload = item.to_dict()
            if self._schedule_lookup is not None:
                if item.station_id not in schedule_cache:
                    schedule_cache[item.station_id] = self._schedule_lookup.load_station_schedule(
                        item.station_id
                    )
                self._enrich_from_schedule(payload, schedule_cache[item.station_id])
            enriched.append(payload)

        return {
            "favorites": enriched,
            "keys": [entry["key"] for entry in enriched],
        }

    def add_favorite(
        self,
        *,
        station_id: str,
        station_name: str = "",
        schedule_date: str,
        slot_time: str,
        program_kn: str = "",
        program_en: str = "",
        program_rom: str = "",
        archive_files: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Save a broadcast to shared favorites and return the refreshed list payload."""
        st_id, sched_date, s_time = _validate_slot_identity(station_id, schedule_date, slot_time)
        saved = self._repo.upsert(
            FavoriteProgram(
                station_id=st_id,
                station_name=station_name.strip(),
                schedule_date=sched_date,
                slot_time=s_time,
                program_kn=program_kn.strip(),
                program_en=program_en.strip(),
                program_rom=program_rom.strip(),
                archive_files=list(archive_files or []),
            )
        )
        _LOG.info("Saved favorite %s", saved.key)
        listed = self.list_favorites()
        return {
            "ok": True,
            "favorited": True,
            "key": saved.key,
            **listed,
        }

    def toggle_favorite(
        self,
        *,
        station_id: str,
        station_name: str = "",
        schedule_date: str,
        slot_time: str,
        program_kn: str = "",
        program_en: str = "",
        program_rom: str = "",
        archive_files: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Toggle a broadcast in/out of shared favorites and return the refreshed list payload."""
        st_id, sched_date, s_time = _validate_slot_identity(station_id, schedule_date, slot_time)
        if self._repo.exists(st_id, sched_date, s_time):
            self._repo.delete(st_id, sched_date, s_time)
            key = make_program_key(st_id, sched_date, s_time)
            _LOG.info("Removed favorite via toggle %s", key)
            listed = self.list_favorites()
            return {
                "ok": True,
                "favorited": False,
                "key": key,
                **listed,
            }
        return self.add_favorite(
            station_id=st_id,
            station_name=station_name,
            schedule_date=sched_date,
            slot_time=s_time,
            program_kn=program_kn,
            program_en=program_en,
            program_rom=program_rom,
            archive_files=archive_files,
        )

    def remove_favorite(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
    ) -> dict[str, Any]:
        """Remove a broadcast from shared favorites and return the refreshed list payload."""
        st_id, sched_date, s_time = _validate_slot_identity(station_id, schedule_date, slot_time)
        removed = self._repo.delete(st_id, sched_date, s_time)
        key = make_program_key(st_id, sched_date, s_time)
        _LOG.info("Deleted favorite %s (removed=%s)", key, removed)
        listed = self.list_favorites()
        return {
            "ok": True,
            "favorited": False,
            "removed": removed,
            "key": key,
            **listed,
        }

    @staticmethod
    def _enrich_from_schedule(entry: dict[str, Any], schedule_data: dict[str, Any] | None) -> None:
        if not isinstance(schedule_data, dict):
            return
        if not entry["station_name"] and schedule_data.get("station_name"):
            entry["station_name"] = str(schedule_data["station_name"])
        days = schedule_data.get("days")
        target_slots: list[Any] = []
        if isinstance(days, dict):
            day_entry = days.get(entry["schedule_date"])
            if isinstance(day_entry, dict):
                target_slots = list(day_entry.get("slots") or [])
            elif isinstance(day_entry, list):
                target_slots = list(day_entry)
        elif isinstance(days, list):
            for day in days:
                if isinstance(day, dict) and str(day.get("date") or "") == entry["schedule_date"]:
                    target_slots = list(day.get("slots") or [])
                    break
        for slot in target_slots:
            if not isinstance(slot, dict) or str(slot.get("time") or "") != entry["slot_time"]:
                continue
            prog = slot.get("program")
            kn = slot.get("program_kn") or (prog.get("kn") if isinstance(prog, dict) else (prog if isinstance(prog, str) else ""))
            en = slot.get("program_en") or (prog.get("en") if isinstance(prog, dict) else "")
            rom = slot.get("program_rom") or (prog.get("rom") if isinstance(prog, dict) else "")
            if not entry["program_kn"] and kn:
                entry["program_kn"] = str(kn)
            if not entry["program_en"] and en:
                entry["program_en"] = str(en)
            if not entry["program_rom"] and rom:
                entry["program_rom"] = str(rom)
            for field_name in ("heading", "subheading"):
                localized = slot.get(field_name)
                if isinstance(localized, dict):
                    entry[field_name] = {
                        str(language): str(value)
                        for language, value in localized.items()
                        if value
                    }
            if not entry["archive_files"] and isinstance(slot.get("archive_files"), list):
                entry["archive_files"] = list(slot["archive_files"])
            return
