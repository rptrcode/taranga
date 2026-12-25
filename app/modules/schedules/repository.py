"""Filesystem repositories for program catalogs, schedule JSON data, and bulletin transcripts."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import threading
from typing import Any, Iterator

from app.core.config import load_yaml_mapping

from .models import (
    ProgramCatalog,
    SCHEDULE_DATA_FILENAME_PATTERN,
    TRANSCRIPT_SOURCE_PATTERN,
    TRANSCRIPT_STATION_PATTERN,
    TRANSCRIPT_VARIANTS,
    TranscriptBulletin,
    parse_broadcast_date_from_filename,
    parse_time_to_minutes,
)

_LOG = logging.getLogger(__name__)
_STATION_RE = re.compile(TRANSCRIPT_STATION_PATTERN)
_SOURCE_RE = re.compile(TRANSCRIPT_SOURCE_PATTERN)
_DATA_FILENAME_RE = re.compile(SCHEDULE_DATA_FILENAME_PATTERN)


class StationConfigCatalogRepository:
    """Reads station metadata and program headings from YAML configs with mtime caching."""

    def __init__(
        self,
        station_config_path: Path,
        program_headings_path: Path | None = None,
        carousel_topics_path: Path | None = None,
        tag_translations_path: Path | None = None,
        ui_strings_path: Path | None = None,
    ) -> None:
        self._path = Path(station_config_path)
        self._headings_path = Path(program_headings_path) if program_headings_path is not None else None
        self._topics_path = Path(carousel_topics_path) if carousel_topics_path is not None else None
        self._tag_translations_path = (
            Path(tag_translations_path) if tag_translations_path is not None else None
        )
        self._ui_strings_path = Path(ui_strings_path) if ui_strings_path is not None else None
        self._lock = threading.Lock()
        self._cached_sigs: tuple[tuple[int, int] | None, ...] | None = None
        self._cached_catalog: ProgramCatalog | None = None
        self._cached_stations: list[dict[str, Any]] | None = None

    def _stat_sig(self, path: Path | None) -> tuple[int, int] | None:
        if path is None or not path.is_file():
            return None
        try:
            st = path.stat()
            return (st.st_mtime_ns, st.st_size)
        except OSError as exc:
            _LOG.warning("Unable to stat YAML config %s: %s", path, exc)
            return None

    def _refresh_if_needed(self) -> None:
        sigs = (
            self._stat_sig(self._path),
            self._stat_sig(self._headings_path),
            self._stat_sig(self._topics_path),
            self._stat_sig(self._tag_translations_path),
            self._stat_sig(self._ui_strings_path),
        )
        with self._lock:
            if self._cached_catalog is not None and self._cached_sigs == sigs:
                return
        raw_stations = load_yaml_mapping(self._path)
        raw_headings = load_yaml_mapping(self._headings_path) if self._headings_path else {}
        raw_topics = load_yaml_mapping(self._topics_path) if self._topics_path else {}
        raw_tag_translations = (
            load_yaml_mapping(self._tag_translations_path) if self._tag_translations_path else {}
        )
        raw_ui_strings = load_yaml_mapping(self._ui_strings_path) if self._ui_strings_path else {}
        merged_common: dict[str, Any] = {}
        if isinstance(raw_stations.get("common_program_headings"), dict):
            merged_common.update(raw_stations["common_program_headings"])
        if isinstance(raw_headings.get("common_program_headings"), dict):
            merged_common.update(raw_headings["common_program_headings"])
        raw_extra_en: list[str] = []
        for source in (raw_stations.get("extra_english_headings"), raw_headings.get("extra_english_headings")):
            if isinstance(source, list):
                for item in source:
                    text = str(item).strip()
                    if text and text not in raw_extra_en:
                        raw_extra_en.append(text)
        raw_max_chars = raw_headings.get("max_heading_chars", 50)
        try:
            max_heading_chars = max(20, min(120, int(raw_max_chars)))
        except (TypeError, ValueError):
            max_heading_chars = 50
        merged = {
            "stations": raw_stations.get("stations") if isinstance(raw_stations.get("stations"), dict) else {},
            "common_program_headings": merged_common,
            "extra_english_headings": raw_extra_en,
            "carousel_topics": self._normalize_carousel_topics(raw_topics.get("topics")),
            "tag_translations": self._normalize_tag_translations(raw_tag_translations.get("tags")),
            "ui_strings": self._normalize_ui_strings(raw_ui_strings),
            "max_heading_chars": max_heading_chars,
        }
        catalog = self._build_catalog(merged)
        stations = self._build_stations_manifest(merged["stations"])
        with self._lock:
            self._cached_catalog = catalog
            self._cached_stations = stations
            self._cached_sigs = sigs

    def get_catalog(self) -> ProgramCatalog:
        """Return canonical per-station slots, longest-first headings, and common headings."""
        self._refresh_if_needed()
        with self._lock:
            assert self._cached_catalog is not None
            return self._cached_catalog

    def get_stations_manifest(self) -> list[dict[str, Any]]:
        """Return station manifest entries sourced directly from config/stations.yaml."""
        self._refresh_if_needed()
        with self._lock:
            assert self._cached_stations is not None
            return [dict(item) for item in self._cached_stations]

    @staticmethod
    def _build_stations_manifest(raw_stations: dict[str, Any]) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for station_id, cfg in raw_stations.items():
            if not isinstance(station_id, str) or not isinstance(cfg, dict):
                continue
            entries.append(
                {
                    "id": station_id,
                    "name": str(cfg.get("display_name") or cfg.get("name") or station_id),
                    "name_kn": str(cfg.get("name_kn") or ""),
                    "city": str(cfg.get("city") or ""),
                    "city_kn": str(cfg.get("city_kn") or ""),
                    "icon": str(cfg.get("icon") or ""),
                    "icon_kn": str(cfg.get("icon_kn") or ""),
                    "icon_svg": str(cfg.get("icon_svg") or "").strip(),
                    "live_stream_url": str(cfg.get("live_stream_url") or "").strip(),
                    "file": f"data/{station_id}.json",
                    "days_count": 0,
                    "total_slots": 0,
                }
            )
        return entries

    def _build_catalog(self, raw: dict[str, Any]) -> ProgramCatalog:
        stations_out: dict[str, dict[str, list[dict[str, Any]]]] = {}
        heading_pairs: dict[tuple[str, str], dict[str, str]] = {}

        raw_stations = raw.get("stations")
        if isinstance(raw_stations, dict):
            for station_id, station_cfg in raw_stations.items():
                if not isinstance(station_id, str) or not isinstance(station_cfg, dict):
                    continue
                regular_slots = self._normalize_slots(station_cfg.get("regular_slots"), is_weekly=False)
                weekly_slots = self._normalize_slots(station_cfg.get("weekly_slots"), is_weekly=True)
                stations_out[station_id] = {
                    "regular_slots": regular_slots,
                    "weekly_slots": weekly_slots,
                }
                for slot in (*regular_slots, *weekly_slots):
                    kn = slot.get("kn", "")
                    en = slot.get("en", "")
                    if kn or en:
                        heading_pairs[(kn.lower(), en.lower())] = {"kn": kn, "en": en}

        headings = sorted(
            heading_pairs.values(),
            key=lambda item: max(len(item["kn"]), len(item["en"])),
            reverse=True,
        )

        common_headings: dict[str, list[str]] = {}
        raw_common = raw.get("common_program_headings")
        if isinstance(raw_common, dict):
            for heading, aliases in raw_common.items():
                clean_heading = str(heading).strip()
                if not clean_heading:
                    continue
                alias_list = (
                    [str(a).strip() for a in aliases if isinstance(a, str) and a.strip()]
                    if isinstance(aliases, list)
                    else []
                )
                common_headings[clean_heading] = alias_list

        return ProgramCatalog(
            stations=stations_out,
            headings=headings,
            common_program_headings=common_headings,
            extra_english_headings=list(raw.get("extra_english_headings") or []),
            carousel_topics=list(raw.get("carousel_topics") or []),
            tag_translations=dict(raw.get("tag_translations") or {}),
            ui_strings=dict(raw.get("ui_strings") or {}),
            max_heading_chars=int(raw.get("max_heading_chars", 50)),
        )

    @staticmethod
    def _normalize_ui_strings(raw_strings: Any) -> dict[str, dict[str, str]]:
        if not isinstance(raw_strings, dict):
            return {}
        normalized: dict[str, dict[str, str]] = {}
        for lang_code in ("kn", "en"):
            section = raw_strings.get(lang_code)
            if not isinstance(section, dict):
                continue
            entries: dict[str, str] = {}
            for k, v in section.items():
                key = str(k or "").strip()
                val = str(v or "").strip()
                if key and val:
                    entries[key] = val
            if entries:
                normalized[lang_code] = entries
        return normalized

    @staticmethod
    def _normalize_tag_translations(raw_tags: Any) -> dict[str, dict[str, str]]:
        if not isinstance(raw_tags, dict):
            return {}
        normalized: dict[str, dict[str, str]] = {}
        for canonical, entry in raw_tags.items():
            key = str(canonical or "").strip()
            if not key or not isinstance(entry, dict):
                continue
            kn = str(entry.get("kn") or "").strip()
            en = str(entry.get("en") or "").strip()
            if kn or en:
                normalized[key] = {"kn": kn, "en": en}
        return normalized

    @staticmethod
    def _normalize_carousel_topics(raw_topics: Any) -> list[dict[str, Any]]:
        if not isinstance(raw_topics, list):
            return []
        normalized: list[dict[str, Any]] = []
        for entry in raw_topics:
            if not isinstance(entry, dict):
                continue
            topic_id = str(entry.get("id") or "").strip()
            if not topic_id:
                continue
            raw_kw = entry.get("keywords")
            keywords = (
                [str(k).strip() for k in raw_kw if isinstance(k, str) and k.strip()]
                if isinstance(raw_kw, list)
                else []
            )
            normalized.append(
                {
                    "id": topic_id,
                    "label": str(entry.get("label") or topic_id).strip(),
                    "label_kn": str(entry.get("label_kn") or "").strip(),
                    "icon_svg": str(entry.get("icon_svg") or "").strip(),
                    "accent": str(entry.get("accent") or "").strip(),
                    "keywords": keywords,
                }
            )
        return normalized

    @staticmethod
    def _normalize_slots(raw_slots: Any, *, is_weekly: bool) -> list[dict[str, Any]]:
        if not isinstance(raw_slots, list):
            return []
        normalized: list[dict[str, Any]] = []
        for entry in raw_slots:
            if not isinstance(entry, dict):
                continue
            kn = str(entry.get("kn") or entry.get("program_kn") or entry.get("title_kn") or "").strip()
            en = str(entry.get("en") or entry.get("program_en") or entry.get("title_en") or "").strip()
            if not kn and not en:
                continue
            time_val = entry.get("time") or entry.get("slot_time")
            time_min = entry.get("time_min")
            if not isinstance(time_min, int):
                time_min = parse_time_to_minutes(str(time_val) if time_val is not None else None)
            slot: dict[str, Any] = {"kn": kn, "en": en}
            if time_val is not None:
                slot["time"] = str(time_val).strip()
            if time_min is not None:
                slot["time_min"] = time_min
            if is_weekly:
                weekday = str(entry.get("weekday") or entry.get("day") or "").strip()
                if weekday:
                    slot["weekday"] = weekday
            normalized.append(slot)
        return normalized


class FileSystemTranscriptRepository:
    """Discovers and reads bulletin transcript files from configured transcripts_dir."""

    def __init__(self, config_path: Path, transcripts_dir: Path | None = None) -> None:
        self._config_path = Path(config_path)
        self._explicit_dir = Path(transcripts_dir).expanduser().resolve() if transcripts_dir else None
        self._lock = threading.Lock()
        self._cached_cfg_sig: tuple[int, int] | None = None
        self._cached_yaml_dir: Path | None = None

    def _resolve_input_dir(self) -> Path | None:
        env_dir = os.environ.get("TARANGA_TRANSCRIPTS_DIR", "").strip()
        if env_dir:
            candidate = Path(env_dir).expanduser().resolve()
            return candidate if candidate.is_dir() else None

        yaml_dir = self._read_yaml_input_dir()
        if yaml_dir is not None and yaml_dir.is_dir():
            return yaml_dir

        if self._explicit_dir is not None and self._explicit_dir.is_dir():
            return self._explicit_dir
        return None

    def _read_yaml_input_dir(self) -> Path | None:
        try:
            st = self._config_path.stat()
            sig = (st.st_mtime_ns, st.st_size)
        except OSError:
            with self._lock:
                self._cached_cfg_sig = None
                self._cached_yaml_dir = None
            return None

        with self._lock:
            if self._cached_cfg_sig == sig:
                return self._cached_yaml_dir

        data = load_yaml_mapping(self._config_path)
        paths_cfg = data.get("paths")
        extractor = data.get("schedule_extractor")
        raw_dir = (
            (paths_cfg.get("transcripts_dir") if isinstance(paths_cfg, dict) else None)
            or (extractor.get("input_dir") if isinstance(extractor, dict) else None)
        )
        resolved: Path | None = None
        if raw_dir and isinstance(raw_dir, str):
            candidate = Path(raw_dir).expanduser()
            if not candidate.is_absolute():
                # Relative paths in config/app.yaml resolve against the project root.
                base = (
                    self._config_path.parent.parent
                    if self._config_path.parent.name == "config"
                    else self._config_path.parent
                )
                resolved = (base / candidate).resolve()
            else:
                resolved = candidate.resolve()

        with self._lock:
            self._cached_cfg_sig = sig
            self._cached_yaml_dir = resolved
            return resolved

    @staticmethod
    def _iter_transcript_files(station_dir: Path, source: str | None = None) -> Iterator[Path]:
        if not station_dir.is_dir() or station_dir.is_symlink():
            return
        resolved_station = station_dir.resolve()
        # Exclude hidden/bookkeeping folders so sync copies cannot make an active basename ambiguous.
        for path in resolved_station.rglob("*.txt"):
            rel_parts = path.relative_to(resolved_station).parts
            if (
                (source is None or path.name == source)
                and not any(part.startswith((".", "_")) for part in rel_parts)
                and not path.is_symlink()
                and path.is_file()
                and path.resolve().is_relative_to(resolved_station)
            ):
                yield path

    def list_bulletins(self, station_id: str | None = None) -> list[TranscriptBulletin]:
        """List unambiguous bulletin transcripts, optionally filtered to one station."""
        root = self._resolve_input_dir()
        if root is None:
            return []

        station_dirs = (root / station_id,) if station_id else root.iterdir()
        bulletins: list[TranscriptBulletin] = []

        for station_dir in station_dirs:
            dir_station_id = station_dir.name
            if len(dir_station_id) > 128 or not _STATION_RE.fullmatch(dir_station_id):
                continue

            # Only advertise variants with exactly one matching file per station.
            counts: dict[str, int] = {}
            for path in self._iter_transcript_files(station_dir):
                counts[path.name] = counts.get(path.name, 0) + 1

            by_name: dict[str, dict[str, Any]] = {}
            for source, count in counts.items():
                match = _SOURCE_RE.fullmatch(source)
                if count != 1 or len(source) > 255 or not match:
                    continue
                suffix = match[1]
                name = Path(source).stem
                if suffix in TRANSCRIPT_VARIANTS:
                    name = name.removesuffix(f"_{suffix}")
                if name not in by_name:
                    broadcast_date = parse_broadcast_date_from_filename(Path(source))
                    by_name[name] = {
                        "station_id": dir_station_id,
                        "date": broadcast_date.isoformat() if broadcast_date else None,
                        "name": name,
                        "variants": {},
                    }
                variant_key = TRANSCRIPT_VARIANTS.get(suffix, "raw_kn")
                by_name[name]["variants"][variant_key] = source

            for entry in by_name.values():
                bulletins.append(
                    TranscriptBulletin(
                        station_id=entry["station_id"],
                        date=entry["date"],
                        name=entry["name"],
                        variants=entry["variants"],
                    )
                )

        bulletins.sort(key=lambda item: (item.station_id, item.name))
        bulletins.sort(key=lambda item: item.date or "", reverse=True)
        return bulletins

    def read_transcript(self, station_id: str, source: str) -> str | None:
        """Read a single unambiguous transcript file within station_id, or return None."""
        root = self._resolve_input_dir()
        if root is None:
            return None
        station_dir = root / station_id
        matches = list(self._iter_transcript_files(station_dir, source))
        if len(matches) != 1:
            return None
        try:
            return matches[0].read_text(encoding="utf-8")
        except FileNotFoundError:
            # A background sync may rotate/remove the file while the viewer opens it.
            return None


class FileSystemScheduleDataRepository:
    """Safely resolves generated public schedule JSON files under web/data/."""

    def __init__(self, web_dir: Path) -> None:
        self._data_dir = Path(web_dir) / "data"

    def resolve_data_file(self, filename: str) -> Path | None:
        """Return resolved Path for a safe top-level JSON file under web/data/, or None."""
        if not _DATA_FILENAME_RE.fullmatch(filename):
            return None
        if not self._data_dir.is_dir():
            return None
        root = self._data_dir.resolve()
        candidate = root / filename
        if candidate.is_symlink():
            return None
        resolved = candidate.resolve()
        if not resolved.is_relative_to(root) or not resolved.is_file():
            return None
        return resolved

    def read_station_summary(self, station_id: str) -> tuple[int, int] | None:
        """Return (days_count, total_slots) for a station's generated JSON, or None if unavailable."""
        data_file = self.resolve_data_file(f"{station_id}.json")
        if data_file is None:
            return None
        try:
            payload = json.loads(data_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            _LOG.warning("Failed to parse schedule JSON summary for %s: %s", station_id, exc)
            return None
        days = payload.get("days") if isinstance(payload, dict) else None
        if not isinstance(days, dict):
            return None
        return len(days), int(payload.get("total_slots") or 0)
