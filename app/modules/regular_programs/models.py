"""Domain models, text matching, and title-part helpers for the regular_programs module."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Any

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_KANNADA_SCRIPT_RE = re.compile(r"[\u0C80-\u0CFF]")
_PUNCT_SPACE_RE = re.compile(r"[^\w\u0C80-\u0CFF]+", re.UNICODE)

VALID_WEEKDAYS: dict[str, str] = {
    "mon": "Monday",
    "monday": "Monday",
    "tue": "Tuesday",
    "tues": "Tuesday",
    "tuesday": "Tuesday",
    "wed": "Wednesday",
    "wednesday": "Wednesday",
    "thu": "Thursday",
    "thur": "Thursday",
    "thurs": "Thursday",
    "thursday": "Thursday",
    "fri": "Friday",
    "friday": "Friday",
    "sat": "Saturday",
    "saturday": "Saturday",
    "sun": "Sunday",
    "sunday": "Sunday",
}

# Common boilerplate terms excluded from distinctive title-compatibility tokens.
_TITLE_STOPWORDS: frozenset[str] = frozenset(
    {
        "a", "an", "as", "at", "be", "by", "in", "into", "is", "it", "of", "on", "or",
        "to", "the", "and", "for", "from", "with", "you", "your", "our", "listen",
        "hear", "will", "this", "that", "today", "program", "programme", "programs",
        "series", "sponsored", "broadcast", "special", "station", "kendra", "akashvani",
        "all", "india", "radio", "news", "karnataka", "bengaluru", "mysuru", "dharwad",
        "kannada", "english", "hindi", "music", "songs", "song", "mysore",
        "ಕಾರ್ಯಕ್ರಮ", "ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ", "ಕಾರ್ಯಕ್ರಮಗಳು", "ಪ್ರಾಯೋಜಿತ", "ಕೇಂದ್ರದಿಂದ",
        "ಬೆಂಗಳೂರು", "ಆಕಾಶವಾಣಿ", "ಪ್ರಸಾರ", "ಪ್ರಸಾರದಲ್ಲಿ", "ಸಹಪ್ರಸಾರದಲ್ಲಿ", "ಇಂದು",
        "ವಿಶೇಷ", "ಸರಣಿ", "ರಾಜ್ಯ", "ವ್ಯಾಪಿ", "ಸಂಗೀತ", "ಗೀತೆಗಳು", "ಗೀತೆಗಳ",
        "ಕನ್ನಡ", "ಬಾನುಲಿ", "ಮೈಸೂರು", "ಧಾರವಾಡ",
    }
)


@dataclass(frozen=True)
class RegularScheduleSlot:
    """Single broadcast slot loaded from station schedule JSON."""

    key: str
    station_id: str
    station_name: str
    schedule_date: str
    weekday: str
    slot_time: str
    program_kn: str
    program_en: str
    program_rom: str
    archive_files: tuple[str | dict[str, Any], ...] = ()

    @property
    def program_dict(self) -> dict[str, str]:
        return {"kn": self.program_kn, "en": self.program_en, "rom": self.program_rom}


@dataclass(frozen=True)
class RegularScheduleCorpus:
    """Immutable schedule snapshot combining per-slot records and extracted regular clusters."""

    slots_by_key: dict[str, RegularScheduleSlot]
    regular_programs: dict[str, list[dict[str, Any]]]


def normalize_tag(raw: str) -> str:
    """Collapse surrounding and repeated whitespace in a topic tag."""
    return " ".join(str(raw or "").strip().split())


def contains_kannada(text: str) -> bool:
    """Return True if text contains at least one Kannada Unicode character."""
    return bool(_KANNADA_SCRIPT_RE.search(str(text or "")))


def normalize_match_text(text: str) -> str:
    """Normalize Kannada/English text for consistent comparison."""
    cleaned = _ZERO_WIDTH_RE.sub("", str(text or ""))
    return " ".join(cleaned.lower().split())


def parse_hhmm_minutes(raw: str | None) -> int | None:
    """Parse HH:MM or HHMM into minutes since midnight, returning None if invalid."""
    text = str(raw or "").strip()
    if not text:
        return None
    if ":" in text:
        parts = text.split(":", 1)
        if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
            return None
        hh, mm = int(parts[0]), int(parts[1])
    elif text.isdigit() and len(text) == 4:
        hh, mm = int(text[:2]), int(text[2:])
    else:
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh * 60 + mm


def normalize_slot_time(raw: str | None) -> str:
    """Normalize a 24-hour clock value to HH:MM or raise ValueError."""
    minutes = parse_hhmm_minutes(raw)
    if minutes is None:
        raise ValueError(f"Invalid slot_time '{raw}'; expected HH:MM")
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def normalize_weekday(raw: str | None) -> str:
    """Normalize an English weekday name (empty string = any day)."""
    text = str(raw or "").strip().lower()
    if not text:
        return ""
    if text not in VALID_WEEKDAYS:
        raise ValueError(f"Invalid weekday '{raw}'; expected Monday..Sunday")
    return VALID_WEEKDAYS[text]


def date_to_weekday(date_str: str) -> str:
    """Convert YYYY-MM-DD to English weekday name, returning '' on parse failure."""
    try:
        return datetime.strptime(str(date_str).strip(), "%Y-%m-%d").strftime("%A")
    except ValueError:
        return ""


def _significant_tokens(text: str) -> set[str]:
    cleaned = _PUNCT_SPACE_RE.sub(" ", normalize_match_text(text))
    return {tok for tok in cleaned.split() if len(tok) >= 3 and tok not in _TITLE_STOPWORDS}


def titles_compatible(program_text: str, canonical_text: str, *, min_ratio: float = 0.5) -> bool:
    """Return True when program_text clearly refers to canonical_text using token/stem matching."""
    prog = normalize_match_text(program_text)
    canon = normalize_match_text(canonical_text)
    if not prog or not canon:
        return False
    toks_prog = _significant_tokens(prog)
    toks_canon = _significant_tokens(canon)
    if not toks_prog or not toks_canon:
        return False

    stems_prog = {t[:5] for t in toks_prog if len(t) >= 5}
    matched = sum(
        1 for ct in toks_canon if ct in toks_prog or (len(ct) >= 5 and ct[:5] in stems_prog)
    )
    return (matched / len(toks_canon)) >= min_ratio


def regular_titles_match(program: dict[str, str], source: dict[str, str]) -> bool:
    """Compare original titles in the same language using strict equality or >=0.75 token match."""
    for lang in ("kn", "en", "rom"):
        title = program.get(lang) or ""
        original = source.get(lang) or ""
        if title and original and (
            normalize_match_text(title) == normalize_match_text(original)
            or titles_compatible(title, original, min_ratio=0.75)
        ):
            return True
    return False


def match_regular_title(
    title: dict[str, str],
    candidates: list[dict[str, Any]],
    field: str,
) -> dict[str, Any] | None:
    """Prefer exact title match; fall back to fuzzy match only when it uniquely identifies one item."""
    exact = next((candidate for candidate in candidates if candidate.get(field) == title), None)
    if exact is not None:
        return exact
    matches = [
        candidate
        for candidate in candidates
        if regular_titles_match(title, candidate.get(field) or {})
    ]
    return matches[0] if len(matches) == 1 else None


def regular_title_parts(program: dict[str, str]) -> dict[str, dict[str, str]]:
    """Split stored program strings on the first newline into heading and subheading."""
    parts: dict[str, dict[str, str]] = {}
    for lang, title in program.items():
        heading, _, subheading = str(title or "").partition("\n")
        lang_parts = {
            part: value
            for part, text in (("heading", heading), ("subheading", subheading))
            if (value := text.strip())
        }
        if lang_parts:
            parts[lang] = lang_parts
    return parts


def apply_regular_title_parts(
    original: dict[str, str],
    overrides: dict[str, dict[str, str]],
) -> dict[str, str]:
    """Resolve edited languages while preserving each airing's untouched title components."""
    original_parts = regular_title_parts(original)
    program: dict[str, str] = {}
    for lang, parts in overrides.items():
        merged = {**original_parts.get(lang, {}), **parts}
        joined = "\n".join(merged[part] for part in ("heading", "subheading") if merged.get(part))
        if joined:
            program[lang] = joined
    return program


def cleanup_title_matches(entry: dict[str, Any], heading: dict[str, Any]) -> bool:
    """Return True if a day entry matches a catalog heading or configured Kannada prefix."""
    kn = normalize_match_text(entry.get("program_kn", ""))
    if kn:
        prefixes = heading.get("cleanup_kn_prefixes") or ()
        if prefixes and kn.startswith(prefixes):
            return True
        canonical = normalize_match_text(heading.get("kn", ""))
        return bool(
            canonical
            and re.match(
                rf"^(?:(?:ಇದು|ಇಂದು|ರಂದು|ರಲ್ಲಿ)\s+)*{re.escape(canonical)}"
                r"(?:ದಲ್ಲಿ|ಯಲ್ಲಿ|ಲ್ಲಿ|ದ)?(?:$|[\s:.,;!?—–-])",
                kn,
            )
        )
    en = normalize_match_text(entry.get("program_en", ""))
    canonical = normalize_match_text(heading.get("en", ""))
    return bool(canonical and re.match(rf"^{re.escape(canonical)}\b", en))
