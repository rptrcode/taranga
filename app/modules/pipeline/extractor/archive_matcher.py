"""Archive audio indexing and slot coverage matching for schedule extraction."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from ..models import (
    SUPPORTED_AUDIO_SUFFIXES,
    parse_chunk_duration_minutes,
    parse_chunk_time_minutes,
    parse_date_dir,
)
from .time_parser import hhmm_to_minutes


def index_archive_files(archive_dir: Path) -> dict[str, dict[str, list[tuple[int | None, str]]]]:
    """Index archive audio files by `station_id -> iso_date -> [(chunk_min, rel_path)]`."""
    index: dict[str, dict[str, list[tuple[int | None, str]]]] = {}
    root = Path(archive_dir)
    if not root.is_dir():
        return index
    for path in root.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_AUDIO_SUFFIXES:
            continue
        rel = path.relative_to(root)
        parts = rel.parts
        rec_date: date | None = None
        station_id: str | None = None
        for idx, part in enumerate(parts[:-1]):
            parsed = parse_date_dir(part)
            if parsed is not None:
                rec_date = parsed
                if idx + 1 < len(parts) - 1:
                    station_id = parts[idx + 1]
                break
        if rec_date is None or not station_id:
            continue
        chunk_min = parse_chunk_time_minutes(path.name)
        index.setdefault(station_id, {}).setdefault(rec_date.isoformat(), []).append((chunk_min, rel.as_posix()))

    for by_day in index.values():
        for recs in by_day.values():
            recs.sort(key=lambda item: (item[0] if item[0] is not None else -1, item[1]))
    return index


def _merged_overlap_min(intervals: list[tuple[int, int]]) -> int:
    if not intervals:
        return 0
    ordered = sorted(intervals)
    cur_s, cur_e = ordered[0]
    total = 0
    for s, e in ordered[1:]:
        if s <= cur_e:
            cur_e = max(cur_e, e)
        else:
            total += max(0, cur_e - cur_s)
            cur_s, cur_e = s, e
    total += max(0, cur_e - cur_s)
    return total


def attach_archive_coverage(
    slots: list[dict[str, Any]],
    recordings: list[tuple[int | None, str]],
    *,
    chunk_duration_min: int = 15,
) -> None:
    """Attach `archive_files`, `archived`, and `archive_coverage` (`full`/`partial`/`missing`) to slots."""
    if not slots:
        return
    slots.sort(key=lambda s: s["time"])
    dur = max(1, chunk_duration_min)
    slot_mins = [hhmm_to_minutes(str(s.get("time") or "")) for s in slots]

    for idx, slot in enumerate(slots):
        start_m = slot_mins[idx]
        if start_m is None:
            slot["archive_files"] = []
            slot["archived"] = False
            slot["archive_coverage"] = "missing"
            continue

        # Prefer explicit `end_time` (from regular_programs YAML) when present;
        # otherwise estimate slot end from the next slot's start (clamped to 5..60 minutes).
        explicit_end_m = hhmm_to_minutes(str(slot.get("end_time") or ""))
        if explicit_end_m is not None and explicit_end_m > start_m:
            end_m = explicit_end_m
        else:
            next_m = slot_mins[idx + 1] if idx + 1 < len(slot_mins) else None
            if next_m is not None and next_m > start_m:
                end_m = start_m + min(60, max(5, next_m - start_m))
            else:
                end_m = start_m + 30
        span = max(1, end_m - start_m)

        matched_files: list[str] = []
        overlaps: list[tuple[int, int]] = []
        for c_min, rel_path in recordings:
            if c_min is None:
                continue
            file_dur = parse_chunk_duration_minutes(rel_path, default_min=dur)
            c_end = c_min + file_dur
            ov_s = max(start_m, c_min)
            ov_e = min(end_m, c_end)
            if ov_e > ov_s:
                matched_files.append(rel_path)
                overlaps.append((ov_s, ov_e))

        unique_files = sorted(set(matched_files))
        covered = _merged_overlap_min(overlaps)
        if not unique_files:
            coverage = "missing"
        elif covered >= int(span * 0.85):
            coverage = "full"
        else:
            coverage = "partial"

        slot["archive_files"] = unique_files
        slot["archived"] = bool(unique_files)
        slot["archive_coverage"] = coverage
