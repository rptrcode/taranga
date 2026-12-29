"""Pure WAV discovery, day-chunked batching, and tar.gz bundle packing/unpacking for Colab."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
import io
import json
import logging
from pathlib import Path
import re
import tarfile
from typing import Any

import yaml

from app.core.config import load_yaml_mapping

from ..glossary_stage import build_glossary, load_glossary_auto_config, update_auto_glossary_cache
from ..spelling import load_kannada_spelling_rules
from .models import ColabBatch

_LOG = logging.getLogger(__name__)
_DDMMYY_RE = re.compile(r"^(\d{6})(?:[_-]|$)")


def extract_ddmmyy(filename: str) -> str:
    """Return leading `DDMMYY` date token from a WAV filename, or `'undated'`."""
    m = _DDMMYY_RE.match(filename)
    return m.group(1) if m else "undated"


def discover_pending_wavs(
    pending_wavs_dir: Path,
    *,
    stations_filter: list[str] | None = None,
    allowed_dates: set[str] | None = None,
) -> list[tuple[str, Path]]:
    """Return sorted `(station_id, wav_path)` pairs found under `pending_wavs_dir/<station_id>/`."""
    root = Path(pending_wavs_dir)
    if not root.is_dir():
        return []
    allowed = set(stations_filter) if stations_filter else None
    found: list[tuple[str, Path]] = []
    for st_dir in sorted(root.iterdir()):
        if not st_dir.is_dir():
            continue
        station_id = st_dir.name
        if allowed is not None and station_id not in allowed:
            continue
        for wav in sorted(st_dir.glob("*.wav")):
            if not wav.is_file():
                continue
            if allowed_dates is not None and extract_ddmmyy(wav.name) not in allowed_dates:
                continue
            found.append((station_id, wav))
    return found


def build_colab_batches(
    wav_items: list[tuple[str, Path]],
    *,
    batch_days: int = 5,
    max_batch_wavs: int | None = None,
    recombine_day_keys: list[tuple[str, str]] | None = None,
) -> list[ColabBatch]:
    """Partition `(station_id, wav_path)` items (plus optional 0-WAV recombine keys) into station-day batches."""
    extra_keys = [(str(st), str(dd)) for st, dd in (recombine_day_keys or []) if st and dd]
    if not wav_items and not extra_keys:
        return []
    max_days = max(1, batch_days)
    wav_cap = max(1, max_batch_wavs) if max_batch_wavs is not None and max_batch_wavs > 0 else None

    by_key: dict[tuple[str, str], list[tuple[str, Path]]] = defaultdict(list)
    for station_id, wav_path in wav_items:
        by_key[(station_id, extract_ddmmyy(wav_path.name))].append((station_id, wav_path))
    for key in extra_keys:
        by_key.setdefault(key, [])

    # Order station-first, then chronologically (YY, MM, DD) so consecutive days stay together.
    def _key_sort(item: tuple[str, str]) -> tuple[str, int, str]:
        station_id, ddmm = item
        if len(ddmm) == 6 and ddmm.isdigit():
            return (station_id, 0, f"{ddmm[4:6]}{ddmm[2:4]}{ddmm[0:2]}")
        return (station_id, 1, ddmm)

    ordered_keys = sorted(by_key.keys(), key=_key_sort)
    batches: list[ColabBatch] = []
    cur_keys: list[tuple[str, str]] = []
    cur_items: list[tuple[str, Path]] = []

    for key in ordered_keys:
        key_items = sorted(by_key[key], key=lambda pair: pair[1].name)
        # A single station-day may contain several bulletin WAVs and must honor the cap too.
        if not key_items:
            item_groups: list[list[tuple[str, Path]]] = [[]]
        elif wav_cap is not None:
            item_groups = [key_items[i : i + wav_cap] for i in range(0, len(key_items), wav_cap)]
        else:
            item_groups = [key_items]
        for group_items in item_groups:
            station_changed = bool(cur_keys and cur_keys[-1][0] != key[0])
            exceeds_days = len(cur_keys) >= max_days
            exceeds_wavs = wav_cap is not None and (len(cur_items) + len(group_items)) > wav_cap
            if cur_keys and (station_changed or exceeds_days or exceeds_wavs):
                batches.append(
                    ColabBatch(
                        index=len(batches) + 1,
                        day_keys=tuple(cur_keys),
                        wav_items=tuple(cur_items),
                    )
                )
                cur_keys = []
                cur_items = []
            cur_keys.append(key)
            cur_items.extend(group_items)

    if cur_keys:
        batches.append(
            ColabBatch(
                index=len(batches) + 1,
                day_keys=tuple(cur_keys),
                wav_items=tuple(cur_items),
            )
        )
    return batches


def _add_bytes(tar: tarfile.TarFile, arcname: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def _synthesize_regular_programs_yaml(regular_programs_dir: Path | None) -> bytes | None:
    """Merge per-station `config/regular_programs/*.yaml` into the flat `{station_id: [entries...]}` YAML for Colab."""
    if regular_programs_dir is None or not Path(regular_programs_dir).is_dir():
        return None
    combined: dict[str, list[Any]] = {}
    for path in sorted(Path(regular_programs_dir).glob("*.yaml")):
        raw = load_yaml_mapping(path)
        station_id = str(raw.get("station_id") or path.stem).strip()
        programs = raw.get("programs")
        if station_id and isinstance(programs, list) and programs:
            combined[station_id] = programs
    if not combined:
        return None
    return yaml.safe_dump(combined, allow_unicode=True, sort_keys=False).encode("utf-8")


def _infer_bulletin_covers(hhmm: str, includes_next_day: bool) -> list[str]:
    """Infer Colab `covers` period labels from a 4-digit bulletin start time (`HHMM`)."""
    hour = int(hhmm[:2])
    if hour < 12:
        covers = ["morning", "afternoon", "evening"]
    elif hour < 17:
        covers = ["afternoon", "evening", "night"]
    elif hour < 21:
        covers = ["evening", "night"]
    else:
        covers = ["night"]
    if includes_next_day and "next_morning" not in covers:
        covers.append("next_morning")
    return covers


def _synthesize_schedule_yaml(pipeline_config_path: Path | None) -> bytes | None:
    """Derive a Colab-compatible `schedule.yaml` from `config/pipeline.yaml` (`bulletin_windows`)."""
    if pipeline_config_path is None or not Path(pipeline_config_path).is_file():
        return None
    raw = load_yaml_mapping(Path(pipeline_config_path))
    windows_map = raw.get("bulletin_windows")
    if not isinstance(windows_map, dict) or not windows_map:
        return None

    defaults_raw = raw.get("bulletin_defaults")
    defaults = dict(defaults_raw) if isinstance(defaults_raw, dict) else {}
    streams: list[dict[str, Any]] = []
    for station_id, entries in windows_map.items():
        if not isinstance(station_id, str) or not isinstance(entries, list) or not entries:
            continue
        bulletins: dict[str, dict[str, Any]] = {}
        for item in entries:
            if not isinstance(item, dict):
                continue
            win = str(item.get("window") or "").strip()
            start_part = win.split("-", 1)[0].strip() if "-" in win else win
            match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", start_part)
            if not match:
                continue
            hhmm = f"{int(match.group(1)):02d}{int(match.group(2)):02d}"
            includes_next = bool(item.get("includes_next_day", False))
            raw_covers = item.get("covers")
            covers = (
                [str(c).strip() for c in raw_covers if str(c).strip()]
                if isinstance(raw_covers, list) and raw_covers
                else _infer_bulletin_covers(hhmm, includes_next)
            )
            bulletins[hhmm] = {
                "includes_next_day": includes_next,
                "covers": covers,
            }
        if bulletins:
            streams.append({"station_id": station_id, "bulletins": bulletins})

    if not streams:
        return None
    payload: dict[str, Any] = {
        "bulletin_defaults": defaults,
        "streams": streams,
    }
    return yaml.safe_dump(payload, allow_unicode=True, sort_keys=False).encode("utf-8")


def pack_single_wav_bundle(station_id: str, wav_path: Path, bundle_path: Path) -> int:
    """Pack a single WAV file into a compact `.tar.gz` upload chunk."""
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    with tarfile.open(bundle_path, "w:gz", compresslevel=4) as tar:
        if wav_path.is_file():
            tar.add(wav_path, arcname=f"{station_id}/{wav_path.name}")
            added = 1
    return added


def _previous_ddmmyy(ddmm: str) -> str | None:
    """Return the previous calendar day as `DDMMYY` for a valid `DDMMYY` token."""
    if len(ddmm) != 6 or not ddmm.isdigit():
        return None
    try:
        prev = date(2000 + int(ddmm[4:6]), int(ddmm[2:4]), int(ddmm[0:2])) - timedelta(days=1)
    except ValueError:
        return None
    return f"{prev.day:02d}{prev.month:02d}{prev.year % 100:02d}"


def _stations_with_next_day_bulletins(pipeline_config_path: Path | None) -> set[str]:
    """Return station IDs configured with `includes_next_day: true` in `pipeline.yaml`."""
    if pipeline_config_path is None or not Path(pipeline_config_path).is_file():
        return set()
    raw = load_yaml_mapping(Path(pipeline_config_path))
    windows_map = raw.get("bulletin_windows")
    if not isinstance(windows_map, dict):
        return set()
    stations: set[str] = set()
    for station_id, entries in windows_map.items():
        if not isinstance(station_id, str) or not isinstance(entries, list):
            continue
        if any(isinstance(item, dict) and bool(item.get("includes_next_day", False)) for item in entries):
            stations.add(station_id)
    return stations


def pack_batch_bundle(
    batch: ColabBatch,
    bundle_path: Path,
    *,
    station_config_path: Path,
    program_headings_path: Path,
    pipeline_config_path: Path | None = None,
    regular_programs_dir: Path | None = None,
    existing_transcripts_dir: Path | None = None,
    glossary_cache_path: Path | None = None,
    transcript_rules_path: Path | None = None,
    kannada_spelling_path: Path | None = None,
    include_wavs: bool = True,
) -> int:
    """Pack batch WAVs + YAML-derived glossary & metadata into a `.tar.gz` bundle."""
    bundle_path.parent.mkdir(parents=True, exist_ok=True)
    added = 0
    seen: set[str] = set()

    glossary = build_glossary(
        program_headings_path=program_headings_path,
        station_config_path=station_config_path,
    )
    # Emit Option 2 glossary.json keys (`manual_words`, `glossary`, `stopwords`, `files_scanned`)
    # required by `colab/daily_merged_pipeline.py:load_glossary_from_json()`.
    manual_words: list[str] = []
    seen_words: set[str] = set()
    for term in (
        *(glossary.get("headings") or ()),
        *(glossary.get("station_terms") or ()),
        *(a for vals in (glossary.get("aliases") or {}).values() for a in vals),
    ):
        cleaned = str(term).strip()
        if cleaned and cleaned not in seen_words:
            seen_words.add(cleaned)
            manual_words.append(cleaned)
    resolved_spelling_path = kannada_spelling_path
    if resolved_spelling_path is None:
        base_cfg_dir = (
            Path(pipeline_config_path).parent
            if pipeline_config_path is not None
            else Path(program_headings_path).parent
        )
        candidate_spelling = base_cfg_dir / "kannada_spelling.yaml"
        if candidate_spelling.is_file():
            resolved_spelling_path = candidate_spelling
    spelling_rules = load_kannada_spelling_rules(
        resolved_spelling_path,
        program_headings_path=program_headings_path,
        regular_programs_dir=regular_programs_dir,
    )

    min_freq, min_len, stopwords = load_glossary_auto_config(program_headings_path)
    auto_glossary, files_scanned, cache_stats = update_auto_glossary_cache(
        transcripts_dir=existing_transcripts_dir,
        cache_path=glossary_cache_path,
        min_frequency=min_freq,
        min_length=min_len,
        stopwords=stopwords,
        exclude_words=spelling_rules.wrong_words,
    )
    _LOG.debug(
        "Auto glossary ready (%d terms from %d files; scanned=%d cached=%d pruned=%d)",
        len(auto_glossary),
        files_scanned,
        cache_stats["scanned"],
        cache_stats["cached"],
        cache_stats["pruned"],
    )
    glossary_payload = {
        **glossary,
        "manual_words": manual_words,
        "glossary": auto_glossary,
        "stopwords": stopwords,
        "files_scanned": files_scanned,
    }
    stations_yaml = load_yaml_mapping(station_config_path)
    headings_yaml = load_yaml_mapping(program_headings_path)
    station_cfg_compat = {
        "stations": stations_yaml.get("stations") or {},
        "common_program_headings": headings_yaml.get("common_program_headings") or {},
    }

    with tarfile.open(bundle_path, "w:gz", compresslevel=4) as tar:
        _add_bytes(tar, "glossary.json", json.dumps(glossary_payload, ensure_ascii=False, indent=2).encode("utf-8"))
        seen.add("glossary.json")
        added += 1

        _add_bytes(
            tar,
            "station_config.json",
            json.dumps(station_cfg_compat, ensure_ascii=False, indent=2).encode("utf-8"),
        )
        seen.add("station_config.json")
        added += 1

        if pipeline_config_path is not None and Path(pipeline_config_path).is_file():
            tar.add(pipeline_config_path, arcname="pipeline.yaml")
            seen.add("pipeline.yaml")
            added += 1
            sched_bytes = _synthesize_schedule_yaml(pipeline_config_path)
            if sched_bytes is not None:
                _add_bytes(tar, "schedule.yaml", sched_bytes)
                seen.add("schedule.yaml")
                added += 1

        reg_bytes = _synthesize_regular_programs_yaml(regular_programs_dir)
        if reg_bytes is not None:
            _add_bytes(tar, "regular_programs.yaml", reg_bytes)
            seen.add("regular_programs.yaml")
            added += 1

        resolved_rules_path = transcript_rules_path
        if resolved_rules_path is None and pipeline_config_path is not None:
            candidate_rules = Path(pipeline_config_path).parent / "transcript_rules.yaml"
            if candidate_rules.is_file():
                resolved_rules_path = candidate_rules
        if resolved_rules_path is not None and Path(resolved_rules_path).is_file():
            tar.add(resolved_rules_path, arcname="transcript_rules.yaml")
            seen.add("transcript_rules.yaml")
            added += 1

        if resolved_spelling_path is not None and Path(resolved_spelling_path).is_file():
            tar.add(resolved_spelling_path, arcname="kannada_spelling.yaml")
            seen.add("kannada_spelling.yaml")
            added += 1

        if include_wavs:
            for station_id, wav_path in batch.wav_items:
                arcname = f"{station_id}/{wav_path.name}"
                if arcname not in seen and wav_path.is_file():
                    tar.add(wav_path, arcname=arcname)
                    seen.add(arcname)
                    added += 1

        # Include any existing raw transcripts / manifests for the batch's (station, DDMMYY) dates,
        # plus (D-1) raw transcripts for stations with `includes_next_day: true` bulletins so
        # Stage 1.5 can always combine yesterday's 18:00/23:00 bulletin into today's schedule.
        if existing_transcripts_dir is not None and Path(existing_transcripts_dir).is_dir():
            next_day_stations = _stations_with_next_day_bulletins(pipeline_config_path)
            dates_by_st: dict[str, set[str]] = defaultdict(set)
            prev_dates_by_st: dict[str, set[str]] = defaultdict(set)
            for st, ddmm in batch.day_keys:
                if ddmm != "undated":
                    dates_by_st[st].add(ddmm)
                    if st in next_day_stations:
                        prev_dd = _previous_ddmmyy(ddmm)
                        if prev_dd and prev_dd not in dates_by_st[st]:
                            prev_dates_by_st[st].add(prev_dd)
            for st, target_dates in sorted(dates_by_st.items()):
                st_dir = Path(existing_transcripts_dir) / st
                if not st_dir.is_dir():
                    continue
                manifest = st_dir / ".combined_manifest.json"
                if manifest.is_file():
                    arcname = f"{st}/.combined_manifest.json"
                    if arcname not in seen:
                        tar.add(manifest, arcname=arcname)
                        seen.add(arcname)
                        added += 1
                prev_dates = prev_dates_by_st.get(st, set()) - target_dates
                for txt in sorted(st_dir.glob("*.txt")):
                    txt_date = extract_ddmmyy(txt.name)
                    include_same_day = txt_date in target_dates
                    include_prev_raw = (
                        txt_date in prev_dates
                        and "_combined_" not in txt.name
                        and not txt.stem.endswith(("_clean_kannada", "_english", "_romanized"))
                    )
                    if include_same_day or include_prev_raw:
                        arcname = f"{st}/{txt.name}"
                        if arcname not in seen:
                            tar.add(txt, arcname=arcname)
                            seen.add(arcname)
                            added += 1

    _LOG.debug("Packed Colab batch #%d (%d files) -> %s", batch.index, added, bundle_path)
    return added


def unpack_batch_results(
    results_tar_path: Path,
    *,
    transcripts_dir: Path,
) -> list[Path]:
    """Safely extract `.txt` and `.combined_manifest.json` files from a Colab results tarball."""
    out_root = Path(transcripts_dir).resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    with tarfile.open(results_tar_path, "r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                continue
            if not (rel.name.endswith(".txt") or rel.name == ".combined_manifest.json"):
                continue
            dst = (out_root / rel).resolve()
            if not dst.is_relative_to(out_root):
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            extracted = tar.extractfile(member)
            if extracted is None:
                continue
            dst.write_bytes(extracted.read())
            written.append(dst)
    return written
