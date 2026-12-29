"""Glossary builder (`build-glossary`) and recurring slot learner (`learn-slots`) stages."""

from __future__ import annotations

from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
from typing import Any

from app.core.config import load_yaml_mapping

_KANNADA_WORD_RE = re.compile(r"[\u0C80-\u0CFF]+")
_CACHE_SCHEMA_VERSION = 1


def load_glossary_auto_config(program_headings_path: Path) -> tuple[int, int, list[str]]:
    """Load `(min_frequency, min_length, stopwords)` from `config/program_headings.yaml`."""
    raw = load_yaml_mapping(program_headings_path)
    auto = raw.get("glossary_auto") if isinstance(raw.get("glossary_auto"), dict) else {}
    min_freq = max(1, int(auto.get("min_frequency") if auto.get("min_frequency") is not None else 50))
    min_len = max(1, int(auto.get("min_length") if auto.get("min_length") is not None else 3))
    raw_stop = auto.get("stopwords")
    stopwords = (
        [str(w).strip() for w in raw_stop if str(w).strip()]
        if isinstance(raw_stop, list)
        else []
    )
    return min_freq, min_len, stopwords


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def update_auto_glossary_cache(
    *,
    transcripts_dir: Path | None,
    cache_path: Path | None,
    min_frequency: int = 50,
    min_length: int = 3,
    stopwords: list[str] | None = None,
    exclude_words: set[str] | frozenset[str] | None = None,
) -> tuple[dict[str, int], int, dict[str, int]]:
    """Incrementally maintain per-file Kannada word counts in `cache_path` and return filtered totals.

    Only new or modified `*_combined_clean_kannada.txt` files (by `mtime_ns` + `size`) are tokenized;
    deleted files are pruned so counts remain exact without rescanning historical transcripts.
    """
    if transcripts_dir is None or not Path(transcripts_dir).is_dir():
        return {}, 0, {"scanned": 0, "cached": 0, "pruned": 0}

    t_root = Path(transcripts_dir)
    cached_files: dict[str, dict[str, Any]] = {}
    if cache_path is not None and Path(cache_path).is_file():
        try:
            loaded = json.loads(Path(cache_path).read_text(encoding="utf-8"))
            if isinstance(loaded, dict) and loaded.get("version") == _CACHE_SCHEMA_VERSION:
                raw_files = loaded.get("files")
                if isinstance(raw_files, dict):
                    cached_files = {
                        str(k): v
                        for k, v in raw_files.items()
                        if isinstance(v, dict) and isinstance(v.get("counts"), dict)
                    }
        except (OSError, ValueError):
            cached_files = {}

    current_files: dict[str, Path] = {}
    for txt_path in sorted(t_root.glob("*/*_combined_clean_kannada.txt")):
        if txt_path.is_file():
            rel = txt_path.relative_to(t_root).as_posix()
            current_files[rel] = txt_path

    dirty = False
    scanned = 0
    reused = 0
    pruned = 0

    for stale_key in [k for k in cached_files if k not in current_files]:
        cached_files.pop(stale_key, None)
        pruned += 1
        dirty = True

    for rel, txt_path in current_files.items():
        try:
            st = txt_path.stat()
        except OSError:
            continue
        mtime_ns = int(st.st_mtime_ns)
        size = int(st.st_size)
        prev = cached_files.get(rel)
        if (
            prev is not None
            and prev.get("mtime_ns") == mtime_ns
            and prev.get("size") == size
        ):
            reused += 1
            continue
        text = txt_path.read_text(encoding="utf-8", errors="ignore")
        word_counts = Counter(_KANNADA_WORD_RE.findall(text))
        cached_files[rel] = {
            "mtime_ns": mtime_ns,
            "size": size,
            "counts": dict(word_counts),
        }
        scanned += 1
        dirty = True

    if dirty and cache_path is not None:
        _write_json_atomic(
            Path(cache_path),
            {"version": _CACHE_SCHEMA_VERSION, "files": cached_files},
        )

    stop_set = set(stopwords or ()) | set(exclude_words or ())
    totals: Counter[str] = Counter()
    for entry in cached_files.values():
        for word, cnt in (entry.get("counts") or {}).items():
            if len(word) >= min_length and word not in stop_set:
                totals[word] += int(cnt)

    auto_glossary = {
        word: cnt
        for word, cnt in totals.most_common()
        if cnt >= min_frequency
    }
    return auto_glossary, len(cached_files), {"scanned": scanned, "cached": reused, "pruned": pruned}


def build_glossary(*, program_headings_path: Path, station_config_path: Path) -> dict[str, Any]:
    """Assemble a deduplicated Kannada/English glossary from YAML headings and station configs."""
    headings_raw = load_yaml_mapping(program_headings_path)
    stations_raw = load_yaml_mapping(station_config_path)

    canonical_kn: list[str] = []
    aliases_map: dict[str, list[str]] = {}
    common = headings_raw.get("common_program_headings")
    if isinstance(common, dict):
        for heading, aliases in common.items():
            clean = str(heading).strip()
            if not clean:
                continue
            canonical_kn.append(clean)
            if isinstance(aliases, list):
                aliases_map[clean] = [str(a).strip() for a in aliases if str(a).strip()]

    station_names: list[str] = []
    st_map = stations_raw.get("stations")
    if isinstance(st_map, dict):
        for sid, cfg in st_map.items():
            if isinstance(cfg, dict):
                for key in ("display_name", "name_kn", "city", "city_kn"):
                    val = str(cfg.get(key) or "").strip()
                    if val and val not in station_names:
                        station_names.append(val)

    return {
        "canonical_headings_count": len(canonical_kn),
        "aliases_count": sum(len(v) for v in aliases_map.values()),
        "station_terms_count": len(station_names),
        "headings": sorted(set(canonical_kn)),
        "aliases": aliases_map,
        "station_terms": station_names,
    }


def learn_recurring_slots(*, web_dir: Path, min_days: int = 3) -> dict[str, list[dict[str, Any]]]:
    """Discover recurring `(time, heading)` slots appearing on at least `min_days` days per station."""
    data_dir = Path(web_dir) / "data"
    discovered: dict[str, list[dict[str, Any]]] = {}
    if not data_dir.is_dir():
        return discovered

    for json_file in sorted(data_dir.glob("*.json")):
        if json_file.name == "stations.json":
            continue
        try:
            payload = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        days = payload.get("days")
        if not isinstance(days, dict):
            continue

        by_time: dict[str, Counter[str]] = defaultdict(Counter)
        for day_obj in days.values():
            for slot in (day_obj.get("slots") or []) if isinstance(day_obj, dict) else []:
                t = str(slot.get("time") or "").strip()
                prog = slot.get("program") or {}
                title = str(prog.get("kn") or prog.get("en") or "").strip().splitlines()[0] if prog else ""
                if t and title:
                    by_time[t][title] += 1

        station_slots: list[dict[str, Any]] = []
        for slot_time, counter in sorted(by_time.items()):
            title, count = counter.most_common(1)[0]
            if count >= max(1, min_days):
                station_slots.append({"time": slot_time, "title": title, "days_seen": count})
        if station_slots:
            discovered[json_file.stem] = station_slots

    return discovered
