"""Time & segment extraction for Kannada, English, and Romanized AIR bulletin transcripts."""

from __future__ import annotations

import re

# Matches 24h colon/dot times (06:15, 6:30, 18.45), 12h AM/PM (6:30 AM, 7 PM),
# or standalone 4-digit military times (0610, 1830, 2130) with optional Kannada suffix (ಕ್ಕೆ/ಗೆ).
_TIME_TOKEN_RE = re.compile(
    r"(?<!\d)"
    r"(?:"
    r"(?P<h_ampm>1[0-2]|0?[1-9])(?:[:.](?P<m_ampm>[0-5]\d))?\s*(?P<ampm>[AaPp]\.?[Mm]\.?)"
    r"|(?P<h_colon>[01]?\d|2[0-3])[:.](?P<m_colon>[0-5]\d)(?:\s*(?:ಕ್ಕೆ|ಗೆ))?"
    r"|(?P<h_mil>[01]\d|2[0-3])(?P<m_mil>[0-5]\d)(?:\s*(?:ಕ್ಕೆ|ಗೆ))?"
    r")"
    r"(?!\d)",
    re.UNICODE,
)

# Preceding context that indicates a 4-digit number is an FM frequency or year, not a broadcast time.
_FALSE_TIME_PREFIX_RE = re.compile(
    r"(?:\b(?:fm|am|mhz|khz|year|in|on|rs|inr|no|number|pin|code)\s*$|ಸಂಖ್ಯೆ\s*$|ಇಸವಿ\s*$)",
    re.IGNORECASE,
)
_YEAR_LIKE_RE = re.compile(r"^(?:19\d\d|20[12]\d)$")
_YEAR_SUFFIX_RE = re.compile(r"^\s*(?:ರಲ್ಲಿ|ರ|ನೇ|th|st|nd|rd|\b(?:year|ವರ್ಷ)\b)", re.IGNORECASE)

# Pure bulletin intro / clock-announcement lines that are not actual program slots.
_INTRO_FILLER_RE = re.compile(
    r"(?:ಸಮಯವಾಗಿದೆ|samayavagide|time\s+is|ಕಾರ್ಯಕ್ರಮಗಳ\s+ಪರಿಚಯೆ?|karyakramagala\s+parichaya|"
    r"introduction\s+of\s+the\s+programs|programs?\s+to\s+be\s+broadcast|will\s+follow)",
    re.IGNORECASE,
)

# Leading grammatical connectors / ASR noise tokens immediately after a time stamp.
# Note: Avoid `\b` after Kannada words because combining vowel signs (e.g. `ೆ` in `ಗಂಟೆಗೆ`)
# are non-word characters in Python regex, which caused `ಗಂಟೆ` to match inside `ಗಂಟೆಗೆ`.
_LEADING_CONNECTOR_RE = re.compile(
    r"^(?:[\s,.:;–—-]+|"
    r"(?:ನಿಮಿಷಕ್ಕೆ|ನೀಮಿಷಕ್ಕೆ|ನಿಮಷಕ್ಕೆ|ನಿಮಿಷ|ಮುಂಮುಷೆಗೆ|ಕ್ಷೆಗೆ|ಗಂಟೆಗೆ|ಗಂಟೆ|ರಂದು|ಕ್ಕೆ|ಗೆ|"
    r"ರುಮಿಷಕ್ಕೆ|ನೂಮಿಷಕ್ಕೆ|ಇನ್ಮಿಷಕ್ಕೆ|ತ್ರಿಮಿಷಕ್ಕೆ|ಮುಷಕಿಗೆ|ಮುಷಕ್ಕೆ|ಮಷೆಕ್ಕೆ|ಮಿಷಕ್ಕೆ)"
    r"(?=\s|$|[,.:;–—-])[\s,.:;–—-]*|"
    r"(?:gantege|nimishakke|kshege|mummushege|hours?|hrs?|o'?clock|at|from|to)\b[\s,.:;–—-]*)+",
    re.IGNORECASE | re.UNICODE,
)
_TRAILING_LEADIN_RE = re.compile(
    r"(?:\s+(?:ಈ\s+ಬೆಳಿಗ್ಗೆ|ಈ\s+ಮಧ್ಯಾಹ್ನ|ಈ\s+ಸಂಜೆ|ಈ\s+ರಾತ್ರಿ|ಬೆಳಿಗ್ಗೆ|ಮಧ್ಯಾಹ್ನ|ಸಂಜೆ|ರಾತ್ರಿ|"
    r"at|this\s+morning|this\s+afternoon|this\s+evening|tonight|ee\s+beligge|ee\s+madhyahna|ee\s+sanje|sanje|ratri))+\s*$",
    re.IGNORECASE | re.UNICODE,
)
_STUB_ONLY_RE = re.compile(
    r"^(?:ಮಧ್ಯಾಹ್ನ|ರಾತ್ರಿ|ಸಂಜೆ|ಬೆಳಿಗ್ಗೆ|ಬೆಳಗ್ಗೆ|ಹಾಗೂ|ಹಾಗು|ಮತ್ತು|afternoon|evening|morning|night|and)$",
    re.IGNORECASE | re.UNICODE,
)


_TIME_RANGE_RE = re.compile(
    r"^\s*(?:(?P<sh>[01]?\d|2[0-3]):(?P<sm>[0-5]\d)|(?P<sh4>[01]\d|2[0-3])(?P<sm4>[0-5]\d))"
    r"(?:\s*[-–—:]\s*(?:(?P<eh>[01]?\d|2[0-3]):(?P<em_>[0-5]\d)|(?P<eh4>[01]\d|2[0-3])(?P<em4>[0-5]\d)))?\s*$"
)


def parse_time_slot_spec(raw: str) -> tuple[str, str | None] | None:
    """Parse `'06:55'`, `'06:55-07:00'`, `'0655-0700'`, or `'0655:0700'` into `(start_hhmm, end_hhmm)`."""
    m = _TIME_RANGE_RE.fullmatch(str(raw or ""))
    if not m:
        return None
    sh = int(m.group("sh") if m.group("sh") is not None else m.group("sh4"))
    sm = int(m.group("sm") if m.group("sm") is not None else m.group("sm4"))
    start_hhmm = f"{sh:02d}:{sm:02d}"
    eh_raw = m.group("eh") if m.group("eh") is not None else m.group("eh4")
    em_raw = m.group("em_") if m.group("em_") is not None else m.group("em4")
    if eh_raw is None or em_raw is None:
        return start_hhmm, None
    eh, em = int(eh_raw), int(em_raw)
    if (eh * 60 + em) <= (sh * 60 + sm):
        return start_hhmm, None
    return start_hhmm, f"{eh:02d}:{em:02d}"


def hhmm_to_minutes(hhmm: str) -> int | None:
    """Convert `'HH:MM'` to minutes since midnight."""
    parts = hhmm.split(":")
    if len(parts) != 2:
        return None
    try:
        hh, mm = int(parts[0]), int(parts[1])
    except ValueError:
        return None
    if 0 <= hh <= 23 and 0 <= mm <= 59:
        return hh * 60 + mm
    return None


def minutes_to_hhmm(total_min: int) -> str:
    """Convert minutes since midnight (wrapped to 24h) to `'HH:MM'`."""
    wrapped = total_min % (24 * 60)
    return f"{wrapped // 60:02d}:{wrapped % 60:02d}"


def period_from_minutes(total_min: int) -> str:
    """Classify a 24-hour minute timestamp into Morning/Afternoon/Evening/Night."""
    hour = (total_min // 60) % 24
    if 5 <= hour < 12:
        return "Morning"
    if 12 <= hour < 17:
        return "Afternoon"
    if 17 <= hour < 21:
        return "Evening"
    return "Night"


def _resolve_match_minutes(match: re.Match[str], line: str) -> int | None:
    """Return minutes since midnight for a regex time match, filtering out frequencies and years."""
    prefix = line[max(0, match.start() - 18) : match.start()]
    if _FALSE_TIME_PREFIX_RE.search(prefix):
        return None

    if match.group("h_ampm") is not None:
        hh = int(match.group("h_ampm"))
        mm = int(match.group("m_ampm") or 0)
        ampm = match.group("ampm").lower().replace(".", "")
        if ampm == "pm" and hh != 12:
            hh += 12
        elif ampm == "am" and hh == 12:
            hh = 0
        return hh * 60 + mm

    if match.group("h_colon") is not None:
        hh, mm = int(match.group("h_colon")), int(match.group("m_colon"))
        return hh * 60 + mm

    hh = int(match.group("h_mil"))
    mm = int(match.group("m_mil"))
    raw_digits = f"{match.group('h_mil')}{match.group('m_mil')}"
    # Reject calendar years like 2025/2026 when followed by year markers or in non-schedule range.
    if _YEAR_LIKE_RE.fullmatch(raw_digits):
        suffix = line[match.end() : match.end() + 14]
        if _YEAR_SUFFIX_RE.match(suffix):
            return None
    # AIR Kannada stations broadcast roughly 05:30–23:30; reject stray 00xx–04xx 4-digit numbers.
    if hh < 5:
        return None
    return hh * 60 + mm


def _clean_segment_text(raw: str) -> str:
    """Strip leading time connectors/punctuation and trailing next-slot lead-ins."""
    text = _LEADING_CONNECTOR_RE.sub("", raw.strip())
    text = _TRAILING_LEADIN_RE.sub("", text).strip()
    text = re.sub(r"\s+", " ", text).strip(" ,;-–—:")
    if len(text) < 2 or not any(ch.isalnum() for ch in text):
        return ""
    if _STUB_ONLY_RE.fullmatch(text.strip(" .")):
        return ""
    if _INTRO_FILLER_RE.search(text) and len(text) < 160:
        return ""
    return text


def extract_timed_segments(text: str) -> list[tuple[str, str]]:
    """Extract ordered `(HH:MM, program_text)` pairs from a cleaned bulletin transcript."""
    segments: list[tuple[str, str]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        matches: list[tuple[re.Match[str], int]] = []
        for m in _TIME_TOKEN_RE.finditer(line):
            mins = _resolve_match_minutes(m, line)
            if mins is not None:
                matches.append((m, mins))
        if not matches:
            continue

        # Skip pure station clock/intro lines when they contain a single intro timestamp.
        if len(matches) == 1 and _INTRO_FILLER_RE.search(line):
            continue

        for idx, (m, mins) in enumerate(matches):
            end_pos = matches[idx + 1][0].start() if idx + 1 < len(matches) else len(line)
            body = _clean_segment_text(line[m.end() : end_pos])
            # Fallback for post-title timestamps (e.g. "Sitar performance by ... at 2035.")
            if not body and len(matches) == 1 and m.start() > 0:
                body = _clean_segment_text(line[: m.start()])
            if not body:
                continue
            segments.append((minutes_to_hhmm(mins), body))
    return segments
