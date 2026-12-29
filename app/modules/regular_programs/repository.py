"""mtime-cached filesystem schedule and YAML catalog providers for regular_programs."""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
import threading
from typing import Any

from app.core.config import load_yaml_mapping

from .models import (
    RegularScheduleCorpus,
    RegularScheduleSlot,
    contains_kannada,
    date_to_weekday,
    normalize_match_text,
    normalize_tag,
    normalize_weekday,
    parse_hhmm_minutes,
)

_LOG = logging.getLogger(__name__)


def _parse_catalog_tags(info: dict[str, Any], *, kn_title: str) -> tuple[str, ...]:
    """Resolve YAML tags for a slot: explicit list/CSV if present, else Kannada title fallback."""
    if "tags" in info:
        raw = info.get("tags")
        if raw is None:
            return ()
        if isinstance(raw, str):
            raw_items = [part for part in raw.split(",")]
        elif isinstance(raw, (list, tuple)):
            raw_items = [str(part) for part in raw]
        else:
            return ()
        deduped: dict[str, str] = {}
        for item in raw_items:
            clean = normalize_tag(item)
            if clean:
                deduped.setdefault(clean.lower(), clean)
        return tuple(deduped.values())

    clean_kn = normalize_tag(kn_title)
    if clean_kn and contains_kannada(clean_kn):
        return (clean_kn,)
    return ()


def _expand_times(raw_time: Any) -> list[Any]:
    """Normalize a single time string or list of times into an iterable of raw time values."""
    if isinstance(raw_time, (list, tuple)):
        return list(raw_time)
    return [raw_time]


class FileSystemRegularScheduleProvider:
    """Loads mtime-cached broadcast slots and raw regular_programs clusters from web/data/*.json."""

    def __init__(self, web_dir: Path) -> None:
        self._web_dir = Path(web_dir)
        self._lock = threading.Lock()
        self._cached_sig: tuple[tuple[str, int, int], ...] = ()
        self._cached_corpus: RegularScheduleCorpus = RegularScheduleCorpus(
            slots_by_key={},
            regular_programs={},
        )

    def _discover_files(self) -> tuple[list[tuple[str, str, Path]], tuple[tuple[str, int, int], ...]]:
        data_dir = self._web_dir / "data"
        if not data_dir.is_dir():
            return [], ()

        sig_parts: list[tuple[str, int, int]] = []
        discovered: list[tuple[str, str, Path]] = []
        manifest_path = data_dir / "stations.json"

        if manifest_path.is_file():
            try:
                st = manifest_path.stat()
                sig_parts.append((manifest_path.name, st.st_mtime_ns, st.st_size))
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                for item in manifest.get("stations", []):
                    st_id = str(item.get("id") or "").strip()
                    st_name = str(item.get("name") or st_id).strip()
                    rel_file = str(item.get("file") or f"{st_id}.json").strip()
                    if not st_id:
                        continue
                    candidate = (data_dir / rel_file).resolve()
                    if candidate.is_file():
                        fst = candidate.stat()
                        sig_parts.append((candidate.name, fst.st_mtime_ns, fst.st_size))
                        discovered.append((st_id, st_name, candidate))
            except (OSError, ValueError):
                discovered = []

        if not discovered:
            for path in sorted(data_dir.glob("*.json")):
                if path.name in ("stations.json", ".extract_cache.json") or "Schedule" in path.name:
                    continue
                try:
                    fst = path.stat()
                except OSError:
                    continue
                sig_parts.append((path.name, fst.st_mtime_ns, fst.st_size))
                discovered.append((path.stem, path.stem, path))

        return discovered, tuple(sig_parts)

    def load_corpus(self) -> RegularScheduleCorpus:
        """Return cached slots and raw regular_programs, reloading only when JSON files change."""
        discovered, sig = self._discover_files()
        with self._lock:
            if sig == self._cached_sig and (sig or not self._cached_corpus.slots_by_key):
                return self._cached_corpus

        slots_by_key: dict[str, RegularScheduleSlot] = {}
        regular_programs: dict[str, list[dict[str, Any]]] = {}
        weekday_cache: dict[str, str] = {}

        for st_id, fallback_name, path in discovered:
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                _LOG.warning("Failed to read schedule JSON %s: %s", path, exc)
                continue

            st_meta = payload.get("station") if isinstance(payload.get("station"), dict) else {}
            st_name = str(st_meta.get("name") or fallback_name or st_id)
            raw_regular = payload.get("regular_programs")
            regular_programs[st_id] = list(raw_regular) if isinstance(raw_regular, list) else []

            days = payload.get("days")
            if not isinstance(days, dict):
                continue
            for sched_date, day_obj in days.items():
                if not isinstance(day_obj, dict):
                    continue
                wday = weekday_cache.get(sched_date)
                if wday is None:
                    wday = date_to_weekday(sched_date)
                    weekday_cache[sched_date] = wday
                for slot in day_obj.get("slots") or []:
                    if not isinstance(slot, dict):
                        continue
                    s_time = str(slot.get("time") or "").strip()
                    if not s_time:
                        continue
                    prog = slot.get("program") if isinstance(slot.get("program"), dict) else {}
                    key = f"{st_id}|{sched_date}|{s_time}"
                    raw_files = slot.get("archive_files") or []
                    files = tuple(
                        f
                        for f in raw_files
                        if (isinstance(f, str) and f.strip()) or isinstance(f, dict)
                    )
                    slots_by_key[key] = RegularScheduleSlot(
                        key=key,
                        station_id=st_id,
                        station_name=st_name,
                        schedule_date=str(sched_date),
                        weekday=wday,
                        slot_time=s_time,
                        program_kn=str(prog.get("kn") or "").strip(),
                        program_en=str(prog.get("en") or "").strip(),
                        program_rom=str(prog.get("rom") or "").strip(),
                        archive_files=files,
                    )

        corpus = RegularScheduleCorpus(slots_by_key=slots_by_key, regular_programs=regular_programs)
        with self._lock:
            self._cached_sig = sig
            self._cached_corpus = corpus
        return corpus


DEFAULT_MIN_AUTO_DETECTED_DAYS = 10


class YamlRegularCatalogProvider:
    """Reads configured daily and weekly recurring slots from YAML configs with mtime caching."""

    def __init__(
        self,
        station_config_path: Path,
        regular_programs_dir: Path | None = None,
        regular_programs_config_path: Path | None = None,
    ) -> None:
        self._station_path = Path(station_config_path)
        self._regular_dir = Path(regular_programs_dir) if regular_programs_dir is not None else None
        self._config_path = (
            Path(regular_programs_config_path) if regular_programs_config_path is not None else None
        )
        self._lock = threading.Lock()
        self._cached_sig: tuple[tuple[str, int, int], ...] | None = None
        self._cached_slots: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}
        self._cached_excluded_titles: dict[str, tuple[str, ...]] = {}
        self._cached_min_auto_detected_days: int = DEFAULT_MIN_AUTO_DETECTED_DAYS

    def _compute_sig(self) -> tuple[list[Path], tuple[tuple[str, int, int], ...]]:
        files: list[Path] = []
        sig: list[tuple[str, int, int]] = []
        if self._station_path.is_file():
            try:
                st = self._station_path.stat()
                sig.append((str(self._station_path), st.st_mtime_ns, st.st_size))
                files.append(self._station_path)
            except OSError:
                pass
        if self._config_path and self._config_path.is_file():
            try:
                st = self._config_path.stat()
                sig.append((str(self._config_path), st.st_mtime_ns, st.st_size))
            except OSError:
                pass
        if self._regular_dir and self._regular_dir.is_dir():
            for path in sorted(self._regular_dir.glob("*.yaml")):
                try:
                    st = path.stat()
                except OSError:
                    continue
                sig.append((str(path), st.st_mtime_ns, st.st_size))
                files.append(path)
        return files, tuple(sig)

    @staticmethod
    def _build_slot_item(
        time_raw: Any,
        info: dict[str, Any],
        *,
        weekday: str = "",
    ) -> dict[str, Any] | None:
        raw_str = str(time_raw or "").strip()
        # Accept "HH:MM", "HH:MM-HH:MM", "HHMM-HHMM", or "HHMM:HHMM"
        start_part = re.split(r"\s*[-–—]\s*", raw_str, maxsplit=1)[0]
        if re.fullmatch(r"\d{4}:\d{4}", start_part):
            start_part = f"{start_part[:2]}:{start_part[2:4]}"
        elif re.fullmatch(r"\d{4}", start_part):
            start_part = f"{start_part[:2]}:{start_part[2:4]}"
        t_min = parse_hhmm_minutes(start_part)
        if t_min is None:
            return None
        title = info.get("title")
        if isinstance(title, dict):
            kn = str(title.get("kn") or "").strip()
            en = str(title.get("en") or "").strip()
            rom = str(title.get("rom") or "").strip()
        elif isinstance(title, str):
            kn = title.strip()
            en = ""
            rom = ""
        else:
            kn = str(info.get("kn") or "").strip()
            en = str(info.get("en") or "").strip()
            rom = str(info.get("rom") or "").strip()
        if not (kn or en or rom):
            return None
        prefixes = tuple(
            p
            for raw in (info.get("cleanup_kn_prefixes") or [])
            if (p := normalize_match_text(str(raw)))
        )
        tags = _parse_catalog_tags(info, kn_title=kn)
        item: dict[str, Any] = {
            "time_min": t_min,
            "slot_time": f"{t_min // 60:02d}:{t_min % 60:02d}",
            "kn": kn,
            "en": en,
            "rom": rom,
            "cleanup_kn_prefixes": prefixes,
            "tags": tags,
        }
        if weekday:
            item["weekday"] = weekday
        return item

    def load_station_slots(self) -> dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
        """Return `{station_id: (daily_slots, weekly_slots)}` from YAML configs."""
        files, sig = self._compute_sig()
        with self._lock:
            if self._cached_sig == sig:
                return self._cached_slots

        result: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]] = {}

        def _ensure_station(st_id: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            if st_id not in result:
                result[st_id] = ([], [])
            return result[st_id]

        # 1. Read optional regular_slots / weekly_slots from config/stations.yaml
        if self._station_path in files:
            raw_cfg = load_yaml_mapping(self._station_path)
            stations_map = raw_cfg.get("stations") if isinstance(raw_cfg.get("stations"), dict) else {}
            for st_id, block in stations_map.items():
                if not isinstance(block, dict):
                    continue
                daily_list, weekly_list = _ensure_station(str(st_id))
                reg_raw = block.get("regular_slots")
                if isinstance(reg_raw, dict):
                    for hhmm, info in reg_raw.items():
                        if isinstance(info, dict):
                            item = self._build_slot_item(hhmm, info)
                            if item:
                                daily_list.append(item)
                elif isinstance(reg_raw, list):
                    for info in reg_raw:
                        if not isinstance(info, dict):
                            continue
                        for raw_t in _expand_times(info.get("time") or info.get("slot_time")):
                            item = self._build_slot_item(raw_t, info)
                            if item:
                                daily_list.append(item)

                wk_raw = block.get("weekly_slots")
                if isinstance(wk_raw, dict):
                    for wday, slots_map in wk_raw.items():
                        try:
                            norm_wday = normalize_weekday(str(wday))
                        except ValueError:
                            continue
                        if not isinstance(slots_map, dict):
                            continue
                        for hhmm, info in slots_map.items():
                            if isinstance(info, dict):
                                item = self._build_slot_item(hhmm, info, weekday=norm_wday)
                                if item:
                                    weekly_list.append(item)
                elif isinstance(wk_raw, list):
                    for info in wk_raw:
                        if not isinstance(info, dict):
                            continue
                        try:
                            norm_wday = normalize_weekday(str(info.get("weekday") or ""))
                        except ValueError:
                            continue
                        for raw_t in _expand_times(info.get("time") or info.get("slot_time")):
                            item = self._build_slot_item(raw_t, info, weekday=norm_wday)
                            if item:
                                weekly_list.append(item)

        # 2. Read per-station YAML files under config/regular_programs/<station_id>.yaml
        for path in files:
            if path == self._station_path:
                continue
            raw_doc = load_yaml_mapping(path)
            station_entries = raw_doc.get("programs")
            if isinstance(station_entries, list):
                station_blocks = {str(raw_doc.get("station_id") or path.stem): station_entries}
            else:
                station_blocks = {
                    str(k): v for k, v in raw_doc.items() if isinstance(v, list)
                }
            for st_id, entries in station_blocks.items():
                daily_list, weekly_list = _ensure_station(st_id)
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    times = _expand_times(entry.get("time") or entry.get("slot_time"))
                    days = entry.get("days")
                    if isinstance(days, list) and days:
                        for raw_day in days:
                            try:
                                norm_wday = normalize_weekday(str(raw_day))
                            except ValueError:
                                continue
                            for raw_t in times:
                                item = self._build_slot_item(raw_t, entry, weekday=norm_wday)
                                if item:
                                    weekly_list.append(item)
                    else:
                        for raw_t in times:
                            item = self._build_slot_item(raw_t, entry)
                            if item:
                                daily_list.append(item)

        excluded_titles: dict[str, tuple[str, ...]] = {}
        for path in files:
            if path == self._station_path:
                continue
            raw_doc = load_yaml_mapping(path)
            station_id = str(raw_doc.get("station_id") or path.stem)
            raw_exclusions = raw_doc.get("exclude_auto_detected_titles", [])
            if isinstance(raw_exclusions, list):
                normalized = tuple(
                    normalize_match_text(str(title))
                    for title in raw_exclusions
                    if normalize_match_text(str(title))
                )
                if normalized:
                    excluded_titles[station_id] = normalized

        min_auto_detected_days = DEFAULT_MIN_AUTO_DETECTED_DAYS
        if self._config_path and self._config_path.is_file():
            cfg_doc = load_yaml_mapping(self._config_path)
            raw_min = cfg_doc.get("min_auto_detected_days")
            if raw_min is not None:
                try:
                    parsed = int(raw_min)
                    if parsed >= 1:
                        min_auto_detected_days = parsed
                except (TypeError, ValueError):
                    pass

        with self._lock:
            self._cached_sig = sig
            self._cached_slots = result
            self._cached_excluded_titles = excluded_titles
            self._cached_min_auto_detected_days = min_auto_detected_days
        return result

    def load_excluded_auto_detected_titles(self) -> dict[str, tuple[str, ...]]:
        """Return per-station titles excluded from auto-detected regular programs."""
        self.load_station_slots()
        with self._lock:
            return dict(self._cached_excluded_titles)

    def load_min_auto_detected_days(self) -> int:
        """Return minimum airing count required to display an auto-detected regular program."""
        self.load_station_slots()
        with self._lock:
            return self._cached_min_auto_detected_days
