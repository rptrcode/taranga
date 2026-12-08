"""Auto-discover daily regular slots and weekly recurring slots from FM transcripts.

Why this exists:
- Radio stations broadcast many shows at the exact same `HHMM` every day (e.g. `0610 ಗೀತಾರಾಧನ`,
  `0745 ಚಿತ್ರಗೀತೆಗಳು`, `1205 ವನಿತಾ ವಿಹಾರ`) or on the same weekday every week (e.g. Monday `0715`
  `ವಚನಾಮೃತ ಸಾಪ್ತಾಹಿಕ ಸಂಚಿಕೆ`).
- Manually curating these across many stations is tedious. This module scans Kannada schedule
  transcripts across multiple dates, groups slots by `(station, HHMM)` and `(station, weekday, HHMM)`,
  extracts consensus Kannada show titles, classifies each slot as `static` vs `variable`, and
  merges them into `station_config.json` without clobbering manual edits.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import date
from difflib import SequenceMatcher
import json
from pathlib import Path
import re
from typing import Any

# Matches DDMMYY prefix in schedule filenames (e.g. '021226_0650_...txt').
FILENAME_DATE_RE = re.compile(r"(?:^|_)(\d{2})(\d{2})(\d{2})_")
# Matches plain 4-digit 24h times already normalized in clean/combined Kannada files.
HHMM_RE = re.compile(r"\b([01]\d|2[0-3])([0-5]\d)\b")
KANNADA_WORD_RE = re.compile(r"[\u0C80-\u0CFF]+")

WEEKDAY_NAMES: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)

# Generic filler words to ignore when extracting the leading show title from a slot line.
_TITLE_STOPWORDS: set[str] = {
    "ಇಂದು", "ನಾಳೆ", "ನಂತರ", "ಮತ್ತು", "ಹಾಗೂ", "ಹಾಗು", "ಇನ್ನು", "ಮುಂದೆ",
    "ಬೆಳಿಗ್ಗೆ", "ಬೆಳಗ್ಗೆ", "ಮಧ್ಯಾಹ್ನ", "ಸಂಜೆ", "ಸಂಜೆಯ", "ರಾತ್ರಿ",
    "ಗಂಟೆ", "ಗಂಟೆಗೆ", "ನಿಮಿಷಕ್ಕೆ", "ನಿಮಿಷ", "ಮಿಷಕ್ಕೆ",
    "ಪ್ರಸಾರ", "ಪ್ರಸಾರದಲ್ಲಿ", "ಪ್ರಸಾರವಾಗಲಿದೆ", "ಪ್ರಸಾರವಾಗಲಿರುವ",
    "ಕೇಂದ್ರದ", "ಕೇಂದ್ರದಿಂದ", "ನಿಲಯದಿಂದ", "ಕೊಡುಗೆ", "ಪ್ರಸ್ತುತಿ",
    "ಕಾರ್ಯಕ್ರಮ", "ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ", "ಕಾರ್ಯಕ್ರಮಗಳ", "ಸರಣಿ",
    "ರಾಜ್ಯ", "ವ್ಯಾಪಿ", "ಜಾಲದಲ್ಲಿ", "ಕೇಳಬಹುದು", "ಕೇಳುತ್ತೀರಿ",
}


def _parse_date_from_name(filename: str) -> date | None:
    m = FILENAME_DATE_RE.search(filename)
    if not m:
        return None
    dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(2000 + yy, mm, dd)
    except ValueError:
        return None


def _extract_opening_phrase(segment: str, max_words: int = 3) -> str:
    """Extract the leading 1-3 meaningful Kannada show-title words from a slot segment."""
    words = KANNADA_WORD_RE.findall(segment)
    picked: list[str] = []
    for w in words:
        if len(w) < 2:
            continue
        if not picked and w in _TITLE_STOPWORDS:
            continue
        if w in _TITLE_STOPWORDS and len(picked) >= 1:
            break
        picked.append(w)
        if len(picked) >= max_words:
            break
    return " ".join(picked)


def _extract_slots_from_clean_file(path: Path) -> dict[str, str]:
    """Extract `{hhmm: segment_text}` from a clean or combined Kannada transcript."""
    text = path.read_text(encoding="utf-8", errors="ignore")
    slots: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # Skip closing clock-time announcements ('ಸಮಯ 0655 ಆಗುತ್ತಲಿದೆ').
        if "ಸಮಯ" in line and any(k in line for k in ("ಆಗುತ್ತಲಿದೆ", "ಆಗುತ್ತಿದೆ", "ಆಗಲಿದೆ")):
            continue
        matches = list(HHMM_RE.finditer(line))
        if not matches:
            continue
        for idx, m in enumerate(matches):
            hhmm = f"{m.group(1)}{m.group(2)}"
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(line)
            body = line[m.end() : end].strip(" .,:;-")
            if body and hhmm not in slots:
                slots[hhmm] = body
    return slots


def _choose_consensus_title(segments: list[str]) -> tuple[str, bool, float]:
    """Pick the consensus Kannada title from multiple days' segments for the same HHMM.

    Returns `(consensus_kn_title, is_static, avg_similarity)`.
    """
    phrases = [_extract_opening_phrase(seg, max_words=3) for seg in segments]
    phrases = [p for p in phrases if p]
    if not phrases:
        return "", False, 0.0

    # Prefer the most frequent 2-word or 3-word opening phrase; fall back to 1-word if needed.
    counts = Counter(phrases)
    top_phrase, top_cnt = counts.most_common(1)[0]
    if top_cnt == 1:
        two_word = Counter(" ".join(p.split()[:2]) for p in phrases if len(p.split()) >= 2)
        if two_word and two_word.most_common(1)[0][1] >= 2:
            top_phrase = two_word.most_common(1)[0][0]
        else:
            one_word = Counter(p.split()[0] for p in phrases)
            top_phrase = one_word.most_common(1)[0][0]

    # Measure cross-day similarity and median length to decide static vs variable.
    sims: list[float] = []
    ref = segments[0]
    for other in segments[1:]:
        sims.append(SequenceMatcher(None, ref[:80], other[:80]).ratio())
    avg_sim = sum(sims) / len(sims) if sims else 0.0
    lengths = sorted(len(s) for s in segments)
    median_len = lengths[len(lengths) // 2]
    is_static = (median_len <= 48 and avg_sim >= 0.72)
    return top_phrase, is_static, avg_sim


def _discover_station_clean_files(input_paths: Sequence[Path]) -> dict[str, dict[date, list[Path]]]:
    """Discover clean/combined Kannada transcripts grouped by `(station_name -> date -> files)`.

    Prefers `*_combined_clean_kannada.txt` or `*_clean_kannada.txt` over raw files because
    they already have normalized 4-digit 24h times and cleaned Kannada spellings.
    """
    by_station: dict[str, dict[date, list[Path]]] = defaultdict(lambda: defaultdict(list))
    seen_files: set[tuple[str, str]] = set()

    for root in input_paths:
        if not root.exists():
            raise FileNotFoundError(f"Input path not found: {root}")
        candidates = (
            [root]
            if root.is_file()
            else sorted(root.rglob("*_clean_kannada.txt"))
        )
        for p in candidates:
            if not p.is_file():
                continue
            d = _parse_date_from_name(p.name)
            if d is None:
                continue
            station = p.parent.name
            dedup_key = (station.lower(), p.name)
            if dedup_key in seen_files:
                continue
            seen_files.add(dedup_key)
            by_station[station][d].append(p)

    return by_station


def learn_slots_to_station_config(
    input_paths: Sequence[Path],
    *,
    station_config_path: Path,
    min_daily_count: int = 3,
    min_daily_ratio: float = 0.45,
    min_weekly_count: int = 2,
    overwrite_existing: bool = False,
) -> dict[str, Any]:
    """Scan transcripts across dates, discover daily & weekly slots, and update `station_config.json`.

    Never overwrites manually curated `regular_slots` / `weekly_slots` entries unless
    `overwrite_existing=True` is passed.
    """
    if station_config_path.is_file():
        cfg = json.loads(station_config_path.read_text(encoding="utf-8"))
        if not isinstance(cfg, dict):
            cfg = {}
    else:
        cfg = {}

    cfg.setdefault(
        "defaults",
        {
            "tolerance_minutes": 20,
            "covers": ["morning", "afternoon", "evening"],
            "includes_next_day": False,
            "has_repeat_broadcasts": False,
        },
    )
    stations_cfg: dict[str, Any] = cfg.setdefault("stations", {})

    by_station = _discover_station_clean_files(input_paths)
    summary: dict[str, dict[str, int]] = {}

    for station_name, dates_map in sorted(by_station.items()):
        total_days = len(dates_map)
        if total_days == 0:
            continue

        # Collect per-HHMM segments across dates and per-(weekday, HHMM) segments.
        daily_segments: dict[str, list[tuple[date, str]]] = defaultdict(list)
        weekly_segments: dict[tuple[str, str], list[tuple[date, str]]] = defaultdict(list)
        weekday_day_counts: Counter[str] = Counter()

        for d, paths in sorted(dates_map.items()):
            wday = WEEKDAY_NAMES[d.weekday()]
            weekday_day_counts[wday] += 1
            day_slots: dict[str, str] = {}
            for p in paths:
                for hhmm, seg in _extract_slots_from_clean_file(p).items():
                    if hhmm not in day_slots or len(seg) > len(day_slots[hhmm]):
                        day_slots[hhmm] = seg
            for hhmm, seg in day_slots.items():
                daily_segments[hhmm].append((d, seg))
                weekly_segments[(wday, hhmm)].append((d, seg))

        # Match existing station key case-insensitively or create a new station block.
        existing_key = next((k for k in stations_cfg if k.lower() == station_name.lower()), station_name)
        st_block: dict[str, Any] = stations_cfg.setdefault(
            existing_key,
            {"display_name": existing_key.replace("_", " "), "bulletins": {}},
        )
        reg_slots: dict[str, Any] = st_block.setdefault("regular_slots", {})
        wk_slots: dict[str, dict[str, Any]] = st_block.setdefault("weekly_slots", {})

        added_daily = 0
        added_weekly = 0

        # 1. Discover daily regular slots.
        daily_threshold = max(min_daily_count, int(round(total_days * min_daily_ratio)))
        learned_daily_hhmms: set[str] = set()
        for hhmm in sorted(daily_segments.keys()):
            entries = daily_segments[hhmm]
            if len(entries) < daily_threshold:
                continue
            title_kn, is_static, _ = _choose_consensus_title([seg for _, seg in entries])
            if not title_kn or len(title_kn) < 3:
                continue
            learned_daily_hhmms.add(hhmm)
            if hhmm not in reg_slots or overwrite_existing:
                prev_en = reg_slots.get(hhmm, {}).get("en", "") if isinstance(reg_slots.get(hhmm), dict) else ""
                reg_slots[hhmm] = {
                    "kn": title_kn,
                    "en": prev_en,
                    "static": is_static,
                    "days_seen": len(entries),
                }
                added_daily += 1

        # 2. Discover weekly recurring slots (for HHMMs not already in daily regular_slots).
        for (wday, hhmm), entries in sorted(weekly_segments.items()):
            if hhmm in learned_daily_hhmms or hhmm in reg_slots:
                continue
            if len(entries) < min_weekly_count:
                continue
            title_kn, is_static, _ = _choose_consensus_title([seg for _, seg in entries])
            if not title_kn or len(title_kn) < 3:
                continue
            wday_map = wk_slots.setdefault(wday, {})
            if hhmm not in wday_map or overwrite_existing:
                prev_en = wday_map.get(hhmm, {}).get("en", "") if isinstance(wday_map.get(hhmm), dict) else ""
                wday_map[hhmm] = {
                    "kn": title_kn,
                    "en": prev_en,
                    "static": is_static,
                    "weeks_seen": len(entries),
                }
                added_weekly += 1

        # Keep regular_slots sorted by HHMM for clean readability.
        st_block["regular_slots"] = dict(sorted(reg_slots.items()))
        summary[existing_key] = {
            "days_scanned": total_days,
            "regular_slots": len(st_block["regular_slots"]),
            "weekly_slots": sum(len(v) for v in wk_slots.values()),
            "added_daily": added_daily,
            "added_weekly": added_weekly,
        }

    station_config_path.parent.mkdir(parents=True, exist_ok=True)
    station_config_path.write_text(
        json.dumps(cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary
