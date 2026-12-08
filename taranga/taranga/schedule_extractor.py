"""Kannada radio schedule extractor from ASR transcript .txt files."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import time
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("kannada_schedule")
FILENAME_DT_PATTERN = re.compile(
    r"(?:^|_)(\d{2})(\d{2})(\d{2})_(\d{2})(\d{2})(?:(\d{2}))?(?:_|$)"
)
# Daily-merged transcripts (e.g. 041226_combined_clean_kannada.txt) encode only DDMMYY.
FILENAME_DATE_ONLY_PATTERN = re.compile(r"(?:^|_)(\d{2})(\d{2})(\d{2})(?:_|$)")

EXTRACT_CACHE_FILENAME = ".extract_cache.json"
EXTRACT_CACHE_SCHEMA_VERSION = 1
_CACHE_CONFIG_KEYS: Tuple[str, ...] = (
    "hour_patterns",
    "minute_patterns",
    "hour_tokens",
    "minute_tokens",
    "special_time_phrases",
    "period_keywords",
    "min_program_chars",
    "context_window_chars",
    "default_period_hint",
)


def configure_logging(verbose: bool) -> None:
    """Configure console logging level and format for schedule extraction."""
    level = logging.DEBUG if verbose else logging.WARNING
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


@dataclass
class ScheduleSlot:
    schedule_date: str
    period_hint: str
    time_24h_guess: str
    time_kn: str
    program_kn: str
    program_en: str = ""
    program_rom: str = ""
    source_files: List[str] = field(default_factory=list)
    has_conflict: bool = False
    conflicts: List[Dict[str, str]] = field(default_factory=list)
    archived: bool = False
    archive_coverage: str = "missing"
    archive_files: List[Dict[str, Any]] = field(default_factory=list)


def build_time_regex(config: Dict[str, Any]) -> re.Pattern[str]:
    """Build the Kannada time expression regex dynamically from configuration."""
    hour_patterns = sorted(set(config.get("hour_patterns", [])), key=len, reverse=True)
    minute_patterns = sorted(set(config.get("minute_patterns", [])), key=len, reverse=True)
    special_phrases = sorted(
        set(config.get("special_time_phrases", {}).keys()), key=len, reverse=True
    )

    if not hour_patterns:
        raise ValueError("'hour_patterns' is missing or empty in schedule_extractor config.")

    hour_alt = "(?:" + "|".join(re.escape(p) for p in hour_patterns) + ")"
    word_minutes = [p for p in minute_patterns if not p.isdigit()]
    digit_minutes = [p for p in minute_patterns if p.isdigit()]

    min_alt = (
        "(?:" + "|".join(re.escape(p) for p in minute_patterns) + ")" if minute_patterns else ""
    )
    word_min_alt = (
        "(?:" + "|".join(re.escape(p) for p in word_minutes) + ")" if word_minutes else ""
    )
    digit_min_alt = (
        "(?:" + "|".join(re.escape(p) for p in digit_minutes) + ")" if digit_minutes else ""
    )

    # ASR variants of 'ಗಂಟೆ' and 'ಕ್ಕೆ'
    hour_marker = r"(?:[ಗಘಬ]ು?ಂಟ(?:ೆಗಳಾಗಿ|ೆಗಳು|ೆಗೆ|ೆ|ು|ಾ)?|ಕ್ಕೆ)"
    # ASR variants of 'ನಿಮಿಷಕ್ಕೆ'
    min_marker = (
        r"(?:(?:ನಿಮಿಷ|ನಿಮಷ|ನಮಿಷ|ನಮಶ|ನುಮಿಷ|ನುಮಷೆ|ನಿಮಷೆ|ನಮಷೆ|ಮುಷೆ|ರೂಮಿಷ|ಮೂಮಿಷ|ತುರಂಶ|ರಂಶಿ?|ರಿಂಶ|ನಂಶ|ಮಿಷ)"
        r"(?:ಕ್ಕೆ|ಕೆಯ|ಕೆ|ಿಗೆ|ಗಳು|ವಾಗುತ್ತಿದೆ|ವಾಗಲಿದೆ)?|ನೈಮ್\s*ಶಕ್ಕಿ|ಕ್ಕೆ|ಕೆ|ಗೆ)"
    )

    standalone_tokens = [
        p
        for p in dict.fromkeys([*special_phrases, *hour_patterns])
        if p.endswith("ಕ್ಕೆ")
        or p in ("ಅರವತ್ತು", "ಎಪ್ಪತ್ತು", "ಅರಮೂವತ್ತ")
        or p in special_phrases
    ]

    branches = []
    min_opt = rf"(?:\s*(?:ನೂರ\s+)?{min_alt})?[\s’']*(?:{min_marker})?" if min_alt else ""
    branches.append(rf"{hour_alt}\s*{hour_marker}{min_opt}")

    if word_min_alt:
        branches.append(rf"{hour_alt}\s*(?:ನೂರ\s+)?{word_min_alt}[\s’']*(?:{min_marker})?")

    if digit_min_alt:
        branches.append(rf"{hour_alt}\s+{digit_min_alt}\s*{min_marker}")

    branches.append(r"(?:[01]?\d|2[0-3])[0-5]\d\s*(?:ಕ್ಕೆ|ಗೆ)")
    branches.append(r"(?:[01]\d|2[0-3])[0-5]\d")

    if standalone_tokens:
        standalone_alt = "(?:" + "|".join(re.escape(p) for p in standalone_tokens) + ")"
        branches.append(standalone_alt)

    pattern_str = r"(?<!\S)(?P<time>" + "|".join(branches) + r")(?=\s|$|[,.])"
    return re.compile(pattern_str, re.UNICODE)


def parse_kannada_hm(time_kn: str, config: Dict[str, Any]) -> Optional[Tuple[int, int]]:
    """Extract 12-hour (hour, minute) from a Kannada spoken time phrase."""
    s = time_kn.strip()
    hour_tokens: Dict[str, int] = config.get("hour_tokens", {})
    minute_tokens: Dict[str, int] = config.get("minute_tokens", {})
    special_phrases: Dict[str, List[int]] = config.get("special_time_phrases", {})

    hour: Optional[int] = None
    minute: int = 0

    for phrase, hm in special_phrases.items():
        if phrase in s and len(hm) == 2:
            hour, minute = int(hm[0]), int(hm[1])
            break

    if hour is None:
        compact_match = re.match(r"^([01]?\d|2[0-3])([0-5]\d)(?:\s*(?:ಕ್ಕೆ|ಗೆ))?$", s)
        if compact_match:
            hour = int(compact_match.group(1))
            minute = int(compact_match.group(2))

    if hour is None:
        hour_end_idx = 0
        digit_match = re.match(r"^(1[0-2]|[1-9])(?=\D|$)", s)
        if digit_match:
            hour = int(digit_match.group(1))
            hour_end_idx = digit_match.end()
        else:
            best_match: Optional[Tuple[int, int, str]] = None
            for h_word in hour_tokens:
                if h_word.isdigit():
                    continue
                pos = s.find(h_word)
                if pos != -1:
                    candidate = (pos, -len(h_word), h_word)
                    if best_match is None or candidate < best_match:
                        best_match = candidate
            if best_match is not None:
                pos, _, h_word = best_match
                hour = int(hour_tokens[h_word])
                hour_end_idx = pos + len(h_word)

        minute_search_area = s[hour_end_idx:]
        min_digit_match = re.search(r"(?<!\d)(\d{1,2})(?!\d)", minute_search_area)
        if min_digit_match and 0 <= int(min_digit_match.group(1)) < 60:
            minute = int(min_digit_match.group(1))
        else:
            for m_word in sorted(minute_tokens.keys(), key=len, reverse=True):
                if m_word.isdigit():
                    continue
                if m_word in minute_search_area:
                    minute = int(minute_tokens[m_word])
                    break

    if hour is None:
        return None
    return hour, minute


def _contains_any_keyword(text: str, keywords: Any) -> bool:
    if isinstance(keywords, str):
        return keywords in text
    if isinstance(keywords, list):
        return any(k in text for k in keywords)
    return False


def detect_local_period(
    window_kn: str, config: Dict[str, Any]
) -> Tuple[Optional[str], bool, bool]:
    """Detect explicit period keyword, tomorrow flag, and rebroadcast marker in context."""
    kw = config.get("period_keywords", {})
    tomorrow_kw = kw.get("tomorrow", ["ನಾಳೆ"])
    morning_kw = kw.get("morning", ["ಬೆಳಗ್ಗೆ", "ಬೆಳಿಗ್ಗೆ", "ಬಳಿಗ್ಗೆ"])
    afternoon_kw = kw.get("afternoon", ["ಮಧ್ಯಾಹ್ನ", "ಮಧ್ಯಾಹ್ನು"])
    evening_kw = kw.get("evening", ["ಸಂಜೆ", "ಸಂಜಾರು"])
    night_kw = kw.get("night", ["ರಾತ್ರಿ", "ರಾತ್ರ"])
    rebroadcast_kw = ["ಹಾಗೂ", "ಮತ್ತೆ", "ಮರು ಪ್ರಸಾರ", "ಮರುಪ್ರಸಾರ"]

    has_tomorrow = _contains_any_keyword(window_kn, tomorrow_kw)
    is_rebroadcast = _contains_any_keyword(window_kn, rebroadcast_kw)

    if _contains_any_keyword(window_kn, morning_kw):
        return "Morning", has_tomorrow, is_rebroadcast
    if _contains_any_keyword(window_kn, afternoon_kw):
        return "Afternoon", has_tomorrow, is_rebroadcast
    if _contains_any_keyword(window_kn, evening_kw):
        return "Evening", has_tomorrow, is_rebroadcast
    if _contains_any_keyword(window_kn, night_kw):
        return "Night", has_tomorrow, is_rebroadcast
    return None, has_tomorrow, is_rebroadcast


def resolve_24h_time(
    hour_12: int,
    minute: int,
    explicit_period: Optional[str],
    last_main_minutes: int,
) -> Tuple[int, str, str]:
    """Resolve 12-hour or 24-hour (hour, minute) to (minutes_since_midnight, 'HH:MM', period_label)."""
    if hour_12 >= 13:
        hour_24 = hour_12
        if hour_24 < 16:
            period_label = "Afternoon"
        elif hour_24 < 20:
            period_label = "Evening"
        else:
            period_label = "Night"
        total_mins = hour_24 * 60 + minute
        return total_mins, f"{hour_24:02d}:{minute:02d}", period_label

    if explicit_period == "Morning":
        hour_24 = 12 if hour_12 == 12 else hour_12
        period_label = "Morning"
    elif explicit_period == "Afternoon":
        hour_24 = 12 if hour_12 == 12 else hour_12 + 12
        period_label = "Afternoon"
    elif explicit_period == "Evening":
        hour_24 = 12 if hour_12 == 12 else hour_12 + 12
        period_label = "Evening"
    elif explicit_period == "Night":
        if hour_12 == 12:
            hour_24 = 0
        elif 6 <= hour_12 <= 11:
            hour_24 = hour_12 + 12
        else:
            hour_24 = hour_12
        period_label = "Night"
    else:
        if last_main_minutes < 12 * 60:
            if hour_12 == 12:
                hour_24 = 12
            elif 6 <= hour_12 <= 11:
                if hour_12 * 60 + minute >= last_main_minutes - 60:
                    hour_24 = hour_12
                else:
                    hour_24 = hour_12 + 12
            else:
                hour_24 = hour_12 + 12
        else:
            if hour_12 == 12:
                hour_24 = 12
            else:
                hour_24 = hour_12 + 12

        if hour_24 < 12:
            period_label = "Morning"
        elif hour_24 < 16:
            period_label = "Afternoon"
        elif hour_24 < 20:
            period_label = "Evening"
        else:
            period_label = "Night"

    total_mins = hour_24 * 60 + minute
    return total_mins, f"{hour_24:02d}:{minute:02d}", period_label


def extract_segments(
    text: str,
    time_regex: re.Pattern[str],
    config: Dict[str, Any],
    initial_minutes: int = 5 * 60,
) -> List[Tuple[str, str, str, str]]:
    """Split continuous Kannada text around time expressions with 24-hour resolution."""
    clean_text = re.sub(r"\s+", " ", text).strip()
    matches = list(time_regex.finditer(clean_text))
    segments: List[Tuple[str, str, str, str]] = []

    min_chars = int(config.get("min_program_chars", 4))
    window_chars = int(config.get("context_window_chars", 35))
    last_main_minutes = initial_minutes

    logger.debug(
        "Normalized transcript length: %d chars; regex matches found: %d",
        len(clean_text),
        len(matches),
    )

    for idx, match in enumerate(matches):
        time_kn = match.group("time").strip()
        start_pos = match.start()
        end_pos = match.end()

        window_before = clean_text[max(0, start_pos - window_chars) : start_pos]
        explicit_period, has_tomorrow, is_rebroadcast = detect_local_period(window_before, config)

        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(clean_text)
        program_kn = clean_text[end_pos:next_start].strip(" ,.-")

        if len(program_kn) < min_chars:
            logger.debug(
                "Match #%d (%r at %d:%d): skipped (program_kn len %d < %d)",
                idx + 1,
                time_kn,
                start_pos,
                end_pos,
                len(program_kn),
                min_chars,
            )
            continue

        hm = parse_kannada_hm(time_kn, config)
        if hm is None:
            time_24h = time_kn
            period_label = explicit_period or "Morning"
        else:
            total_mins, time_24h, period_label = resolve_24h_time(
                hm[0], hm[1], explicit_period, last_main_minutes
            )
            if not is_rebroadcast:
                if explicit_period == "Morning":
                    last_main_minutes = total_mins
                elif explicit_period is not None and total_mins > last_main_minutes + 180:
                    pass
                else:
                    last_main_minutes = max(last_main_minutes, total_mins)

        if has_tomorrow:
            period_label = f"Tomorrow {period_label}"

        logger.debug(
            "Match #%d (%d:%d): %r -> [%s] %s | %r",
            idx + 1,
            start_pos,
            end_pos,
            time_kn,
            period_label,
            time_24h,
            program_kn[:50],
        )
        segments.append((period_label, time_24h, time_kn, program_kn))

    return segments


ENGLISH_TIME_RE = re.compile(
    r"(?<!\S)(?P<time>(?:(?:[01]\d|2[0-3])[0-5]\d|(?:[01]?\d|2[0-3]):[0-5]\d)"
    r"(?:\s*(?:AM|PM|am|pm|hours?|hrs?))?)(?=\s|$|[,.;:])"
)

# Spoken English hour/minute words emitted by the Stage 3 LLM translator when it
# spells out Kannada times (e.g., "at six o'clock ten minutes", "at six thirty-five
# minutes", "at eight thirty", "at ten o'clock").
_EN_HOUR_WORDS: Dict[str, int] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}
_EN_MIN_WORDS: Dict[str, int] = {
    "five": 5,
    "ten": 10,
    "fifteen": 15,
    "twenty": 20,
    "twenty-five": 25,
    "twenty five": 25,
    "thirty": 30,
    "thirty-five": 35,
    "thirty five": 35,
    "forty": 40,
    "forty-five": 45,
    "forty five": 45,
    "fifty": 50,
    "fifty-five": 55,
    "fifty five": 55,
}
_EN_HOUR_ALT = "|".join(sorted(_EN_HOUR_WORDS.keys(), key=len, reverse=True))
_EN_MIN_ALT = "|".join(sorted(_EN_MIN_WORDS.keys(), key=len, reverse=True))

# Combined numeric + spoken English time regex. Spoken forms require either
# "o'clock" or an explicit minute word (or AM/PM) so ordinary prose numbers like
# "one program" are never misread as timestamps.
ENGLISH_COMBINED_TIME_RE = re.compile(
    rf"(?:"
    rf"(?<!\S)(?P<num_time>(?:(?:[01]\d|2[0-3])[0-5]\d|(?:[01]?\d|2[0-3]):[0-5]\d)"
    rf"(?:\s*(?:AM|PM|am|pm|hours?|hrs?))?)(?=\s|$|[,.;:])"
    rf"|"
    rf"\b(?:at\s+)?(?P<sp_hour>{_EN_HOUR_ALT})"
    rf"(?:"
    rf"\s+o['’]clock(?:\s+(?:and\s+)?(?P<sp_min_oc>{_EN_MIN_ALT})(?:\s+minutes?)?)?"
    rf"|"
    rf"[\s-]+(?P<sp_min>{_EN_MIN_ALT})(?:\s+minutes?)?"
    rf"|"
    rf"\s*(?P<sp_ampm>AM|PM|am|pm)\b"
    rf")"
    rf"(?:\s*(?P<sp_tail_ampm>AM|PM|am|pm)\b)?"
    rf")",
    re.IGNORECASE,
)


def detect_english_period(window_en: str) -> Tuple[Optional[str], bool, bool]:
    """Detect explicit English period keyword, tomorrow flag, and rebroadcast marker."""
    w = window_en.lower()
    has_tomorrow = "tomorrow" in w
    is_rebroadcast = any(k in w for k in ("rebroadcast", "repeat", "re-broadcast"))
    if "morning" in w:
        return "Morning", has_tomorrow, is_rebroadcast
    if "afternoon" in w or "noon" in w:
        return "Afternoon", has_tomorrow, is_rebroadcast
    if "evening" in w:
        return "Evening", has_tomorrow, is_rebroadcast
    if "night" in w or "ratri" in w:
        return "Night", has_tomorrow, is_rebroadcast
    return None, has_tomorrow, is_rebroadcast


def detect_romanized_period(window_rom: str) -> Tuple[Optional[str], bool, bool]:
    """Detect Romanized Kannada period keywords (belagge/madhyahna/sanje/ratri/nale)."""
    w = window_rom.lower()
    has_tomorrow = any(k in w for k in ("nale", "naale", "tomorrow"))
    is_rebroadcast = any(k in w for k in ("maru prasara", "maruprasara", "punar", "repeat"))
    if any(k in w for k in ("belagge", "beligge", "belege", "belage", "morning")):
        return "Morning", has_tomorrow, is_rebroadcast
    if any(k in w for k in ("madhyahna", "madhyana", "afternoon")):
        return "Afternoon", has_tomorrow, is_rebroadcast
    if any(k in w for k in ("sanje", "sanja", "evening")):
        return "Evening", has_tomorrow, is_rebroadcast
    if any(k in w for k in ("ratri", "raatri", "night")):
        return "Night", has_tomorrow, is_rebroadcast
    return None, has_tomorrow, is_rebroadcast


def _parse_english_match(match: re.Match[str]) -> Optional[Tuple[int, int, str]]:
    """Extract (hour_raw, minute, ampm) from an ENGLISH_COMBINED_TIME_RE match."""
    num_time = match.group("num_time")
    if num_time:
        tm = re.match(
            r"^(\d{1,2}):?(\d{2})(?:\s*(AM|PM|am|pm|hours?|hrs?))?$",
            num_time.strip(),
            re.IGNORECASE,
        )
        if not tm:
            return None
        hour_raw = int(tm.group(1))
        minute = int(tm.group(2))
        suffix = (tm.group(3) or "").upper()
        ampm = suffix if suffix in ("AM", "PM") else ""
        return hour_raw, minute, ampm

    sp_hour = match.group("sp_hour")
    if sp_hour:
        hour_raw = _EN_HOUR_WORDS.get(sp_hour.lower(), 0)
        if not hour_raw:
            return None
        min_word = (match.group("sp_min_oc") or match.group("sp_min") or "").lower().strip()
        minute = _EN_MIN_WORDS.get(min_word, 0) if min_word else 0
        ampm = (match.group("sp_ampm") or match.group("sp_tail_ampm") or "").upper()
        return hour_raw, minute, ampm

    return None


def extract_english_segments(
    text: str,
    config: Dict[str, Any],
    initial_minutes: int = 5 * 60,
) -> List[Tuple[str, str, str, str]]:
    """Split English schedule transcript around numeric or spoken timestamps with 24h resolution."""
    clean_text = re.sub(r"\s+", " ", text).strip()
    matches = list(ENGLISH_COMBINED_TIME_RE.finditer(clean_text))
    segments: List[Tuple[str, str, str, str]] = []

    min_chars = int(config.get("min_program_chars", 4))
    window_chars = int(config.get("context_window_chars", 35))
    last_main_minutes = initial_minutes

    for idx, match in enumerate(matches):
        raw_time = match.group(0).strip()
        start_pos = match.start()
        end_pos = match.end()

        window_before = clean_text[max(0, start_pos - window_chars) : start_pos]
        explicit_period, has_tomorrow, is_rebroadcast = detect_english_period(window_before)

        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(clean_text)
        program_en = clean_text[end_pos:next_start].strip(" ,.-:")
        # Strip trailing preposition like ", at" left immediately before the next spoken timestamp.
        program_en = re.sub(r"(?:,\s*|\s+)(?:at|and\s+at)$", "", program_en, flags=re.IGNORECASE).strip(" ,.-:")

        if len(program_en) < min_chars:
            continue

        parsed = _parse_english_match(match)
        if parsed is None:
            continue
        hour_raw, minute, ampm = parsed

        if ampm:
            if ampm == "AM":
                hour_24 = 0 if hour_raw == 12 else hour_raw
            else:
                hour_24 = 12 if hour_raw == 12 else hour_raw + 12
            total_mins = hour_24 * 60 + minute
            time_24h = f"{hour_24:02d}:{minute:02d}"
            if hour_24 < 12:
                period_label = "Morning"
            elif hour_24 < 16:
                period_label = "Afternoon"
            elif hour_24 < 20:
                period_label = "Evening"
            else:
                period_label = "Night"
        elif hour_raw == 0 or hour_raw >= 13:
            hour_24 = hour_raw
            total_mins = hour_24 * 60 + minute
            time_24h = f"{hour_24:02d}:{minute:02d}"
            if hour_24 < 12:
                period_label = "Morning"
            elif hour_24 < 16:
                period_label = "Afternoon"
            elif hour_24 < 20:
                period_label = "Evening"
            else:
                period_label = "Night"
        else:
            total_mins, time_24h, period_label = resolve_24h_time(
                hour_raw, minute, explicit_period, last_main_minutes
            )

        if not is_rebroadcast:
            if explicit_period == "Morning":
                last_main_minutes = total_mins
            elif explicit_period is not None and total_mins > last_main_minutes + 180:
                pass
            else:
                last_main_minutes = max(last_main_minutes, total_mins)

        if has_tomorrow:
            period_label = f"Tomorrow {period_label}"

        segments.append((period_label, time_24h, raw_time, program_en))

    return segments


def extract_romanized_segments(
    text: str,
    config: Dict[str, Any],
    initial_minutes: int = 5 * 60,
) -> List[Tuple[str, str, str, str]]:
    """Split Romanized Kannada transcript around HHMM / HH:MM timestamps.

    Because Stage 4 Romanization is a deterministic transliteration of Stage 2
    ``*_clean_kannada.txt``, 4-digit 24h timestamps (``0610``, ``1205``, ``1830``)
    appear verbatim in the same positions as in the clean Kannada text.
    """
    clean_text = re.sub(r"\s+", " ", text).strip()
    matches = list(ENGLISH_TIME_RE.finditer(clean_text))
    segments: List[Tuple[str, str, str, str]] = []

    min_chars = int(config.get("min_program_chars", 4))
    window_chars = int(config.get("context_window_chars", 35))
    last_main_minutes = initial_minutes

    for idx, match in enumerate(matches):
        raw_time = match.group("time").strip()
        start_pos = match.start()
        end_pos = match.end()

        window_before = clean_text[max(0, start_pos - window_chars) : start_pos]
        explicit_period, has_tomorrow, is_rebroadcast = detect_romanized_period(window_before)

        next_start = matches[idx + 1].start() if idx + 1 < len(matches) else len(clean_text)
        program_rom = clean_text[end_pos:next_start].strip(" ,.-:")

        if len(program_rom) < min_chars:
            continue

        tm = re.match(r"^(\d{1,2}):?(\d{2})", raw_time)
        if not tm:
            continue
        hour_raw = int(tm.group(1))
        minute = int(tm.group(2))

        if hour_raw == 0 or hour_raw >= 13:
            hour_24 = hour_raw
            total_mins = hour_24 * 60 + minute
            time_24h = f"{hour_24:02d}:{minute:02d}"
            if hour_24 < 12:
                period_label = "Morning"
            elif hour_24 < 16:
                period_label = "Afternoon"
            elif hour_24 < 20:
                period_label = "Evening"
            else:
                period_label = "Night"
        else:
            total_mins, time_24h, period_label = resolve_24h_time(
                hour_raw, minute, explicit_period, last_main_minutes
            )

        if not is_rebroadcast:
            if explicit_period == "Morning":
                last_main_minutes = total_mins
            elif explicit_period is not None and total_mins > last_main_minutes + 180:
                pass
            else:
                last_main_minutes = max(last_main_minutes, total_mins)

        if has_tomorrow:
            period_label = f"Tomorrow {period_label}"

        segments.append((period_label, time_24h, raw_time, program_rom))

    return segments


def _time_hhmm_to_minutes(hhmm: str) -> Optional[int]:
    """Parse ``HH:MM`` into minutes since midnight, or ``None`` if invalid."""
    m = re.fullmatch(r"(\d{2}):(\d{2})", hhmm.strip())
    if not m:
        return None
    h, minute = int(m.group(1)), int(m.group(2))
    if 0 <= h <= 23 and 0 <= minute <= 59:
        return h * 60 + minute
    return None


def _find_matching_kn_key(
    sched_date: str,
    time_24h: str,
    file_kn_keys: List[Tuple[str, str]],
    already_filled: set[Tuple[str, str]],
    max_drift_min: int = 10,
) -> Optional[Tuple[str, str]]:
    """Find the best Kannada slot key in the same file for an English/Romanized segment.

    Matching priority:
      1. Exact ``(sched_date, time_24h)`` match.
      2. Exact ``+12h`` match (handles LLM 12h AM/PM drop like ``01:20`` -> ``13:20``
         or ``08:30`` -> ``20:30``).
      3. Nearest unfilled Kannada slot on the same date within ``±max_drift_min``
         minutes (handles small LLM rounding drift like ``15:35`` -> ``15:30`` or
         ``18:40`` -> ``18:50``), also checking ``+12h ± max_drift_min``.
    """
    exact_key = (sched_date, time_24h)
    if exact_key in file_kn_keys:
        return exact_key

    target_min = _time_hhmm_to_minutes(time_24h)
    if target_min is None:
        return None

    # Check exact +12h offset first (e.g. 01:20 -> 13:20, 08:00 -> 20:00).
    if target_min < 12 * 60:
        pm_min = target_min + 12 * 60
        pm_key = (sched_date, f"{pm_min // 60:02d}:{pm_min % 60:02d}")
        if pm_key in file_kn_keys:
            return pm_key

    # Fall back to nearest unfilled Kannada slot on the same date within ±max_drift_min.
    best_key: Optional[Tuple[str, str]] = None
    best_diff = max_drift_min + 1
    candidate_mins = [target_min]
    if target_min < 12 * 60:
        candidate_mins.append(target_min + 12 * 60)

    for k_date, k_time in file_kn_keys:
        if k_date != sched_date or (k_date, k_time) in already_filled:
            continue
        k_min = _time_hhmm_to_minutes(k_time)
        if k_min is None:
            continue
        for cand in candidate_mins:
            diff = abs(k_min - cand)
            if diff <= max_drift_min and diff < best_diff:
                best_diff = diff
                best_key = (k_date, k_time)

    return best_key


_IGNORED_LOG_FILES: set[str] = {
    "pipeline_timing.txt",
    "pipeline_4stage_timing.txt",
    "pipeline_daily_merged_timing.txt",
    "transcription_timing_debug.txt",
    "clean_translate_timing.txt",
}


def group_transcript_files(
    input_files: List[Path],
    *,
    allow_raw_single: bool = False,
) -> List[Tuple[Optional[Path], Optional[Path], Optional[Path]]]:
    """Group clean Kannada, English, and Romanized transcript files by stem.

    Returns ``(kn_clean_path, en_path, rom_path)`` triples. Explicitly ignores
    raw Stage 1 transcripts (``*_vaani_medium_kannada.txt`` etc.), raw
    ``*_combined_kannada.txt``, and timing logs so schedules are extracted ONLY
    from refined Stage 2/3/4 outputs. Supports both per-bulletin and
    ``_combined_*`` daily-merged files.

    When ``allow_raw_single`` is True and a single explicitly-provided file does
    not carry one of the refined suffixes, it is treated as a Kannada transcript
    so single-file CLI invocations (``-i ./transcript.txt``) still work.
    """
    groups: Dict[Tuple[Path, str], Dict[str, Path]] = {}
    order: List[Tuple[Path, str]] = []

    for p in input_files:
        if p.name in _IGNORED_LOG_FILES:
            continue
        stem = p.stem
        if stem.endswith("_combined_kannada"):
            continue
        if stem.endswith("_combined_clean_kannada"):
            base = stem[: -len("_clean_kannada")]
            role = "kn_clean"
        elif stem.endswith("_clean_kannada"):
            base = stem[: -len("_clean_kannada")]
            role = "kn_clean"
        elif stem.endswith("_english"):
            base = stem[: -len("_english")]
            role = "en"
        elif stem.endswith("_romanized"):
            base = stem[: -len("_romanized")]
            role = "rom"
        else:
            # Skip raw Stage 1 transcripts; only clean Kannada, English, and Romanized are used.
            continue

        gkey = (p.parent, base)
        if gkey not in groups:
            groups[gkey] = {}
            order.append(gkey)
        groups[gkey][role] = p

    triples: List[Tuple[Optional[Path], Optional[Path], Optional[Path]]] = []
    for gkey in order:
        g = groups[gkey]
        kn_path = g.get("kn_clean")
        en_path = g.get("en")
        rom_path = g.get("rom")
        if kn_path or en_path:
            triples.append((kn_path, en_path, rom_path))

    if not triples and allow_raw_single and len(input_files) == 1:
        only = input_files[0]
        if only.name not in _IGNORED_LOG_FILES:
            triples.append((only, None, None))
    return triples


def summarize_transcript_files(input_files: List[Path]) -> str:
    """Return a concise breakdown of clean_kannada, english, romanized, and ignored raw files."""
    clean_kn = 0
    en_count = 0
    rom_count = 0
    ignored_raw = 0

    for p in input_files:
        if p.name in _IGNORED_LOG_FILES:
            continue
        stem = p.stem
        if stem.endswith("_combined_clean_kannada") or stem.endswith("_clean_kannada"):
            clean_kn += 1
        elif stem.endswith("_english"):
            en_count += 1
        elif stem.endswith("_romanized"):
            rom_count += 1
        else:
            ignored_raw += 1

    parts: List[str] = []
    if clean_kn:
        parts.append(f"{clean_kn} clean_kannada")
    if en_count:
        parts.append(f"{en_count} english")
    if rom_count:
        parts.append(f"{rom_count} romanized")
    if ignored_raw:
        parts.append(f"{ignored_raw} raw [ignored]")
    return ", ".join(parts) if parts else "0 files"


def load_existing_translations(json_path: Path) -> Dict[str, str]:
    """Load already-translated entries from output_json (grouped or flat)."""
    if not json_path.exists():
        logger.debug("No existing checkpoint file at %s", json_path)
        return {}
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
        cached: Dict[str, str] = {}

        if isinstance(data, dict) and isinstance(data.get("days"), dict):
            for day_obj in data["days"].values():
                if not isinstance(day_obj, dict):
                    continue
                for slot in day_obj.get("slots", []):
                    if not isinstance(slot, dict):
                        continue
                    prog = slot.get("program", {})
                    if isinstance(prog, dict):
                        kn = prog.get("kn", "")
                        en = prog.get("en", "")
                        if kn and en and en != kn:
                            cached[kn] = en
        elif isinstance(data, list):
            for item in data:
                if not isinstance(item, dict):
                    continue
                kn = item.get("program_kn", "")
                en = item.get("program_en", "")
                if kn and en and en != kn:
                    cached[kn] = en

        logger.debug("Loaded %d cached translations from %s", len(cached), json_path)
        return cached
    except Exception as exc:
        logger.warning("Failed to read existing checkpoint %s: %s", json_path, exc)
        return {}


def build_station_metadata(station_id: str, config: Dict[str, Any]) -> Dict[str, str]:
    """Build station metadata from config['stations'], with readable folder fallback."""
    stations_cfg = config.get("stations", {})
    meta = stations_cfg.get(station_id, {}) if isinstance(stations_cfg, dict) else {}
    fallback_name = station_id.replace("_", " ").strip()
    return {
        "id": station_id,
        "name": str(meta.get("name") or fallback_name),
        "frequency": str(meta.get("frequency") or ""),
        "city": str(meta.get("city") or ""),
    }


def _slots_to_days_dict(slots: List[ScheduleSlot]) -> Dict[str, Dict[str, Any]]:
    days: Dict[str, Dict[str, Any]] = {}
    for s in slots:
        date_key = s.schedule_date or "UnknownDate"
        if date_key not in days:
            days[date_key] = {"slots": []}
        days[date_key]["slots"].append(
            {
                "time": s.time_24h_guess,
                "period": s.period_hint,
                "time_kn": s.time_kn,
                "program": {
                    "kn": s.program_kn,
                    "en": s.program_en,
                    "rom": s.program_rom,
                },
                "sources": s.source_files,
                "has_conflict": s.has_conflict,
                "conflicts": s.conflicts,
                "archived": s.archived,
                "archive_coverage": s.archive_coverage,
                "archive_files": s.archive_files,
            }
        )
    return days


def _parse_hhmm_to_sec(hhmm: str) -> Optional[float]:
    m = re.fullmatch(r"(\d{2}):(\d{2})", hhmm.strip())
    if not m:
        return None
    h, minute = int(m.group(1)), int(m.group(2))
    if 0 <= h <= 23 and 0 <= minute <= 59:
        return float(h * 3600 + minute * 60)
    return None


def _fmt_sec_hhmm(sec: float) -> str:
    total_min = int(round(sec)) // 60
    h = (total_min // 60) % 24
    m = total_min % 60
    return f"{h:02d}:{m:02d}"


def _merged_overlap_sec(intervals: List[Tuple[float, float]]) -> float:
    if not intervals:
        return 0.0
    sorted_iv = sorted(intervals)
    cur_s, cur_e = sorted_iv[0]
    total = 0.0
    for s, e in sorted_iv[1:]:
        if s <= cur_e:
            cur_e = max(cur_e, e)
        else:
            total += max(0.0, cur_e - cur_s)
            cur_s, cur_e = s, e
    total += max(0.0, cur_e - cur_s)
    return total


def index_archive_chunks(
    archive_dir: Path,
    station_ids: set[str],
    target_dates: Optional[set[date]] = None,
    progress_callback: Optional[Callable[[int, int, str, int], None]] = None,
) -> Dict[Tuple[str, str], List[Any]]:
    """Scan archive_dir using taranga.scanner and index SourceChunks by (station, YYYY-MM-DD)."""
    from .scanner import scan_station_archive

    output_root = archive_dir / "organized"
    chunks_by_day_station, _, _, _ = scan_station_archive(
        archive_root=archive_dir,
        scheduled_stations=station_ids,
        output_root=output_root,
        target_dates=target_dates,
        progress_callback=progress_callback,
    )
    by_station_date: Dict[Tuple[str, str], List[Any]] = defaultdict(list)
    for (_, station), chunks in chunks_by_day_station.items():
        for chunk in chunks:
            by_station_date[(station, chunk.recording_date.isoformat())].append(chunk)
    for key in by_station_date:
        by_station_date[key].sort(key=lambda c: c.start_sec)
    return by_station_date


def attach_archive_presence(
    slots: List[ScheduleSlot],
    station_id: str,
    chunks_by_station_date: Dict[Tuple[str, str], List[Any]],
    archive_dir: Path,
) -> None:
    """Annotate each ScheduleSlot with overlapping archive MP3 files and coverage."""
    by_date: Dict[str, List[ScheduleSlot]] = defaultdict(list)
    for s in slots:
        if s.schedule_date:
            by_date[s.schedule_date].append(s)

    for date_str, day_slots in by_date.items():
        day_chunks = chunks_by_station_date.get((station_id, date_str), [])
        if not day_chunks:
            continue

        day_slots.sort(key=lambda s: s.time_24h_guess)
        start_secs = [_parse_hhmm_to_sec(s.time_24h_guess) for s in day_slots]

        for idx, slot in enumerate(day_slots):
            s_start = start_secs[idx]
            if s_start is None:
                continue

            # Slot ends at the next strictly greater program start time, or +1h for the last slot.
            s_end: Optional[float] = None
            for nxt in start_secs[idx + 1 :]:
                if nxt is not None and nxt > s_start:
                    s_end = nxt
                    break
            if s_end is None:
                s_end = min(s_start + 3600.0, 24.0 * 3600.0)

            matched_files: List[Dict[str, Any]] = []
            overlap_intervals: List[Tuple[float, float]] = []
            for chunk in day_chunks:
                if chunk.start_sec < s_end and chunk.end_sec > s_start:
                    ov_s = max(chunk.start_sec, s_start)
                    ov_e = min(chunk.end_sec, s_end)
                    if ov_e > ov_s:
                        overlap_intervals.append((ov_s, ov_e))
                    try:
                        rel_path = str(chunk.path.relative_to(archive_dir))
                    except ValueError:
                        rel_path = str(chunk.path)
                    matched_files.append(
                        {
                            "file": chunk.path.name,
                            "path": rel_path,
                            "start": _fmt_sec_hhmm(chunk.start_sec),
                            "end": _fmt_sec_hhmm(chunk.end_sec),
                            "duration_sec": round(chunk.duration_sec, 1),
                        }
                    )

            if matched_files:
                slot_dur = max(1.0, s_end - s_start)
                covered_sec = _merged_overlap_sec(overlap_intervals)
                slot.archived = True
                slot.archive_coverage = "full" if covered_sec >= 0.9 * slot_dur else "partial"
                slot.archive_files = matched_files


def _normalize_for_compare(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _is_stub_connector(text: str) -> bool:
    """Return True for short connector-only snippets like 'ಹಾಗೂ ಸಂಜೆ'."""
    tokens = set(re.sub(r"[^\w\s]", "", text).split())
    stub_words = {
        "ಹಾಗೂ",
        "ಮತ್ತೆ",
        "ಮತ್ತು",
        "ಸಂಜೆ",
        "ರಾತ್ರಿ",
        "ರಾತ್ರ",
        "ಮಧ್ಯಾಹ್ನ",
        "ಬೆಳಗ್ಗೆ",
        "ಬೆಳಿಗ್ಗೆ",
        "ಬಳಿಗ್ಗೆ",
        "ನಾಳೆ",
        "ಇನ್ನು",
        "ನಿಮಿಷ",
        "ನಿಮಷಾ",
    }
    return bool(tokens) and tokens.issubset(stub_words)


def _fuzzy_title_similar(a: str, b: str) -> bool:
    """Return True if two normalized program titles belong to the same recurring slot.

    Uses exact prefix matching first (O(1)) and SequenceMatcher's O(1) length-based
    real_quick_ratio() bound before full ratio() so clustering stays fast across
    365+ days of schedules without extra per-call dict allocation overhead.
    """
    a20, b20 = a[:20], b[:20]
    if a20 == b20:
        return True
    a45, b45 = a[:45], b[:45]
    sm45 = SequenceMatcher(None, a45, b45)
    if sm45.real_quick_ratio() >= 0.55 and sm45.ratio() >= 0.55:
        return True
    sm20 = SequenceMatcher(None, a20, b20)
    return sm20.real_quick_ratio() >= 0.70 and sm20.ratio() >= 0.70


def detect_regular_programs(slots: List[ScheduleSlot]) -> List[Dict[str, Any]]:
    """Group slots by 24h time across days to find recurring programs."""
    by_time: Dict[str, List[Tuple[str, str, str, str]]] = defaultdict(list)
    all_days = {s.schedule_date for s in slots if s.schedule_date}
    min_days = 3 if len(all_days) >= 6 else 2

    for s in slots:
        kn = _normalize_for_compare(s.program_kn)
        en = _normalize_for_compare(s.program_en)
        rom = _normalize_for_compare(s.program_rom)
        primary = kn or en
        if not s.schedule_date or len(primary) < 4 or _is_stub_connector(primary):
            continue
        by_time[s.time_24h_guess].append((s.schedule_date, kn, en, rom))

    regular: List[Dict[str, Any]] = []
    for time_str in sorted(by_time.keys()):
        items = by_time[time_str]
        if len(items) < min_days:
            continue

        clusters: List[List[Tuple[str, str, str, str]]] = []
        # Map exact 20-char prefix -> cluster index for O(1) placement of identical daily titles.
        prefix_to_cluster: Dict[str, int] = {}
        for day_str, kn, en, rom in items:
            cmp_text = kn or en
            prefix20 = cmp_text[:20]
            exact_idx = prefix_to_cluster.get(prefix20)
            if exact_idx is not None:
                clusters[exact_idx].append((day_str, kn, en, rom))
                continue

            placed = False
            for idx_c, cluster in enumerate(clusters):
                rep = cluster[0][1] or cluster[0][2]
                if _fuzzy_title_similar(cmp_text, rep):
                    cluster.append((day_str, kn, en, rom))
                    prefix_to_cluster.setdefault(prefix20, idx_c)
                    placed = True
                    break
            if not placed:
                prefix_to_cluster[prefix20] = len(clusters)
                clusters.append([(day_str, kn, en, rom)])

        best_cluster = max(clusters, key=len)
        unique_days = sorted({day_str for day_str, _, _, _ in best_cluster})
        if len(unique_days) < min_days:
            continue

        by_date_kn: Dict[str, str] = {}
        by_date_en: Dict[str, str] = {}
        by_date_rom: Dict[str, str] = {}
        for day_str, kn, en, rom in best_cluster:
            if day_str not in by_date_kn or len(kn) > len(by_date_kn[day_str]):
                by_date_kn[day_str] = kn
            if day_str not in by_date_en or len(en) > len(by_date_en[day_str]):
                by_date_en[day_str] = en
            if day_str not in by_date_rom or len(rom) > len(by_date_rom[day_str]):
                by_date_rom[day_str] = rom

        day_entries = [
            {
                "date": d,
                "program_kn": by_date_kn.get(d, ""),
                "program_en": by_date_en.get(d, ""),
                "program_rom": by_date_rom.get(d, ""),
            }
            for d in unique_days
        ]

        kn_texts = sorted((kn for _, kn, _, _ in best_cluster if kn), key=len)
        en_texts = sorted((en for _, _, en, _ in best_cluster if en), key=len)
        rom_texts = sorted((rom for _, _, _, rom in best_cluster if rom), key=len)
        rep_kn = kn_texts[len(kn_texts) // 2] if kn_texts else ""
        rep_en = en_texts[len(en_texts) // 2] if en_texts else ""
        rep_rom = rom_texts[len(rom_texts) // 2] if rom_texts else ""
        regular.append(
            {
                "time": time_str,
                "days_count": len(unique_days),
                "dates": unique_days,
                "day_entries": day_entries,
                "program": {
                    "kn": rep_kn,
                    "en": rep_en,
                    "rom": rep_rom,
                },
            }
        )

    return regular


def save_json(
    slots: List[ScheduleSlot],
    json_path: Path,
    files_processed: int = 1,
    station_meta: Optional[Dict[str, str]] = None,
) -> None:
    """Write integrated schedule in grouped-by-date JSON format."""
    days = _slots_to_days_dict(slots)
    regular_programs = detect_regular_programs(slots)
    payload: Dict[str, Any] = {}
    if station_meta is not None:
        payload["station"] = station_meta
    payload.update(
        {
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "files_processed": files_processed,
            "total_slots": len(slots),
            "conflict_count": sum(1 for s in slots if s.has_conflict),
            "regular_programs": regular_programs,
            "days": days,
        }
    )
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def save_stations_index(
    stations_summary: List[Dict[str, Any]],
    index_path: Path,
    *,
    merge_existing: bool = False,
) -> None:
    """Write the stations manifest JSON used by the web UI."""
    final_stations = stations_summary
    if merge_existing and index_path.exists():
        try:
            existing_data = json.loads(index_path.read_text(encoding="utf-8"))
            existing_list = existing_data.get("stations", [])
            if isinstance(existing_list, list):
                by_id: Dict[str, Dict[str, Any]] = {
                    str(item["id"]): item
                    for item in existing_list
                    if isinstance(item, dict) and item.get("id")
                }
                for item in stations_summary:
                    if item.get("id"):
                        by_id[str(item["id"])] = item
                final_stations = [by_id[k] for k in sorted(by_id)]
        except (OSError, json.JSONDecodeError):
            pass

    payload = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "stations": final_stations,
    }
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def parse_broadcast_datetime_from_filename(path: Path) -> Tuple[Optional[date], str]:
    """Extract broadcast (date, HH:MM:SS) from filenames like DDMMYY_HHMMSS_, DDMMYY_HHMM_, or DDMMYY_combined_."""
    match = FILENAME_DT_PATTERN.search(path.stem)
    if match:
        dd, mm, yy, hh, minute, sec = match.groups()
        try:
            b_date = datetime.strptime(f"{dd}{mm}{yy}", "%d%m%y").date()
            hour_int = int(hh)
            min_int = int(minute)
            sec_int = int(sec) if sec is not None else 0
            if not (0 <= hour_int <= 23 and 0 <= min_int <= 59 and 0 <= sec_int <= 59):
                return None, ""
            return b_date, f"{hour_int:02d}:{min_int:02d}:{sec_int:02d}"
        except ValueError:
            return None, ""

    # Fallback for daily-merged transcripts like 041226_combined_clean_kannada.txt
    # that encode only DDMMYY without a bulletin HHMM timestamp.
    date_match = FILENAME_DATE_ONLY_PATTERN.search(path.stem)
    if date_match:
        dd, mm, yy = date_match.groups()
        try:
            b_date = datetime.strptime(f"{dd}{mm}{yy}", "%d%m%y").date()
            return b_date, ""
        except ValueError:
            return None, ""

    return None, ""


def resolve_schedule_date(broadcast_date: Optional[date], period_hint: str) -> str:
    """Compute ISO schedule date (YYYY-MM-DD), advancing +1 day for 'Tomorrow' hints."""
    if broadcast_date is None:
        return ""
    if "tomorrow" in period_hint.lower():
        return (broadcast_date + timedelta(days=1)).isoformat()
    return broadcast_date.isoformat()


def collect_input_files(input_path: Path) -> List[Path]:
    """Collect a single .txt file or recursively collect .txt files in a directory sorted chronologically."""
    if input_path.is_file():
        return [input_path]
    if input_path.is_dir():

        def sort_key(p: Path) -> Tuple[str, str, str]:
            b_date, b_time = parse_broadcast_datetime_from_filename(p)
            # Sort daily-merged _combined_* files after same-day individual bulletins.
            effective_time = b_time if b_time else ("23:59:59" if "_combined" in p.stem else "")
            return (b_date.isoformat() if b_date else "9999-99-99", effective_time, p.name)

        return sorted(
            (
                p
                for p in input_path.rglob("*")
                if p.is_file()
                and p.suffix.lower() == ".txt"
                and not any(
                    part.startswith(".") or part.startswith("_")
                    for part in p.relative_to(input_path).parts
                )
            ),
            key=sort_key,
        )
    return []


@dataclass(frozen=True)
class StationCacheStatus:
    """Per-station incremental cache inspection result shared by extract-schedule and status."""

    total_tracked: int
    cached: int
    new: int
    modified: int
    deleted: int
    config_stale: bool
    output_missing: bool
    cache_exists: bool

    @property
    def pending(self) -> int:
        return self.new + self.modified + self.deleted

    @property
    def is_up_to_date(self) -> bool:
        return (
            self.cache_exists
            and not self.config_stale
            and not self.output_missing
            and self.new == 0
            and self.modified == 0
            and self.deleted == 0
        )

    def format_summary(self) -> str:
        """Return a concise human-readable cache status line for CLI output."""
        if self.total_tracked == 0:
            return "0 active transcript(s)"
        if not self.cache_exists:
            return f"not cached yet ({self.total_tracked} pending)"
        if self.config_stale:
            return f"stale config ({self.total_tracked} pending)"
        if self.is_up_to_date:
            return f"up to date ({self.cached} cached)"
        parts: List[str] = [f"{self.cached} cached"]
        if self.new:
            parts.append(f"{self.new} new")
        if self.modified:
            parts.append(f"{self.modified} modified")
        if self.deleted:
            parts.append(f"{self.deleted} deleted")
        if self.output_missing:
            parts.append("output JSON missing")
        return ", ".join(parts)


def compute_extractor_config_hash(config: Dict[str, Any]) -> str:
    """Return a deterministic short SHA-256 hash of parser-affecting schedule_extractor config."""
    subset = {k: config.get(k) for k in _CACHE_CONFIG_KEYS}
    encoded = json.dumps(subset, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()[:16]


def load_extract_cache(cache_path: Path) -> Tuple[Dict[str, Any], bool]:
    """Load .extract_cache.json if present and valid; returns (cache_dict, file_existed_and_valid)."""
    empty: Dict[str, Any] = {
        "schema_version": EXTRACT_CACHE_SCHEMA_VERSION,
        "config_hash": "",
        "stations": {},
    }
    if not cache_path.is_file():
        return empty, False
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if (
            not isinstance(data, dict)
            or data.get("schema_version") != EXTRACT_CACHE_SCHEMA_VERSION
            or not isinstance(data.get("stations"), dict)
        ):
            return empty, False
        return data, True
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("Ignoring unreadable extract cache %s: %s", cache_path, exc)
        return empty, False


def save_extract_cache(cache_path: Path, cache_data: Dict[str, Any]) -> None:
    """Atomically write .extract_cache.json to disk via a temporary file and os.replace."""
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = cache_path.with_name(f"{cache_path.name}.tmp.{os.getpid()}")
    tmp_path.write_text(
        json.dumps(cache_data, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    os.replace(tmp_path, cache_path)


def _file_cache_key(path: Path, base_dir: Optional[Path]) -> str:
    if base_dir is not None:
        try:
            return path.relative_to(base_dir).as_posix()
        except ValueError:
            pass
    return path.name


def _file_fingerprint(path: Path) -> Tuple[int, int]:
    st = path.stat()
    return int(st.st_size), int(st.st_mtime_ns)


def _tracked_files_for_station(input_files: List[Path]) -> List[Tuple[Path, str]]:
    """Return active (path, role) pairs participating in schedule extraction."""
    tracked: List[Tuple[Path, str]] = []
    for kn_path, en_path, rom_path in group_transcript_files(input_files):
        if kn_path is not None:
            tracked.append((kn_path, "kn_clean"))
        if en_path is not None:
            tracked.append((en_path, "en"))
        if rom_path is not None and kn_path is not None:
            tracked.append((rom_path, "rom"))
    return tracked


def inspect_station_cache(
    station_id: str,
    station_dir: Path,
    input_files: List[Path],
    cache_data: Dict[str, Any],
    config_hash: str,
    station_json_path: Path,
    *,
    cache_exists: bool = True,
) -> StationCacheStatus:
    """Compare a station's active transcript files against .extract_cache.json without parsing."""
    tracked = _tracked_files_for_station(input_files)
    total = len(tracked)
    output_missing = not station_json_path.is_file()

    if not cache_exists:
        return StationCacheStatus(
            total_tracked=total,
            cached=0,
            new=total,
            modified=0,
            deleted=0,
            config_stale=False,
            output_missing=output_missing,
            cache_exists=False,
        )

    config_stale = cache_data.get("config_hash") != config_hash
    if config_stale:
        return StationCacheStatus(
            total_tracked=total,
            cached=0,
            new=total,
            modified=0,
            deleted=0,
            config_stale=True,
            output_missing=output_missing,
            cache_exists=True,
        )

    st_entry = cache_data.get("stations", {}).get(station_id)
    cached_files: Dict[str, Any] = (
        st_entry.get("files", {}) if isinstance(st_entry, dict) and isinstance(st_entry.get("files"), dict) else {}
    )

    cached_count = 0
    new_count = 0
    modified_count = 0
    seen_keys: set[str] = set()

    for path, role in tracked:
        key = _file_cache_key(path, station_dir)
        seen_keys.add(key)
        entry = cached_files.get(key)
        if not isinstance(entry, dict):
            new_count += 1
            continue
        try:
            size, mtime_ns = _file_fingerprint(path)
        except OSError:
            modified_count += 1
            continue
        if (
            entry.get("size") == size
            and entry.get("mtime_ns") == mtime_ns
            and entry.get("role") == role
        ):
            cached_count += 1
        else:
            modified_count += 1

    deleted_count = sum(1 for k in cached_files if k not in seen_keys)

    return StationCacheStatus(
        total_tracked=total,
        cached=cached_count,
        new=new_count,
        modified=modified_count,
        deleted=deleted_count,
        config_stale=False,
        output_missing=output_missing,
        cache_exists=True,
    )


def _load_station_summary_from_json(
    station_id: str,
    station_meta: Dict[str, str],
    station_json_path: Path,
) -> Optional[Dict[str, Any]]:
    """Build a stations.json manifest entry from an existing per-station JSON file."""
    if not station_json_path.is_file():
        return None
    try:
        data = json.loads(station_json_path.read_text(encoding="utf-8"))
        days = data.get("days", {})
        if not isinstance(days, dict):
            return None
        total_slots = 0
        archived_slots = 0
        for day_obj in days.values():
            if not isinstance(day_obj, dict):
                continue
            slots = day_obj.get("slots", [])
            if isinstance(slots, list):
                total_slots += len(slots)
                archived_slots += sum(
                    1 for s in slots if isinstance(s, dict) and s.get("archived")
                )
        return {
            **station_meta,
            "file": f"data/{station_id}.json",
            "days_count": len(days),
            "total_slots": total_slots,
            "archived_slots": archived_slots,
        }
    except (OSError, json.JSONDecodeError):
        return None


def _load_existing_archive_presence(
    station_json_path: Path,
) -> Tuple[Dict[Tuple[str, str], Tuple[bool, str, List[Dict[str, Any]]]], set[str]]:
    """Load existing per-slot archive metadata and date keys from <station>.json.

    Used during incremental updates so untouched historical dates reuse their
    already-scanned MP3 archive coverage instead of re-scanning all past folders
    in fm_archive. Pass ``--recheck-archive`` or ``--force`` to scan every date.
    """
    presence: Dict[Tuple[str, str], Tuple[bool, str, List[Dict[str, Any]]]] = {}
    existing_dates: set[str] = set()
    if not station_json_path.is_file():
        return presence, existing_dates
    try:
        data = json.loads(station_json_path.read_text(encoding="utf-8"))
        days = data.get("days", {})
        if not isinstance(days, dict):
            return presence, existing_dates
        for date_str, day_obj in days.items():
            if not isinstance(day_obj, dict):
                continue
            existing_dates.add(str(date_str))
            for slot in day_obj.get("slots", []):
                if not isinstance(slot, dict):
                    continue
                t = str(slot.get("time", ""))
                if not t:
                    continue
                presence[(str(date_str), t)] = (
                    bool(slot.get("archived", False)),
                    str(slot.get("archive_coverage", "missing")),
                    list(slot.get("archive_files") or []),
                )
    except (OSError, json.JSONDecodeError):
        return {}, set()
    return presence, existing_dates


def _clean_english_fallback_line(raw_line: str) -> str:
    """Normalize a single English transcript line and strip any leading time prefix."""
    cand_en = _normalize_for_compare(raw_line)
    cand_en = ENGLISH_COMBINED_TIME_RE.sub("", cand_en, count=1).strip(" ,.-:")
    cand_en = re.sub(r"^at\s+", "", cand_en, flags=re.IGNORECASE).strip(" ,.-:")
    return cand_en


def _parse_transcript_file_to_entry(
    role: str,
    path: Path,
    initial_minutes: int,
    time_regex: re.Pattern[str],
    config: Dict[str, Any],
) -> Dict[str, Any]:
    """Read and parse a single transcript .txt file into a cache-ready entry dict.

    Designed to be pure and thread-safe so uncached files can be parsed in parallel
    with ThreadPoolExecutor before deterministic chronological merging.
    """
    fp = _file_fingerprint(path)
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    line_count = len(lines)

    if role == "kn_clean":
        norm_kn_lines = [_normalize_for_compare(ln) for ln in lines]
        raw_segments = extract_segments(
            text, time_regex, config, initial_minutes=initial_minutes
        )
        parsed_kn: List[List[Any]] = []
        search_line_start = 0
        for period_hint, time_24h, time_kn, program_kn in raw_segments:
            line_idx: Optional[int] = None
            probe = _normalize_for_compare(program_kn)[:24]
            if probe:
                for li in range(search_line_start, len(norm_kn_lines)):
                    if probe in norm_kn_lines[li]:
                        line_idx = li
                        search_line_start = li
                        break
            parsed_kn.append([period_hint, time_24h, time_kn, program_kn, line_idx])
        return {
            "size": fp[0],
            "mtime_ns": fp[1],
            "role": "kn_clean",
            "line_count": line_count,
            "segments": parsed_kn,
        }

    if role == "en":
        en_segments = [
            list(seg)
            for seg in extract_english_segments(
                text, config, initial_minutes=initial_minutes
            )
        ]
        en_fallback_lines = [_clean_english_fallback_line(ln) for ln in lines]
        return {
            "size": fp[0],
            "mtime_ns": fp[1],
            "role": "en",
            "line_count": line_count,
            "segments": en_segments,
            "lines": en_fallback_lines,
        }

    rom_segments = [
        list(seg)
        for seg in extract_romanized_segments(
            text, config, initial_minutes=initial_minutes
        )
    ]
    rom_fallback_lines = [_normalize_for_compare(ln) for ln in lines]
    return {
        "size": fp[0],
        "mtime_ns": fp[1],
        "role": "rom",
        "line_count": line_count,
        "segments": rom_segments,
        "lines": rom_fallback_lines,
    }


def _lookup_valid_cache_entry(
    file_cache: Optional[Dict[str, Any]],
    cache_key: str,
    path: Path,
    role: str,
) -> Optional[Dict[str, Any]]:
    """Return cached entry if (size, mtime_ns, role) still match on disk, else None."""
    if file_cache is None:
        return None
    cand = file_cache.get(cache_key)
    if not isinstance(cand, dict) or cand.get("role") != role:
        return None
    if not isinstance(cand.get("segments"), list):
        return None
    if role in ("en", "rom") and not isinstance(cand.get("lines"), list):
        return None
    try:
        fp = _file_fingerprint(path)
    except OSError:
        return None
    if cand.get("size") == fp[0] and cand.get("mtime_ns") == fp[1]:
        return cand
    return None


def build_integrated_schedule(
    input_files: List[Path],
    time_regex: re.Pattern[str],
    config: Dict[str, Any],
    translate_enabled: bool = False,
    output_json_path: Optional[Path] = None,
    *,
    file_cache: Optional[Dict[str, Any]] = None,
    cache_base_dir: Optional[Path] = None,
    allow_raw_single: bool = False,
    changed_dates_out: Optional[set[str]] = None,
    max_workers: Optional[int] = None,
) -> List[ScheduleSlot]:
    """Build a deduplicated, conflict-aware integrated schedule across one or more files.

    When ``file_cache`` is provided (a mutable dict mapping relative file path to
    cached per-file parsed segments + line counts), unchanged files reuse their
    cached segments without reading or re-parsing from disk, while new/modified
    files are parsed in parallel (ThreadPoolExecutor) and stored back into
    ``file_cache`` (with deleted files pruned). Cross-file merging and conflict
    resolution still run deterministically in chronological order across all
    groups so evening ``Tomorrow`` bulletins stay accurate.
    """
    if translate_enabled:
        logger.warning("Google Translation is currently disabled; building timestamp-only slots.")

    json_path = output_json_path or Path(config.get("output_json", "radio_schedule.json"))
    existing_en = load_existing_translations(json_path)

    triples = group_transcript_files(input_files, allow_raw_single=allow_raw_single)
    resolved_entries: Dict[str, Dict[str, Any]] = {}
    parse_jobs: List[Tuple[str, str, Path, int]] = []
    freshly_parsed_keys: set[str] = set()

    # Pass 1: Identify cache hits vs uncached files across all broadcast groups.
    triple_meta: List[Tuple[Optional[Path], Optional[Path], Optional[Path], Optional[date], str, str, Tuple[str, str], int]] = []
    for kn_path, en_path, rom_path in triples:
        ref_path = kn_path or en_path
        assert ref_path is not None
        b_date, b_time = parse_broadcast_datetime_from_filename(ref_path)
        b_date_str = b_date.isoformat() if b_date else ""
        # Give daily-merged _combined_* files higher same-day tie-break priority than
        # individual per-bulletin transcripts, while keeping initial_minutes at 05:00.
        effective_b_time = b_time if b_time else ("23:59:59" if "_combined" in ref_path.stem else "")
        b_ts = (b_date_str, effective_b_time)

        initial_minutes = 5 * 60
        if b_time:
            try:
                b_hour = int(b_time.split(":")[0])
                initial_minutes = max(0, (b_hour - 1) * 60)
            except ValueError:
                pass

        triple_meta.append((kn_path, en_path, rom_path, b_date, b_time, b_date_str, b_ts, initial_minutes))

        for role, p in (
            ("kn_clean", kn_path),
            ("en", en_path),
            ("rom", rom_path if kn_path is not None else None),
        ):
            if p is None:
                continue
            ckey = _file_cache_key(p, cache_base_dir)
            if ckey in resolved_entries:
                continue
            hit = _lookup_valid_cache_entry(file_cache, ckey, p, role)
            if hit is not None:
                resolved_entries[ckey] = hit
            else:
                parse_jobs.append((ckey, role, p, initial_minutes))
                freshly_parsed_keys.add(ckey)

    # Pass 2: Read & regex-parse all uncached files.
    # For small/medium batches (<200 files), sequential parsing is faster than
    # process spawn overhead (and avoids Python GIL contention of threads on regex).
    # For large cold rebuilds (>=200 uncached files), ProcessPoolExecutor bypasses
    # the GIL across CPU cores cleanly.
    if parse_jobs:
        workers = (
            max(1, max_workers)
            if max_workers is not None
            else min(4, os.cpu_count() or 2)
        )
        used_pool = False
        if workers > 1 and len(parse_jobs) >= 200:
            try:
                with ProcessPoolExecutor(max_workers=workers) as pool:
                    results = list(
                        pool.map(
                            _parse_transcript_file_to_entry,
                            [j[1] for j in parse_jobs],
                            [j[2] for j in parse_jobs],
                            [j[3] for j in parse_jobs],
                            [time_regex] * len(parse_jobs),
                            [config] * len(parse_jobs),
                            chunksize=16,
                        )
                    )
                for (ckey, _, _, _), entry in zip(parse_jobs, results):
                    resolved_entries[ckey] = entry
                used_pool = True
            except (OSError, RuntimeError) as exc:
                logger.debug("Falling back to sequential parsing (%s)", exc)
        if not used_pool:
            for ckey, role, p, init_min in parse_jobs:
                resolved_entries[ckey] = _parse_transcript_file_to_entry(
                    role, p, init_min, time_regex, config
                )

    merged: Dict[Tuple[str, str], ScheduleSlot] = {}
    slot_broadcast_ts: Dict[Tuple[str, str], Tuple[str, str]] = {}
    updated_cache: Dict[str, Any] = {}
    min_chars = int(config.get("min_program_chars", 4))

    # Pass 3: Deterministic chronological merge across all broadcast groups.
    for kn_path, en_path, rom_path, b_date, b_time, b_date_str, b_ts, _initial_minutes in triple_meta:
        # Track Kannada slot keys produced by this file so paired English and
        # Romanized segments can align accurately (exact, +12h, ±10m drift, or
        # 1-to-1 line alignment) without spawning phantom English-only slots.
        file_kn_keys: List[Tuple[str, str]] = []
        kn_line_count = 0
        file_key_to_line: Dict[Tuple[str, str], int] = {}

        if kn_path is not None:
            kn_cache_key = _file_cache_key(kn_path, cache_base_dir)
            kn_entry = resolved_entries[kn_cache_key]
            kn_is_fresh = kn_cache_key in freshly_parsed_keys
            kn_line_count = int(kn_entry.get("line_count", 0))
            parsed_kn = kn_entry["segments"]
            if file_cache is not None:
                updated_cache[kn_cache_key] = kn_entry

            for period_hint, time_24h, time_kn, program_kn, line_idx in parsed_kn:
                sched_date = resolve_schedule_date(b_date, period_hint)
                if kn_is_fresh and changed_dates_out is not None and sched_date:
                    changed_dates_out.add(sched_date)
                key_date = sched_date if sched_date else f"file:{kn_path.name}"
                key = (key_date, time_24h)
                if key not in file_kn_keys:
                    file_kn_keys.append(key)
                if line_idx is not None:
                    file_key_to_line[key] = int(line_idx)

                if key not in merged:
                    merged[key] = ScheduleSlot(
                        schedule_date=sched_date,
                        period_hint=period_hint,
                        time_24h_guess=time_24h,
                        time_kn=time_kn,
                        program_kn=program_kn,
                        program_en=existing_en.get(program_kn, ""),
                        source_files=[kn_path.name],
                    )
                    slot_broadcast_ts[key] = b_ts
                    continue

                slot = merged[key]
                if kn_path.name not in slot.source_files:
                    slot.source_files.append(kn_path.name)

                if not slot.program_kn:
                    slot.period_hint = period_hint
                    slot.time_kn = time_kn
                    slot.program_kn = program_kn
                    if not slot.program_en:
                        slot.program_en = existing_en.get(program_kn, "")
                    slot_broadcast_ts[key] = b_ts
                    continue

                if _normalize_for_compare(slot.program_kn) == _normalize_for_compare(program_kn):
                    continue

                slot.has_conflict = True
                prev_ts = slot_broadcast_ts[key]
                existing_is_stub = len(slot.program_kn) < 15 and len(program_kn) >= 15
                new_is_stub = len(program_kn) < 15 and len(slot.program_kn) >= 15

                if not new_is_stub and (existing_is_stub or b_ts >= prev_ts):
                    prev_source = slot.source_files[0]
                    prev_broadcast_at = (
                        f"{prev_ts[0]}T{prev_ts[1]}"
                        if prev_ts[0] and prev_ts[1] and prev_ts[1] != "23:59:59"
                        else prev_ts[0]
                    )
                    slot.conflicts.append(
                        {
                            "source": prev_source,
                            "broadcast_at": prev_broadcast_at,
                            "program_kn": slot.program_kn,
                        }
                    )
                    slot.period_hint = period_hint
                    slot.time_kn = time_kn
                    slot.program_kn = program_kn
                    if not slot.program_en:
                        slot.program_en = existing_en.get(program_kn, "")
                    slot_broadcast_ts[key] = b_ts
                    logger.debug(
                        "Conflict at %s %s: updated from %s -> %s",
                        sched_date,
                        time_24h,
                        prev_source,
                        kn_path.name,
                    )
                else:
                    new_broadcast_at = (
                        f"{b_date_str}T{b_time}" if b_date_str and b_time else b_date_str
                    )
                    slot.conflicts.append(
                        {
                            "source": kn_path.name,
                            "broadcast_at": new_broadcast_at,
                            "program_kn": program_kn,
                        }
                    )
                    logger.debug(
                        "Conflict at %s %s: kept existing, logged alt from %s",
                        sched_date,
                        time_24h,
                        kn_path.name,
                    )

        # Count how many Kannada slots share each line index (for safe 1-to-1 line fallback).
        line_slot_counts: Dict[int, int] = defaultdict(int)
        for li in file_key_to_line.values():
            line_slot_counts[li] += 1

        if en_path is not None:
            en_cache_key = _file_cache_key(en_path, cache_base_dir)
            en_entry = resolved_entries[en_cache_key]
            en_is_fresh = en_cache_key in freshly_parsed_keys
            en_line_count = int(en_entry.get("line_count", 0))
            en_segments = en_entry["segments"]
            en_fallback_lines = en_entry["lines"]
            if file_cache is not None:
                updated_cache[en_cache_key] = en_entry

            en_filled_keys: set[Tuple[str, str]] = set()
            for period_hint, time_24h, raw_time, program_en in en_segments:
                sched_date = resolve_schedule_date(b_date, period_hint)
                if en_is_fresh and changed_dates_out is not None and sched_date:
                    changed_dates_out.add(sched_date)
                key_date = sched_date if sched_date else f"file:{en_path.name}"

                if kn_path is not None:
                    matched_key = _find_matching_kn_key(
                        key_date, time_24h, file_kn_keys, en_filled_keys, max_drift_min=10
                    )
                    if matched_key is None:
                        # Skip drifted/unmatched English fragments when a clean Kannada
                        # counterpart exists so we don't create phantom duplicate slots.
                        continue
                    slot = merged[matched_key]
                    if en_path.name not in slot.source_files:
                        slot.source_files.append(en_path.name)
                    if not slot.program_en or b_ts >= slot_broadcast_ts.get(matched_key, ("", "")):
                        slot.program_en = program_en
                    en_filled_keys.add(matched_key)
                else:
                    key = (key_date, time_24h)
                    if key not in merged:
                        merged[key] = ScheduleSlot(
                            schedule_date=sched_date,
                            period_hint=period_hint,
                            time_24h_guess=time_24h,
                            time_kn=raw_time,
                            program_kn="",
                            program_en=program_en,
                            source_files=[en_path.name],
                        )
                        slot_broadcast_ts[key] = b_ts
                    else:
                        slot = merged[key]
                        if en_path.name not in slot.source_files:
                            slot.source_files.append(en_path.name)
                        if not slot.program_en or b_ts >= slot_broadcast_ts.get(key, ("", "")):
                            slot.program_en = program_en

            # 1-to-1 line-alignment fallback: when *_clean_kannada.txt and *_english.txt
            # have identical line counts, fill any single-slot line whose timestamp was
            # phrased non-standardly by the English LLM.
            if kn_path is not None and en_line_count == kn_line_count:
                for key in file_kn_keys:
                    if key in en_filled_keys:
                        continue
                    slot = merged[key]
                    if slot.program_en:
                        continue
                    li = file_key_to_line.get(key)
                    if li is not None and line_slot_counts.get(li, 0) == 1 and li < len(en_fallback_lines):
                        cand_en = en_fallback_lines[li]
                        if len(cand_en) >= min_chars:
                            slot.program_en = cand_en
                            if en_path.name not in slot.source_files:
                                slot.source_files.append(en_path.name)
                            en_filled_keys.add(key)

        if rom_path is not None and kn_path is not None:
            rom_cache_key = _file_cache_key(rom_path, cache_base_dir)
            rom_entry = resolved_entries[rom_cache_key]
            rom_is_fresh = rom_cache_key in freshly_parsed_keys
            rom_line_count = int(rom_entry.get("line_count", 0))
            rom_segments = rom_entry["segments"]
            rom_fallback_lines = rom_entry["lines"]
            if file_cache is not None:
                updated_cache[rom_cache_key] = rom_entry

            rom_filled_keys: set[Tuple[str, str]] = set()
            for period_hint, time_24h, _raw_time, program_rom in rom_segments:
                sched_date = resolve_schedule_date(b_date, period_hint)
                if rom_is_fresh and changed_dates_out is not None and sched_date:
                    changed_dates_out.add(sched_date)
                key_date = sched_date if sched_date else f"file:{rom_path.name}"
                matched_key = _find_matching_kn_key(
                    key_date, time_24h, file_kn_keys, rom_filled_keys, max_drift_min=5
                )
                if matched_key is None:
                    continue
                slot = merged[matched_key]
                if not slot.program_rom or b_ts >= slot_broadcast_ts.get(matched_key, ("", "")):
                    slot.program_rom = program_rom
                rom_filled_keys.add(matched_key)

            # 1-to-1 line-alignment fallback for Romanized slots whose Kannada timestamp
            # remained in word form (not normalized to 4-digit HHMM).
            if rom_line_count == kn_line_count:
                for key in file_kn_keys:
                    if key in rom_filled_keys:
                        continue
                    slot = merged[key]
                    if slot.program_rom:
                        continue
                    li = file_key_to_line.get(key)
                    if li is not None and line_slot_counts.get(li, 0) == 1 and li < len(rom_fallback_lines):
                        cand_rom = rom_fallback_lines[li]
                        if len(cand_rom) >= min_chars:
                            slot.program_rom = cand_rom
                            rom_filled_keys.add(key)

    if file_cache is not None:
        file_cache.clear()
        file_cache.update(updated_cache)

    return sorted(
        merged.values(),
        key=lambda s: (s.schedule_date or "9999-99-99", s.time_24h_guess),
    )


def process_multi_station_dir(
    root_dir: Path,
    time_regex: re.Pattern[str],
    config: Dict[str, Any],
    translate_enabled: bool,
    web_data_dir: Path,
    archive_dir: Optional[Path] = None,
    stations: Optional[List[str]] = None,
    *,
    force: bool = False,
    recheck_archive: bool = False,
) -> int:
    """Process each station subdirectory under root_dir and write per-station JSONs + index.

    Uses ``<web_data_dir>/.extract_cache.json`` for incremental updates:
    - Stations with 0 new/modified/deleted active transcript files, matching config
      hash, and an existing ``<station>.json`` are skipped completely unless
      ``force`` or ``recheck_archive`` is set.
    - For changed stations, unchanged files reuse cached parsed segments while only
      new/modified files are parsed from disk.
    """
    station_dirs = sorted(
        p
        for p in root_dir.iterdir()
        if p.is_dir() and not p.name.startswith(".") and not p.name.startswith("_")
    )
    if not station_dirs:
        raise FileNotFoundError(f"No station subdirectories found in: {root_dir}")

    if stations:
        available = {p.name for p in station_dirs}
        for req in stations:
            if req not in available:
                logger.warning("Requested station '%s' not found in %s", req, root_dir)
        requested = set(stations)
        station_dirs = [p for p in station_dirs if p.name in requested]
        if not station_dirs:
            raise FileNotFoundError(
                f"None of the requested station(s) {list(stations)} found in: {root_dir}"
            )

    t0 = time.monotonic()
    cache_path = web_data_dir / EXTRACT_CACHE_FILENAME
    config_hash = compute_extractor_config_hash(config)
    cache_data, cache_exists = load_extract_cache(cache_path)
    config_changed = cache_exists and cache_data.get("config_hash") != config_hash
    if config_changed:
        print(
            "[extract-schedule] Parser config changed since last run — invalidating cache and rebuilding.",
            flush=True,
        )
        cache_stations: Dict[str, Any] = {}
    else:
        cache_stations = dict(cache_data.get("stations", {}))

    station_schedules: List[
        Tuple[str, Dict[str, str], List[ScheduleSlot], List[Path], set[str]]
    ] = []
    skipped_summaries: List[Dict[str, Any]] = []
    all_target_dates: set[date] = set()
    archive_station_ids: set[str] = set()

    total_stations = len(station_dirs)
    mode_notes: List[str] = []
    if force:
        mode_notes.append("force rebuild")
    elif recheck_archive:
        mode_notes.append("recheck archive")
    mode_suffix = f" ({', '.join(mode_notes)})" if mode_notes else ""
    print(
        f"[extract-schedule] Processing {total_stations} station(s) from {root_dir}{mode_suffix}: "
        f"{', '.join(p.name for p in station_dirs)}",
        flush=True,
    )

    for st_idx, station_dir in enumerate(station_dirs, start=1):
        station_id = station_dir.name
        input_files = collect_input_files(station_dir)
        if not input_files:
            logger.warning("Skipping %s: no .txt files found", station_dir)
            continue

        station_meta = build_station_metadata(station_id, config)
        station_json_path = web_data_dir / f"{station_id}.json"
        file_summary = summarize_transcript_files(input_files)
        cache_status = inspect_station_cache(
            station_id,
            station_dir,
            input_files,
            cache_data,
            config_hash,
            station_json_path,
            cache_exists=cache_exists,
        )

        # Fast-path: skip completely unchanged stations without parsing or archive scanning.
        if cache_status.is_up_to_date and not force and not recheck_archive:
            existing_summary = _load_station_summary_from_json(
                station_id, station_meta, station_json_path
            )
            if existing_summary is not None:
                print(
                    f"[{st_idx}/{total_stations} {station_id}] Up to date "
                    f"({cache_status.cached} file(s) cached, 0 changed) — skipped.",
                    flush=True,
                )
                skipped_summaries.append(existing_summary)
                continue

        is_incremental = not (force or config_changed or not cache_exists)
        if not is_incremental:
            station_file_cache: Dict[str, Any] = {}
            print(
                f"[{st_idx}/{total_stations} {station_id}] Parsing {len(input_files)} file(s) "
                f"[{file_summary}]...",
                flush=True,
            )
        else:
            prev_st = cache_stations.get(station_id, {})
            station_file_cache = (
                dict(prev_st.get("files", {}))
                if isinstance(prev_st, dict) and isinstance(prev_st.get("files"), dict)
                else {}
            )
            if cache_status.is_up_to_date and recheck_archive:
                print(
                    f"[{st_idx}/{total_stations} {station_id}] Re-checking archive "
                    f"({cache_status.cached} file(s) from cache)...",
                    flush=True,
                )
            else:
                print(
                    f"[{st_idx}/{total_stations} {station_id}] Incremental update "
                    f"({cache_status.format_summary()}) [{file_summary}]...",
                    flush=True,
                )

        t_st = time.monotonic()
        changed_dates: set[str] = set()
        schedule = build_integrated_schedule(
            input_files=input_files,
            time_regex=time_regex,
            config=config,
            translate_enabled=translate_enabled,
            output_json_path=station_json_path,
            file_cache=station_file_cache,
            cache_base_dir=station_dir,
            changed_dates_out=changed_dates,
        )
        cache_stations[station_id] = {"files": station_file_cache}

        all_station_dates = {s.schedule_date for s in schedule if s.schedule_date}
        # Incremental archive optimization: when updating an existing station without
        # --force or --recheck-archive, carry over archive_files for untouched dates
        # and only scan fm_archive for newly added/modified dates.
        if is_incremental and not recheck_archive and station_json_path.is_file():
            prev_archive_map, prev_dates = _load_existing_archive_presence(station_json_path)
            dates_needing_archive_scan = changed_dates | (all_station_dates - prev_dates)
            for s in schedule:
                if s.schedule_date and s.schedule_date not in dates_needing_archive_scan:
                    prev_entry = prev_archive_map.get((s.schedule_date, s.time_24h_guess))
                    if prev_entry is not None:
                        s.archived, s.archive_coverage, s.archive_files = prev_entry
        else:
            dates_needing_archive_scan = set(all_station_dates)

        if dates_needing_archive_scan:
            archive_station_ids.add(station_id)
            for d_str in dates_needing_archive_scan:
                try:
                    all_target_dates.add(date.fromisoformat(d_str))
                except ValueError:
                    pass

        st_days = len({s.schedule_date or "UnknownDate" for s in schedule})
        st_both = sum(1 for s in schedule if s.program_kn and s.program_en)
        st_rom = sum(1 for s in schedule if s.program_rom)
        print(
            f"[{st_idx}/{total_stations} {station_id}] Extracted {len(schedule)} slot(s) "
            f"across {st_days} day(s) (kn+en={st_both}, rom={st_rom}) "
            f"in {time.monotonic() - t_st:.1f}s",
            flush=True,
        )
        station_schedules.append(
            (station_id, station_meta, schedule, input_files, dates_needing_archive_scan)
        )

    chunks_by_station_date: Dict[Tuple[str, str], List[Any]] = {}
    if archive_dir is not None and archive_dir.is_dir() and archive_station_ids and all_target_dates:
        t_arc = time.monotonic()
        print(
            f"[extract-schedule] Scanning MP3 archive {archive_dir} for "
            f"{len(archive_station_ids)} station(s) across {len(all_target_dates)} date(s)...",
            flush=True,
        )

        def _on_archive_day(day_idx: int, total_days: int, day_name: str, day_chunks: int) -> None:
            elapsed = time.monotonic() - t_arc
            print(
                f"[extract-schedule] Archive [{day_idx}/{total_days}] {day_name}: "
                f"{day_chunks} MP3 chunk(s) indexed ({elapsed:.1f}s elapsed)",
                flush=True,
            )

        chunks_by_station_date = index_archive_chunks(
            archive_dir=archive_dir,
            station_ids=archive_station_ids,
            target_dates=all_target_dates,
            progress_callback=_on_archive_day,
        )
        total_chunks = sum(len(v) for v in chunks_by_station_date.values())
        print(
            f"[extract-schedule] Archive scan complete: {total_chunks} chunk(s) across "
            f"{len(chunks_by_station_date)} station-date(s) in {time.monotonic() - t_arc:.1f}s",
            flush=True,
        )

    rebuilt_summaries: List[Dict[str, Any]] = []
    for station_id, station_meta, schedule, st_input_files, dates_to_attach in station_schedules:
        file_count = len(st_input_files)
        if chunks_by_station_date and archive_dir is not None and dates_to_attach:
            slots_to_attach = [s for s in schedule if s.schedule_date in dates_to_attach]
            attach_archive_presence(slots_to_attach, station_id, chunks_by_station_date, archive_dir)

        station_json_path = web_data_dir / f"{station_id}.json"
        save_json(
            schedule,
            station_json_path,
            files_processed=file_count,
            station_meta=station_meta,
        )

        days_count = len({s.schedule_date or "UnknownDate" for s in schedule})
        conflict_count = sum(1 for s in schedule if s.has_conflict)
        archived_count = sum(1 for s in schedule if s.archived)
        both_count = sum(1 for s in schedule if s.program_kn and s.program_en)
        kn_only = sum(1 for s in schedule if s.program_kn and not s.program_en)
        en_only = sum(1 for s in schedule if s.program_en and not s.program_kn)
        rom_count = sum(1 for s in schedule if s.program_rom)
        file_summary = summarize_transcript_files(st_input_files)
        rebuilt_summaries.append(
            {
                **station_meta,
                "file": f"data/{station_id}.json",
                "days_count": days_count,
                "total_slots": len(schedule),
                "archived_slots": archived_count,
            }
        )
        print(
            f"[{station_meta['name']}] Saved {len(schedule)} slots across {days_count} day(s) "
            f"(kn+en={both_count}, kn={kn_only}, en={en_only}, rom={rom_count}) "
            f"from {file_count} file(s) [{file_summary}] "
            f"({archived_count} archived, {conflict_count} conflict(s)) -> {station_json_path}",
            flush=True,
        )

    stations_summary = sorted(
        [*skipped_summaries, *rebuilt_summaries],
        key=lambda item: str(item.get("id", "")),
    )

    index_path = web_data_dir / "stations.json"
    if rebuilt_summaries or not index_path.is_file():
        save_stations_index(stations_summary, index_path, merge_existing=bool(stations))
        save_extract_cache(
            cache_path,
            {
                "schema_version": EXTRACT_CACHE_SCHEMA_VERSION,
                "config_hash": config_hash,
                "stations": cache_stations,
            },
        )
        print(
            f"[extract-schedule] Updated station index ({len(stations_summary)} station(s), "
            f"{len(rebuilt_summaries)} updated, {len(skipped_summaries)} skipped) "
            f"in {time.monotonic() - t0:.1f}s -> {index_path}",
            flush=True,
        )
    else:
        print(
            f"[extract-schedule] All {len(skipped_summaries)} station(s) already up to date "
            f"in {time.monotonic() - t0:.2f}s (pass --force to rebuild or --recheck-archive to refresh MP3 coverage).",
            flush=True,
        )
    return len(stations_summary)


def run_schedule_extraction(
    config: Dict[str, Any],
    *,
    input_path: Optional[Path] = None,
    output_json: Optional[Path] = None,
    output_web_dir: Optional[Path] = None,
    archive_dir: Optional[Path] = None,
    stations: Optional[List[str]] = None,
    translate_enabled: Optional[bool] = None,
    verbose: Optional[bool] = None,
    print_entries: bool = True,
    force: bool = False,
    recheck_archive: bool = False,
) -> int:
    """Run Kannada radio schedule extraction with the given configuration and overrides."""
    is_verbose = bool(config.get("verbose", False)) if verbose is None else verbose
    configure_logging(is_verbose)

    use_translate = (
        bool(config.get("translate_enabled", False))
        if translate_enabled is None
        else translate_enabled
    )
    time_regex = build_time_regex(config)

    resolved_input = input_path
    if resolved_input is None:
        cfg_dir = config.get("input_dir")
        cfg_file = config.get("input_file")
        if cfg_dir and Path(cfg_dir).exists():
            resolved_input = Path(cfg_dir)
        elif cfg_file:
            resolved_input = Path(cfg_file)
        else:
            resolved_input = Path("kannada_5min_transcript.txt")

    if not resolved_input.exists():
        raise FileNotFoundError(f"Input path not found: {resolved_input}")

    resolved_web_dir = output_web_dir or Path(config.get("output_web_dir", "web/data"))
    resolved_json = output_json or Path(config.get("output_json", "radio_schedule.json"))

    if resolved_input.is_dir():
        direct_txts = [
            p for p in resolved_input.iterdir() if p.is_file() and p.suffix.lower() == ".txt"
        ]
        subdirs = [
            p
            for p in resolved_input.iterdir()
            if p.is_dir() and not p.name.startswith(".") and not p.name.startswith("_")
        ]
        if subdirs and not direct_txts:
            process_multi_station_dir(
                resolved_input,
                time_regex,
                config,
                use_translate,
                resolved_web_dir,
                archive_dir=archive_dir,
                stations=stations,
                force=force,
                recheck_archive=recheck_archive,
            )
            return 0

    input_files = collect_input_files(resolved_input)
    if not input_files:
        raise FileNotFoundError(f"No .txt files found at: {resolved_input}")

    schedule = build_integrated_schedule(
        input_files=input_files,
        time_regex=time_regex,
        config=config,
        translate_enabled=use_translate,
        output_json_path=resolved_json,
        allow_raw_single=resolved_input.is_file(),
    )

    if print_entries:
        for i, item in enumerate(schedule, 1):
            date_label = item.schedule_date or "UnknownDate"
            conflict_tag = " [CONFLICT]" if item.has_conflict else ""
            print(
                f"{i:02d}. [{date_label} | {item.period_hint}] "
                f"{item.time_24h_guess} ({item.time_kn}){conflict_tag}"
            )
            if item.program_kn:
                print(f"    KN: {item.program_kn}")
            if item.program_en:
                print(f"    EN: {item.program_en}")
            if item.program_rom:
                print(f"    ROM: {item.program_rom}")
            for alt in item.conflicts:
                print(
                    f"    ALT [{alt.get('source', '')} @ {alt.get('broadcast_at', '')}]: "
                    f"{alt.get('program_kn', '')}"
                )
            print()

    save_json(schedule, resolved_json, files_processed=len(input_files))
    conflict_count = sum(1 for s in schedule if s.has_conflict)
    print(
        f"Saved {len(schedule)} integrated entries from {len(input_files)} file(s) "
        f"({conflict_count} conflict(s)) -> {resolved_json}"
    )
    return 0
