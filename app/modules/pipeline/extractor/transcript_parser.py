"""Trilingual transcript grouping, bulletin-window filtering, and slot extraction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import logging
from pathlib import Path
import re
from typing import Any

from ..models import BulletinWindow
from .time_parser import extract_timed_segments, hhmm_to_minutes, period_from_minutes

_LOG = logging.getLogger(__name__)
_IGNORED_FILES = frozenset({"pipeline_daily_merged_timing.txt"})
_TRANSCRIPT_DATE_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})(?:[_-]|$)")
_BULLETIN_HHMM_RE = re.compile(r"^\d{6}[_-]([01]\d|2[0-3])([0-5]\d)(?:[_-]|$)")


@dataclass(frozen=True)
class TranscriptGroup:
    """Grouped clean Kannada, English, and Romanized transcript paths for one bulletin."""

    base_name: str
    broadcast_date: date
    bulletin_min: int | None
    is_combined: bool
    kn_path: Path | None
    en_path: Path | None
    rom_path: Path | None


def parse_transcript_date_and_time(filename: str) -> tuple[date | None, int | None]:
    """Extract `(broadcast_date, bulletin_minutes_since_midnight)` from a transcript filename."""
    m_date = _TRANSCRIPT_DATE_RE.match(filename)
    if not m_date:
        return None, None
    dd, mm, yy = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
    try:
        rec_date = date(2000 + yy, mm, dd)
    except ValueError:
        return None, None
    m_time = _BULLETIN_HHMM_RE.match(filename)
    bulletin_min = int(m_time.group(1)) * 60 + int(m_time.group(2)) if m_time else None
    return rec_date, bulletin_min


def group_station_transcripts(station_dir: Path) -> list[TranscriptGroup]:
    """Group refined `*_clean_kannada.txt`, `*_english.txt`, and `*_romanized.txt` files."""
    if not station_dir.is_dir():
        return []
    grouped: dict[tuple[Path, str], dict[str, Path]] = {}
    order: list[tuple[Path, str]] = []

    for path in sorted(station_dir.rglob("*.txt")):
        if not path.is_file() or path.name in _IGNORED_FILES:
            continue
        stem = path.stem
        if stem.endswith("_combined_kannada"):
            continue
        if stem.endswith("_clean_kannada"):
            base, role = stem[: -len("_clean_kannada")], "kn"
        elif stem.endswith("_english"):
            base, role = stem[: -len("_english")], "en"
        elif stem.endswith("_romanized"):
            base, role = stem[: -len("_romanized")], "rom"
        else:
            continue
        key = (path.parent, base)
        if key not in grouped:
            grouped[key] = {}
            order.append(key)
        grouped[key][role] = path

    results: list[TranscriptGroup] = []
    for parent, base in order:
        files = grouped[(parent, base)]
        kn_p, en_p, rom_p = files.get("kn"), files.get("en"), files.get("rom")
        if not kn_p and not en_p:
            continue
        sample_name = (kn_p or en_p or rom_p).name  # type: ignore[union-attr]
        rec_date, bulletin_min = parse_transcript_date_and_time(sample_name)
        if rec_date is None:
            continue
        results.append(
            TranscriptGroup(
                base_name=base,
                broadcast_date=rec_date,
                bulletin_min=bulletin_min,
                is_combined="_combined" in base,
                kn_path=kn_p,
                en_path=en_p,
                rom_path=rom_p,
            )
        )
    return results


def _matching_bulletin_window(
    group: TranscriptGroup,
    windows: tuple[BulletinWindow, ...] | None,
    tolerance_min: int,
) -> tuple[bool, BulletinWindow | None]:
    """Return `(allowed, matched_window)` enforcing bulletin-only transcript extraction."""
    if windows is None:
        return True, None
    if len(windows) == 0:
        return False, None
    if group.is_combined or group.bulletin_min is None:
        return True, None
    for w in windows:
        if w.matches_bulletin_time(group.bulletin_min, tolerance_min):
            return True, w
    return False, None


def _normalize_heading(title: str, aliases: dict[str, str]) -> str:
    clean = title.strip()
    if clean in aliases:
        return aliases[clean]
    for variant, canonical in aliases.items():
        if clean.startswith(variant):
            rest = clean[len(variant) :].strip()
            return f"{canonical} {rest}".strip() if rest else canonical
    return clean


def _align_secondary(
    primary_times: list[str],
    secondary: list[tuple[str, str]],
    max_delta_min: int = 10,
) -> dict[int, str]:
    """Match secondary-language `(HH:MM, text)` entries to primary slot indices by nearest time."""
    if not secondary:
        return {}
    by_exact: dict[str, list[int]] = {}
    sec_mins: list[int | None] = []
    for idx, (hhmm, _txt) in enumerate(secondary):
        by_exact.setdefault(hhmm, []).append(idx)
        sec_mins.append(hhmm_to_minutes(hhmm))

    used: set[int] = set()
    aligned: dict[int, str] = {}
    for p_idx, p_hhmm in enumerate(primary_times):
        for s_idx in by_exact.get(p_hhmm, ()):
            if s_idx not in used:
                used.add(s_idx)
                aligned[p_idx] = secondary[s_idx][1]
                break

    for p_idx, p_hhmm in enumerate(primary_times):
        if p_idx in aligned:
            continue
        p_min = hhmm_to_minutes(p_hhmm)
        if p_min is None:
            continue
        best_idx: int | None = None
        best_diff = max_delta_min + 1
        for s_idx, s_min in enumerate(sec_mins):
            if s_idx in used or s_min is None:
                continue
            diff = abs(s_min - p_min)
            if diff < best_diff:
                best_diff = diff
                best_idx = s_idx
        if best_idx is not None:
            used.add(best_idx)
            aligned[p_idx] = secondary[best_idx][1]
    return aligned


def _resolve_slot_date(
    broadcast_date: date,
    slot_min: int,
    bulletin_min: int | None,
    matched_window: BulletinWindow | None,
) -> date:
    """Resolve whether a slot in an evening/night bulletin belongs to the next calendar day."""
    if matched_window is None or not matched_window.includes_next_day:
        return broadcast_date
    if bulletin_min is not None and bulletin_min >= 22 * 60:
        return broadcast_date + timedelta(days=1)
    if slot_min < 17 * 60:
        return broadcast_date + timedelta(days=1)
    return broadcast_date


def _slot_richness(slot: dict[str, Any]) -> tuple[int, int, int]:
    prog = slot.get("program") or {}
    lang_count = sum(1 for k in ("kn", "en", "rom") if str(prog.get(k) or "").strip())
    kn_len = len(str(prog.get("kn") or "").strip())
    en_len = len(str(prog.get("en") or "").strip())
    return (lang_count, kn_len, en_len)


def extract_station_transcript_days(
    *,
    station_id: str,
    transcripts_dir: Path,
    aliases: dict[str, str],
    bulletin_windows: tuple[BulletinWindow, ...] | None = None,
    tolerance_min: int = 20,
) -> tuple[dict[str, dict[str, Any]], int]:
    """Parse all bulletin-eligible transcripts for a station into `{iso_date: {'date', 'slots'}}`."""
    st_dir = Path(transcripts_dir) / station_id
    groups = group_station_transcripts(st_dir)
    if not groups:
        return {}, 0

    # Store `(is_combined, slot_dict)` keyed by `(iso_day, hhmm)` so combined bulletins win cleanly.
    merged: dict[tuple[str, str], tuple[bool, dict[str, Any]]] = {}
    files_processed = 0

    for group in groups:
        allowed, matched_win = _matching_bulletin_window(group, bulletin_windows, tolerance_min)
        if not allowed:
            _LOG.debug(
                "Skipping non-bulletin transcript %s/%s (bulletin_min=%s)",
                station_id,
                group.base_name,
                group.bulletin_min,
            )
            continue

        kn_segs = (
            extract_timed_segments(group.kn_path.read_text(encoding="utf-8", errors="replace"))
            if group.kn_path is not None
            else []
        )
        en_segs = (
            extract_timed_segments(group.en_path.read_text(encoding="utf-8", errors="replace"))
            if group.en_path is not None
            else []
        )
        rom_segs = (
            extract_timed_segments(group.rom_path.read_text(encoding="utf-8", errors="replace"))
            if group.rom_path is not None
            else []
        )
        files_processed += sum(1 for p in (group.kn_path, group.en_path, group.rom_path) if p is not None)

        source_name = (group.kn_path or group.en_path).name  # type: ignore[union-attr]
        if kn_segs:
            primary_times = [t for t, _ in kn_segs]
            en_map = _align_secondary(primary_times, en_segs)
            rom_map = _align_secondary(primary_times, rom_segs)
            entries = [
                (hhmm, _normalize_heading(kn_text, aliases), en_map.get(idx, ""), rom_map.get(idx, ""))
                for idx, (hhmm, kn_text) in enumerate(kn_segs)
            ]
        elif en_segs:
            primary_times = [t for t, _ in en_segs]
            rom_map = _align_secondary(primary_times, rom_segs)
            entries = [
                (hhmm, "", en_text, rom_map.get(idx, ""))
                for idx, (hhmm, en_text) in enumerate(en_segs)
            ]
        else:
            continue

        for hhmm, kn_txt, en_txt, rom_txt in entries:
            slot_min = hhmm_to_minutes(hhmm)
            if slot_min is None:
                continue
            target_day = _resolve_slot_date(group.broadcast_date, slot_min, group.bulletin_min, matched_win)
            iso_day = target_day.isoformat()
            candidate = {
                "time": hhmm,
                "period": period_from_minutes(slot_min),
                "time_kn": "",
                "program": {"kn": kn_txt, "en": en_txt, "rom": rom_txt},
                "title_unverified": False,
                "expected_from_schedule": False,
                "sources": [source_name],
                "has_conflict": False,
                "conflicts": [],
                "archived": False,
                "archive_coverage": "missing",
                "archive_files": [],
            }

            key = (iso_day, hhmm)
            prev = merged.get(key)
            if prev is None:
                merged[key] = (group.is_combined, candidate)
                continue

            prev_combined, prev_slot = prev
            sources = sorted(set([*(prev_slot.get("sources") or []), source_name]))
            replace = (group.is_combined and not prev_combined) or (
                group.is_combined == prev_combined and _slot_richness(candidate) > _slot_richness(prev_slot)
            )
            if replace:
                # Preserve any missing language fields from the previous slot.
                for lang in ("kn", "en", "rom"):
                    if not candidate["program"][lang] and prev_slot["program"].get(lang):
                        candidate["program"][lang] = prev_slot["program"][lang]
                candidate["sources"] = sources
                merged[key] = (group.is_combined, candidate)
            else:
                for lang in ("kn", "en", "rom"):
                    if not prev_slot["program"].get(lang) and candidate["program"][lang]:
                        prev_slot["program"][lang] = candidate["program"][lang]
                prev_slot["sources"] = sources

    days: dict[str, dict[str, Any]] = {}
    for (iso_day, _hhmm), (_is_comb, slot) in sorted(merged.items()):
        days.setdefault(iso_day, {"date": iso_day, "slots": []})["slots"].append(slot)
    for day_obj in days.values():
        day_obj["slots"].sort(key=lambda s: s["time"])
    return days, files_processed
