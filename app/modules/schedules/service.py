"""Pure domain service for program catalogs, schedule JSON resolution, and admin transcripts."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

from app.core.exceptions import NotFoundError, ValidationError

from .interfaces import ProgramCatalogProvider, ScheduleDataRepository, TranscriptRepository
from .title_normalizer import normalize_schedule_payload
from .models import (
    ProgramCatalog,
    SCHEDULE_DATA_FILENAME_PATTERN,
    TRANSCRIPT_SOURCE_PATTERN,
    TRANSCRIPT_STATION_PATTERN,
    TranscriptBulletin,
)

_STATION_RE = re.compile(TRANSCRIPT_STATION_PATTERN)
_SOURCE_RE = re.compile(TRANSCRIPT_SOURCE_PATTERN)
_DATA_FILENAME_RE = re.compile(SCHEDULE_DATA_FILENAME_PATTERN)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_HHMM_RE = re.compile(r"^(\d{1,2}):(\d{2})$")
_IST_TZ = ZoneInfo("Asia/Kolkata")


def _parse_hhmm_minutes(raw: str) -> int | None:
    match = _HHMM_RE.fullmatch(raw.strip())
    if not match:
        return None
    hh, mm = int(match.group(1)), int(match.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def _extract_slots_for_date(payload: dict[str, Any], date_str: str) -> list[dict[str, Any]]:
    """Support both dict-keyed (`days[date]`) and list-based (`days: [{date, slots}]`) schedules."""
    days = payload.get("days")
    if days is None:
        days = payload.get("schedule")
    if isinstance(days, dict):
        entry = days.get(date_str)
        if isinstance(entry, list):
            return [s for s in entry if isinstance(s, dict)]
        if isinstance(entry, dict) and isinstance(entry.get("slots"), list):
            return [s for s in entry["slots"] if isinstance(s, dict)]
        return []
    if isinstance(days, list):
        for day in days:
            if isinstance(day, dict) and str(day.get("date") or "").strip() == date_str:
                slots = day.get("slots")
                return [s for s in slots if isinstance(s, dict)] if isinstance(slots, list) else []
    return []


def _slot_to_on_now_dict(slot: dict[str, Any]) -> dict[str, str]:
    prog = slot.get("program")
    if isinstance(prog, dict):
        kn = str(prog.get("kn") or slot.get("kn") or "").strip()
        en = str(prog.get("en") or slot.get("en") or "").strip()
        rom = str(prog.get("rom") or slot.get("rom") or "").strip()
    elif isinstance(prog, str):
        kn = prog.strip()
        en = str(slot.get("en") or "").strip()
        rom = str(slot.get("rom") or "").strip()
    else:
        kn = str(slot.get("kn") or slot.get("title") or "").strip()
        en = str(slot.get("en") or "").strip()
        rom = str(slot.get("rom") or "").strip()
    return {
        "time": str(slot.get("time") or "").strip(),
        "kn": kn,
        "en": en,
        "rom": rom,
    }


class SchedulesService:
    """Coordinates read-only schedule catalog, schedule JSON, and bulletin transcript operations."""

    def __init__(
        self,
        catalog_provider: ProgramCatalogProvider,
        transcript_repository: TranscriptRepository,
        schedule_data_repository: ScheduleDataRepository,
    ) -> None:
        self._catalog_provider = catalog_provider
        self._transcript_repo = transcript_repository
        self._schedule_data_repo = schedule_data_repository

    def get_program_catalog(self) -> ProgramCatalog:
        """Return canonical recurring show headings and slot catalogs for UI display."""
        return self._catalog_provider.get_catalog()

    def get_stations_manifest(self) -> list[dict[str, Any]]:
        """Build the station manifest from config/stations.yaml, enriching local schedule counts if present."""
        stations = self._catalog_provider.get_stations_manifest()
        for station in stations:
            summary = self._schedule_data_repo.read_station_summary(str(station["id"]))
            if summary is not None:
                station["days_count"], station["total_slots"] = summary
        return stations

    def list_transcripts(self, station_id: str | None = None) -> list[TranscriptBulletin]:
        """List available bulletin transcripts, optionally scoped to a single station."""
        if station_id is not None:
            if len(station_id) > 128 or not _STATION_RE.fullmatch(station_id):
                raise ValidationError("Invalid station_id.")
        return self._transcript_repo.list_bulletins(station_id=station_id)

    def get_transcript_text(self, station_id: str, source: str) -> str:
        """Read a single cleaned Kannada, English, or raw Vaani Medium transcript."""
        if len(station_id) > 128 or not _STATION_RE.fullmatch(station_id):
            raise ValidationError("Invalid station_id.")
        if len(source) > 255 or not _SOURCE_RE.fullmatch(source):
            raise ValidationError("Invalid transcript source filename.")

        text = self._transcript_repo.read_transcript(station_id, source)
        if text is None:
            raise NotFoundError("Schedule transcript unavailable.")
        return text

    def resolve_schedule_data_file(self, filename: str) -> Path:
        """Resolve a public generated schedule JSON file (stations.json or <station_id>.json)."""
        if not _DATA_FILENAME_RE.fullmatch(filename):
            raise NotFoundError("Schedule data file not found.")
        target = self._schedule_data_repo.resolve_data_file(filename)
        if target is None:
            raise NotFoundError("Schedule data file not found.")
        return target

    def load_normalized_schedule_json(self, filename: str) -> dict[str, Any]:
        """Read a station schedule JSON file and normalize program titles via config/title_cleanup.yaml."""
        target = self.resolve_schedule_data_file(filename)
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            return normalize_schedule_payload(payload)
        return payload

    def search_schedules(
        self,
        query: str,
        *,
        station_id: str | None = None,
        recorded_only: bool = True,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Search Kannada, English, romanized titles, and tags across dates and stations newest-first."""
        needle = query.strip().lower()
        if not needle:
            return []
        if station_id is not None and (len(station_id) > 128 or not _STATION_RE.fullmatch(station_id)):
            raise ValidationError("Invalid station_id.")

        manifest = self.get_stations_manifest()
        target_stations = [
            st for st in manifest if station_id is None or str(st.get("id")) == station_id
        ]
        max_results = max(1, min(200, int(limit)))
        hits: list[dict[str, Any]] = []

        for st in target_stations:
            st_id = str(st["id"])
            st_name = str(st.get("name") or st_id)
            st_name_kn = str(st.get("name_kn") or st_name)
            try:
                payload = self.load_normalized_schedule_json(f"{st_id}.json")
            except (NotFoundError, OSError, ValueError):
                continue

            days = payload.get("days") if isinstance(payload.get("days"), list) else []
            for day in days:
                if not isinstance(day, dict):
                    continue
                date_str = str(day.get("date") or "").strip()
                if not date_str:
                    continue
                slots = day.get("slots") if isinstance(day.get("slots"), list) else []
                for slot in slots:
                    if not isinstance(slot, dict):
                        continue
                    files = slot.get("archive_files")
                    archive_files = [str(f) for f in files] if isinstance(files, list) else []
                    if recorded_only and not archive_files:
                        continue
                    prog = slot.get("program") if isinstance(slot.get("program"), dict) else {}
                    kn = str(prog.get("kn") or slot.get("kn") or "").strip()
                    en = str(prog.get("en") or slot.get("en") or "").strip()
                    rom = str(prog.get("rom") or slot.get("rom") or "").strip()
                    tag = str(slot.get("configured_program_tag") or "").strip()
                    haystack = f"{kn}\n{en}\n{rom}\n{tag}".lower()
                    if needle not in haystack:
                        continue
                    hits.append(
                        {
                            "station_id": st_id,
                            "station_name": st_name,
                            "station_name_kn": st_name_kn,
                            "date": date_str,
                            "time": str(slot.get("time") or "").strip(),
                            "kn": kn,
                            "en": en,
                            "rom": rom,
                            "configured_program_tag": tag,
                            "archive_files": archive_files,
                        }
                    )

        hits.sort(key=lambda h: (h["date"], h["time"]), reverse=True)
        return hits[:max_results]

    def get_on_now(
        self,
        *,
        date_str: str | None = None,
        time_str: str | None = None,
    ) -> dict[str, Any]:
        """Return currently airing and upcoming slots across all stations in IST."""
        now_ist = datetime.now(_IST_TZ)
        resolved_date = (date_str or "").strip() or now_ist.strftime("%Y-%m-%d")
        if not _ISO_DATE_RE.fullmatch(resolved_date):
            raise ValidationError("Invalid date format (expected YYYY-MM-DD).")

        if time_str is not None and time_str.strip():
            now_mins = _parse_hhmm_minutes(time_str)
            if now_mins is None:
                raise ValidationError("Invalid time format (expected HH:MM).")
            resolved_time = f"{now_mins // 60:02d}:{now_mins % 60:02d}"
        else:
            now_mins = now_ist.hour * 60 + now_ist.minute
            resolved_time = now_ist.strftime("%H:%M")

        manifest = self.get_stations_manifest()
        stations_out: list[dict[str, Any]] = []

        for st in manifest:
            st_id = str(st["id"])
            st_name = str(st.get("name") or st_id)
            st_name_kn = str(st.get("name_kn") or st_name)
            icon_svg = str(st.get("icon_svg") or "")
            has_live = bool(st.get("live_stream_url"))

            current_slot: dict[str, str] | None = None
            next_slot: dict[str, str] | None = None

            try:
                payload = self.load_normalized_schedule_json(f"{st_id}.json")
            except (NotFoundError, OSError, ValueError):
                payload = None

            if isinstance(payload, dict):
                raw_slots = _extract_slots_for_date(payload, resolved_date)
                timed_slots: list[tuple[int, dict[str, Any]]] = []
                for slot in raw_slots:
                    mins = _parse_hhmm_minutes(str(slot.get("time") or ""))
                    if mins is not None:
                        timed_slots.append((mins, slot))
                timed_slots.sort(key=lambda item: item[0])

                for mins, slot in timed_slots:
                    if mins <= now_mins:
                        current_slot = _slot_to_on_now_dict(slot)
                    elif next_slot is None:
                        next_slot = _slot_to_on_now_dict(slot)
                        break

            stations_out.append(
                {
                    "station_id": st_id,
                    "name": st_name,
                    "name_kn": st_name_kn,
                    "icon_svg": icon_svg,
                    "has_live_stream": has_live,
                    "current": current_slot,
                    "next": next_slot,
                }
            )

        return {
            "date": resolved_date,
            "time": resolved_time,
            "stations": stations_out,
        }
