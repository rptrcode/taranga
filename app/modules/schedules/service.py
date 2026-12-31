"""Pure domain service for program catalogs, schedule JSON resolution, and admin transcripts."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

from app.core.exceptions import NotFoundError, ValidationError
from app.core.syndication import load_syndicated_catalog

from .interfaces import ProgramCatalogProvider, ScheduleDataRepository, TranscriptRepository
from .title_normalizer import normalize_schedule_payload
from .transcript_search import (
    TranscriptSearchConfig,
    TranscriptSearchRepository,
    YamlTranscriptSearchConfigProvider,
    build_snippet,
)
from .models import (
    ProgramCatalog,
    SCHEDULE_DATA_FILENAME_PATTERN,
    TRANSCRIPT_SOURCE_PATTERN,
    TRANSCRIPT_STATION_PATTERN,
    TranscriptBulletin,
    iter_schedule_days,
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


def _summarize_on_now_slot(slot: dict[str, Any]) -> dict[str, Any]:
    """Preserve localized titles and details from normalized schedule slots."""
    summary = _slot_to_on_now_dict(slot)
    heading = slot.get("heading")
    subheading = slot.get("subheading")
    details: dict[str, str] = {}
    for language in ("kn", "en", "rom"):
        title, _, inline_detail = summary[language].partition("\n")
        explicit_title = heading.get(language) if isinstance(heading, dict) else None
        explicit_detail = subheading.get(language) if isinstance(subheading, dict) else None
        summary[language] = str(explicit_title or "").strip() or title.strip()
        detail = str(explicit_detail or "").strip() or inline_detail.strip()
        if detail:
            details[language] = detail
    return {**summary, "subheading": details}


class SchedulesService:
    """Coordinates read-only schedule catalog, schedule JSON, and bulletin transcript operations."""

    def __init__(
        self,
        catalog_provider: ProgramCatalogProvider,
        transcript_repository: TranscriptRepository,
        schedule_data_repository: ScheduleDataRepository,
        transcript_search_repo: TranscriptSearchRepository | None = None,
        transcript_search_config_provider: YamlTranscriptSearchConfigProvider | None = None,
        archive_dir: Path | None = None,
        regular_programs_dir: Path | None = None,
    ) -> None:
        self._catalog_provider = catalog_provider
        self._transcript_repo = transcript_repository
        self._schedule_data_repo = schedule_data_repository
        self._transcript_search_repo = transcript_search_repo
        self._transcript_search_cfg_provider = transcript_search_config_provider
        self._archive_dir = Path(archive_dir) if archive_dir is not None else None
        self._regular_programs_dir = Path(regular_programs_dir) if regular_programs_dir is not None else None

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
        """Read a station schedule JSON file, apply live YAML regular headings, and normalize titles."""
        target = self.resolve_schedule_data_file(filename)
        payload = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            if self._regular_programs_dir is not None and filename != "stations.json":
                station_id = str(payload.get("station_id") or Path(filename).stem).strip()
                days = payload.get("days")
                if station_id and isinstance(days, (dict, list)):
                    from app.modules.pipeline.extractor.regular_slots import (
                        apply_configured_regular_programs,
                        load_station_regular_programs,
                    )

                    configured = load_station_regular_programs(self._regular_programs_dir, station_id)
                    if configured:
                        apply_configured_regular_programs(days, configured, inject_missing=False)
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

            for date_str, slots in iter_schedule_days(payload):
                for slot in slots:
                    if not isinstance(slot, dict) or slot.get("unscheduled"):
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
                    syn_id = str(slot.get("syndicated_id") or "").strip() or None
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
                            "syndicated_id": syn_id,
                            "syndicated_stations": [],
                        }
                    )

        # Deduplicate syndicated hits across stations by (syndicated_id, date, time).
        catalog = load_syndicated_catalog()
        deduped_hits: list[dict[str, Any]] = []
        syn_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for h in hits:
            syn_id = h.get("syndicated_id") or catalog.resolve_id(
                title_kn=h.get("kn", ""),
                title_en=h.get("en", ""),
                configured_tag=h.get("configured_program_tag", ""),
            )
            if syn_id:
                h["syndicated_id"] = syn_id
                syn_groups.setdefault((syn_id, h["date"], h["time"]), []).append(h)
            else:
                deduped_hits.append(h)

        for (syn_id, _d, _t), group in syn_groups.items():
            group.sort(
                key=lambda item: (
                    0 if item.get("archive_files") else 1,
                    catalog.station_rank(syn_id, item["station_id"]),
                )
            )
            primary = dict(group[0])
            siblings = sorted(
                {item["station_id"] for item in group},
                key=lambda s: catalog.station_rank(syn_id, s),
            )
            primary["syndicated_stations"] = siblings if len(siblings) > 1 else []
            deduped_hits.append(primary)

        deduped_hits.sort(key=lambda h: (h["date"], h["time"]), reverse=True)
        return deduped_hits[:max_results]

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

            current_slot: dict[str, Any] | None = None
            next_slot: dict[str, Any] | None = None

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
                        current_slot = _summarize_on_now_slot(slot)
                    elif next_slot is None:
                        next_slot = _summarize_on_now_slot(slot)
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

    def _resolve_transcripts_dir(self) -> Path | None:
        resolver = getattr(self._transcript_repo, "_resolve_input_dir", None)
        if callable(resolver):
            return resolver()
        return None

    def _get_transcript_search_config(self) -> TranscriptSearchConfig:
        if self._transcript_search_cfg_provider is not None:
            return self._transcript_search_cfg_provider.get_config()
        return TranscriptSearchConfig()

    def _match_schedule_slot(
        self,
        schedule_cache: dict[str, dict[str, Any] | None],
        station_id: str,
        date_str: str,
        slot_time: str,
    ) -> dict[str, Any] | None:
        if not station_id or not date_str:
            return None
        if station_id not in schedule_cache:
            try:
                schedule_cache[station_id] = self.load_normalized_schedule_json(f"{station_id}.json")
            except (NotFoundError, OSError, ValueError):
                schedule_cache[station_id] = None
        payload = schedule_cache[station_id]
        if not isinstance(payload, dict):
            return None
        slots = _extract_slots_for_date(payload, date_str)
        if not slots:
            return None
        if not slot_time:
            return slots[0]

        target_mins = _parse_hhmm_minutes(slot_time)
        exact = next((s for s in slots if str(s.get("time") or "").strip() == slot_time), None)
        if exact is not None:
            return exact
        if target_mins is None:
            return None

        best_slot: dict[str, Any] | None = None
        best_diff = 11  # within +-10 minutes
        for slot in slots:
            s_mins = _parse_hhmm_minutes(str(slot.get("time") or ""))
            if s_mins is None:
                continue
            diff = abs(s_mins - target_mins)
            if diff < best_diff:
                best_diff = diff
                best_slot = slot
        return best_slot

    def reindex_transcripts(self) -> dict[str, Any]:
        """Force an immediate incremental sync of cleaned transcripts into SQLite FTS5."""
        if self._transcript_search_repo is None:
            return {
                "files_indexed": 0,
                "files_skipped": 0,
                "files_pruned": 0,
                "total_files": 0,
                "total_segments": 0,
                "duration_ms": 0.0,
            }
        cfg = self._get_transcript_search_config()
        return self._transcript_search_repo.sync_index(
            self._resolve_transcripts_dir(),
            variants=cfg.variants,
            force=True,
            ttl_seconds=0,
        )

    def search_transcripts(
        self,
        query: str,
        *,
        station_id: str | None = None,
        lang: str | None = None,
        recorded_only: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Search cleaned Kannada/English transcripts and link hits directly to broadcast slots."""
        cfg = self._get_transcript_search_config()
        clean_query = (query or "").strip()
        if len(clean_query) < cfg.min_query_length:
            raise ValidationError(
                f"Search query must be at least {cfg.min_query_length} characters."
            )
        if self._transcript_search_repo is None or not cfg.enabled:
            return {
                "query": clean_query,
                "count": 0,
                "total_indexed_files": 0,
                "total_indexed_segments": 0,
                "results": [],
            }

        stats = self._transcript_search_repo.sync_index(
            self._resolve_transcripts_dir(),
            variants=cfg.variants,
            force=False,
            ttl_seconds=cfg.auto_sync_ttl_seconds,
        )

        resolved_limit = max(1, min(int(limit or cfg.default_limit), cfg.max_limit))
        norm_station = (station_id or "").strip() or None
        norm_lang = (lang or "").strip().lower()
        if norm_lang not in ("kn", "en"):
            norm_lang = None

        # Fetch extra rows if recorded_only filtering is active so we still fill limit.
        fetch_limit = min(cfg.max_limit * 3, resolved_limit * (3 if recorded_only else 1))
        raw_hits = self._transcript_search_repo.search(
            clean_query,
            station_id=norm_station,
            lang=norm_lang,
            limit=fetch_limit,
        )

        manifest_by_id = {str(st["id"]): st for st in self.get_stations_manifest()}
        schedule_cache: dict[str, dict[str, Any] | None] = {}
        enriched: list[dict[str, Any]] = []
        seen_slot_idx: dict[tuple[str, str, str, str], int] = {}

        for hit in raw_hits:
            st_id = str(hit.get("station_id") or "")
            st_meta = manifest_by_id.get(st_id, {})
            date_str = str(hit.get("broadcast_date") or "")
            slot_time = str(hit.get("slot_time") or "")
            matched_slot = self._match_schedule_slot(schedule_cache, st_id, date_str, slot_time)

            archive_files: list[str] = []
            prog_kn = ""
            prog_en = ""
            prog_rom = ""
            resolved_time = slot_time
            if matched_slot is not None:
                resolved_time = str(matched_slot.get("time") or slot_time).strip()
                files = matched_slot.get("archive_files")
                if isinstance(files, list):
                    archive_files = [
                        str(f.get("rel_path") if isinstance(f, dict) else f)
                        for f in files
                        if (isinstance(f, dict) and f.get("rel_path")) or isinstance(f, str)
                    ]
                slot_info = _slot_to_on_now_dict(matched_slot)
                prog_kn = slot_info["kn"]
                prog_en = slot_info["en"]
                prog_rom = slot_info["rom"]

            has_recording = bool(archive_files)
            if recorded_only and not has_recording:
                continue

            snippet, match_ranges = build_snippet(
                str(hit.get("content") or ""),
                clean_query,
                max_chars=cfg.snippet_max_chars,
            )
            filename = str(hit.get("filename") or "")
            hit_lang = str(hit.get("lang") or "")
            item = {
                "station_id": st_id,
                "station_name": str(st_meta.get("name") or st_id),
                "station_name_kn": str(st_meta.get("name_kn") or st_meta.get("name") or st_id),
                "date": date_str,
                "time": resolved_time,
                "lang": hit_lang,
                "filename": filename,
                "line_no": int(hit.get("line_no") or 0),
                "snippet": snippet,
                "match_ranges": match_ranges,
                "program_kn": prog_kn,
                "program_en": prog_en,
                "program_rom": prog_rom,
                "archive_files": archive_files,
                "has_recording": has_recording,
            }

            # Deduplicate per-bulletin and combined transcript hits for the same broadcast slot,
            # preferring combined transcripts over raw per-bulletin files.
            if st_id and date_str and resolved_time:
                dedup_key = (st_id, date_str, resolved_time, hit_lang)
                existing_idx = seen_slot_idx.get(dedup_key)
                if existing_idx is not None:
                    prev_is_combined = "_combined_" in str(enriched[existing_idx].get("filename") or "")
                    cur_is_combined = "_combined_" in filename
                    if cur_is_combined and not prev_is_combined:
                        enriched[existing_idx] = item
                    continue
                seen_slot_idx[dedup_key] = len(enriched)

            enriched.append(item)
            if len(enriched) >= resolved_limit:
                break

        return {
            "query": clean_query,
            "count": len(enriched),
            "total_indexed_files": int(stats.get("total_files") or 0),
            "total_indexed_segments": int(stats.get("total_segments") or 0),
            "results": enriched,
        }

    def _find_archive_files_for_timestamp(
        self,
        station_id: str,
        date_str: str,
        target_mins: int,
    ) -> tuple[list[str], int]:
        """Directly locate archive audio file(s) covering (station_id, date_str, target_mins) + seek_seconds."""
        if self._archive_dir is None or not self._archive_dir.is_dir():
            return [], 0

        try:
            dt = datetime.strptime(date_str, "%Y-%m-%d")
        except ValueError:
            return [], 0
        ddmmyy = dt.strftime("%d%m%y")
        root = self._archive_dir.resolve()
        audio_suffixes = {".m4a", ".mp3", ".aac", ".ogg", ".opus", ".wav"}
        chunk_time_re = re.compile(r"^(\d{2})(\d{2})(?:[_-]|$)")
        chunk_dur_re = re.compile(r"_(\d{1,3})m(?:\.[^.]+)?$", re.IGNORECASE)

        # Find candidate station folders matching this date (either <ddmmyy>*/<station> or Week*/<ddmmyy>*/<station>)
        candidate_dirs: list[Path] = []
        for entry in root.iterdir():
            if not entry.is_dir():
                continue
            if entry.name.startswith(ddmmyy):
                st_dir = entry / station_id
                if st_dir.is_dir():
                    candidate_dirs.append(st_dir)
            elif entry.name.lower().startswith("week"):
                for sub in entry.iterdir():
                    if sub.is_dir() and sub.name.startswith(ddmmyy):
                        st_dir = sub / station_id
                        if st_dir.is_dir():
                            candidate_dirs.append(st_dir)

        matches: list[tuple[int, int, str]] = []  # (chunk_start_min, dur_min, rel_path)
        for st_dir in candidate_dirs:
            for path in sorted(st_dir.iterdir()):
                if not path.is_file() or path.suffix.lower() not in audio_suffixes:
                    continue
                m = chunk_time_re.match(path.stem)
                if not m:
                    continue
                hh, mm = int(m.group(1)), int(m.group(2))
                if not (0 <= hh <= 23 and 0 <= mm <= 59):
                    continue
                c_start = hh * 60 + mm
                dur_m = chunk_dur_re.search(path.name)
                dur = int(dur_m.group(1)) if dur_m else 15
                c_end = c_start + max(1, dur)
                if c_start <= target_mins < c_end:
                    rel = path.resolve().relative_to(root).as_posix()
                    matches.append((c_start, dur, rel))

        if not matches:
            return [], 0

        matches.sort(key=lambda item: (item[0], item[2]))
        first_start, _, _ = matches[0]
        seek_seconds = max(0, (target_mins - first_start) * 60)
        return [item[2] for item in matches], seek_seconds

    def resolve_slot(
        self,
        *,
        station_id: str,
        date_str: str,
        time_str: str,
    ) -> dict[str, Any]:
        """Resolve a live bookmark (station, date, HH:MM) against schedule JSON and/or fm_archive/."""
        clean_station = (station_id or "").strip()
        if not clean_station:
            raise ValidationError("station_id is required.")
        clean_date = (date_str or "").strip()
        if not _ISO_DATE_RE.fullmatch(clean_date):
            raise ValidationError("Invalid date format (expected YYYY-MM-DD).")
        target_mins = _parse_hhmm_minutes(time_str or "")
        if target_mins is None:
            raise ValidationError("Invalid time format (expected HH:MM).")
        norm_time = f"{target_mins // 60:02d}:{target_mins % 60:02d}"

        program_kn = ""
        program_en = ""
        program_rom = ""
        matched_slot_time = ""
        archive_files: list[str] = []
        seek_seconds = 0
        source = "none"

        # 1. Try schedule JSON first
        payload: dict[str, Any] | None = None
        try:
            payload = self.load_normalized_schedule_json(f"{clean_station}.json")
        except (NotFoundError, OSError, ValueError):
            payload = None

        if isinstance(payload, dict):
            slots = _extract_slots_for_date(payload, clean_date)
            timed: list[tuple[int, dict[str, Any]]] = []
            for slot in slots:
                s_mins = _parse_hhmm_minutes(str(slot.get("time") or ""))
                if s_mins is not None:
                    timed.append((s_mins, slot))
            timed.sort(key=lambda item: item[0])

            covering_slot: dict[str, Any] | None = None
            covering_mins: int | None = None
            for idx, (s_mins, slot) in enumerate(timed):
                next_mins = timed[idx + 1][0] if idx + 1 < len(timed) else s_mins + 60
                end_mins = min(next_mins, s_mins + 60)
                if s_mins <= target_mins < end_mins:
                    covering_slot = slot
                    covering_mins = s_mins
                    break

            if covering_slot is not None:
                slot_info = _slot_to_on_now_dict(covering_slot)
                matched_slot_time = slot_info["time"]
                program_kn = slot_info["kn"]
                program_en = slot_info["en"]
                program_rom = slot_info["rom"]
                raw_files = covering_slot.get("archive_files")
                if isinstance(raw_files, list):
                    archive_files = [
                        str(f.get("rel_path") if isinstance(f, dict) else f)
                        for f in raw_files
                        if (isinstance(f, dict) and f.get("rel_path")) or isinstance(f, str)
                    ]
                if archive_files:
                    source = "schedule"
                    # Compute seek offset if first file is a combined hour/multi-chunk file
                    if covering_mins is not None:
                        first_name = Path(archive_files[0]).stem
                        m = re.match(r"^(\d{2})(\d{2})(?:[_-]|$)", first_name)
                        if m:
                            f_start = int(m.group(1)) * 60 + int(m.group(2))
                            if f_start <= target_mins:
                                seek_seconds = (target_mins - f_start) * 60

        # 2. Direct archive fallback (even when schedule is missing or has no matched recording yet)
        if not archive_files:
            direct_files, direct_seek = self._find_archive_files_for_timestamp(
                clean_station, clean_date, target_mins
            )
            if direct_files:
                archive_files = direct_files
                seek_seconds = direct_seek
                source = "archive"

        return {
            "status": "resolved" if archive_files else "pending",
            "source": source,
            "station_id": clean_station,
            "date": clean_date,
            "time": norm_time,
            "matched_slot_time": matched_slot_time,
            "program_kn": program_kn,
            "program_en": program_en,
            "program_rom": program_rom,
            "archive_files": archive_files,
            "seek_seconds": seek_seconds,
        }
