"""Regular-program YAML injection (`expected_from_schedule`) and recurring cluster detection."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from typing import Any

from app.core.config import load_yaml_mapping

from .time_parser import hhmm_to_minutes, parse_time_slot_spec, period_from_minutes

_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_TRAILING_PUNCT_RE = re.compile(r"[\s.,:;—–\-/|]+$")
_LEADING_SEP_RE = re.compile(r"^(?:\s*(?:ದಲ್ಲಿ|ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ|ಕಾರ್ಯಕ್ರಮ\s*:?))?[\s,.:;—–\-/|]+")
_WS_RE = re.compile(r"\s+")
_LEADING_EN_PREP_RE = re.compile(r"^(?:(?:in|at|on|for|from|this|the|a|an)\s+)+$", re.IGNORECASE)
_GENERIC_CONFLICT_TERMS = frozenset({"schedule", "ಕಾರ್ಯಕ್ರಮಗಳು", "program", "programs", "ಕಾರ್ಯಕ್ರಮ"})


@dataclass(frozen=True)
class _ProgramSpec:
    kn: str
    en: str
    rom: str
    kn_prefixes: tuple[str, ...]
    canonical_key: tuple[str, str]
    terms_by_lang: dict[str, tuple[str, ...]]


def _norm_compare(text: str) -> str:
    return _TRAILING_PUNCT_RE.sub("", _WS_RE.sub(" ", text.strip())).casefold()


def _build_program_spec(entry: dict[str, Any]) -> _ProgramSpec | None:
    title = entry.get("title") if isinstance(entry.get("title"), dict) else {}
    kn = str(title.get("kn") or "").strip()
    en = str(title.get("en") or "").strip()
    rom = str(title.get("rom") or "").strip()
    if not (kn or en or rom):
        return None
    kn_prefixes = tuple(str(p).strip() for p in (entry.get("cleanup_kn_prefixes") or []) if str(p).strip())
    kn_terms = tuple(sorted({t for t in (kn, *kn_prefixes) if t}, key=len, reverse=True))
    en_terms = (en,) if en else ()
    rom_terms = (rom,) if rom else ()
    return _ProgramSpec(
        kn=kn,
        en=en,
        rom=rom,
        kn_prefixes=kn_prefixes,
        canonical_key=(_norm_compare(kn), _norm_compare(en)),
        terms_by_lang={"kn": kn_terms, "en": en_terms, "rom": rom_terms},
    )


def _extract_slot_transcript_text(
    prog: dict[str, Any],
    heading_map: dict[str, str],
    sub_map: dict[str, str],
    lang_key: str,
) -> str:
    explicit_sub = str(sub_map.get(lang_key) or "").strip()
    if explicit_sub:
        return explicit_sub
    raw = str(prog.get(lang_key) or "").strip()
    if "\n" in raw:
        _head, _, rest = raw.partition("\n")
        return rest.strip()
    existing_head = str(heading_map.get(lang_key) or "").strip()
    if existing_head and _norm_compare(raw) == _norm_compare(existing_head):
        return ""
    return raw


def _match_term_in_text(text: str, term: str) -> tuple[bool, int] | None:
    norm_text = _WS_RE.sub(" ", text.strip()).casefold()
    norm_term = _WS_RE.sub(" ", term.strip()).casefold()
    if not norm_text or len(norm_term) < 4:
        return None
    pattern = (
        r"(?:^|[\s,.:;—–\-/|\"'()«»])"
        + re.escape(norm_term)
        + r"(?=$|[\s,.:;—–\-/|\"'()«»]|ದಲ್ಲಿ|ಯಲ್ಲಿ|ಗಳನ್ನು|ಗಳು|ಗಳ)"
    )
    match = re.search(pattern, norm_text)
    if not match:
        return None
    start = match.start()
    if start > 0 and norm_text[start] not in norm_term[:1]:
        start += 1
    prefix = norm_text[:start]
    is_leading = start == 0 or bool(_LEADING_EN_PREP_RE.match(prefix))
    return (is_leading, len(norm_term))


def _spec_matches_transcript(
    spec: _ProgramSpec,
    transcripts: dict[str, str],
    *,
    allow_generic: bool = True,
) -> tuple[bool, int] | None:
    best: tuple[bool, int] | None = None
    for lang_key in ("kn", "en", "rom"):
        text = transcripts.get(lang_key, "")
        if not text:
            continue
        for term in spec.terms_by_lang.get(lang_key, ()):
            if not allow_generic and _norm_compare(term) in _GENERIC_CONFLICT_TERMS:
                continue
            hit = _match_term_in_text(text, term)
            if hit is not None and (best is None or hit > best):
                best = hit
    return best


def _resolve_effective_program(
    configured_spec: _ProgramSpec,
    all_specs: list[_ProgramSpec],
    existing: dict[str, Any],
) -> _ProgramSpec:
    """Keep the configured slot program unless the transcript explicitly names a different known program."""
    if existing.get("expected_from_schedule"):
        return configured_spec
    prog = existing.get("program") if isinstance(existing.get("program"), dict) else {}
    heading_map = existing.get("heading") if isinstance(existing.get("heading"), dict) else {}
    sub_map = existing.get("subheading") if isinstance(existing.get("subheading"), dict) else {}
    transcripts = {
        lang_key: _extract_slot_transcript_text(prog, heading_map, sub_map, lang_key)
        for lang_key in ("kn", "en", "rom")
    }
    if not any(transcripts.values()):
        return configured_spec
    if _spec_matches_transcript(configured_spec, transcripts, allow_generic=True) is not None:
        return configured_spec

    best_spec: _ProgramSpec | None = None
    best_score: tuple[bool, int] | None = None
    for candidate in all_specs:
        if candidate.canonical_key == configured_spec.canonical_key:
            continue
        score = _spec_matches_transcript(candidate, transcripts, allow_generic=False)
        if score is None:
            continue
        is_leading, _length = score
        # Require a leading program name when the slot already had a heading stripped into subheading
        # (prevents trailing mentions like "..., ರೈತರಿಗೆ ಸಲಹೆಗಳು." from overriding the actual show).
        if heading_map and not is_leading:
            continue
        if best_score is None or score > best_score:
            best_score = score
            best_spec = candidate
    return best_spec or configured_spec


def _merge_regular_title_and_transcript(
    yaml_title: str,
    existing_text: str,
    *,
    extra_prefixes: list[str] | tuple[str, ...] = (),
    existing_subheading: str = "",
) -> tuple[str, str]:
    """Return `(heading, subheading)` using `yaml_title` as heading and transcript details as subheading."""
    title = yaml_title.strip()
    existing = str(existing_text or "").strip()
    explicit_sub = str(existing_subheading or "").strip()
    if not title:
        if "\n" in existing:
            first, _, rest = existing.partition("\n")
            return first.strip(), explicit_sub or rest.strip()
        return existing, explicit_sub

    # Start from any explicit subheading or inline `\n`-separated transcript detail.
    if "\n" in existing:
        _first, _, rest = existing.partition("\n")
        candidate_sub = explicit_sub or rest.strip()
    elif explicit_sub:
        candidate_sub = explicit_sub
    else:
        candidate_sub = existing

    if not candidate_sub or _norm_compare(candidate_sub) == _norm_compare(title):
        return title, ""

    candidates = [title, *[str(p).strip() for p in extra_prefixes if str(p).strip()]]
    candidates.sort(key=len, reverse=True)
    lower_sub = candidate_sub.casefold()
    for prefix in candidates:
        lower_prefix = prefix.casefold()
        if lower_sub.startswith(lower_prefix):
            tail = candidate_sub[len(prefix) :]
            if not tail.strip():
                return title, ""
            if _LEADING_SEP_RE.match(tail):
                cleaned_tail = _LEADING_SEP_RE.sub("", tail).strip()
                if not cleaned_tail or _norm_compare(cleaned_tail) == _norm_compare(title):
                    return title, ""
                return title, cleaned_tail

    return title, candidate_sub


def load_station_regular_programs(regular_programs_dir: Path | None, station_id: str) -> list[dict[str, Any]]:
    """Load configured regular program entries from `config/regular_programs/<station_id>.yaml`."""
    if regular_programs_dir is None:
        return []
    path = Path(regular_programs_dir) / f"{station_id}.yaml"
    if not path.is_file():
        return []
    raw = load_yaml_mapping(path)
    entries = raw.get("programs")
    return [e for e in entries if isinstance(e, dict)] if isinstance(entries, list) else []


def _expand_entry_times(raw_time: Any) -> list[tuple[str, str | None]]:
    items = [raw_time] if isinstance(raw_time, str) else (raw_time if isinstance(raw_time, list) else [])
    specs: list[tuple[str, str | None]] = []
    for item in items:
        parsed = parse_time_slot_spec(str(item))
        if parsed is not None:
            specs.append(parsed)
    return specs


def apply_configured_regular_programs(
    days: dict[str, dict[str, Any]] | list[dict[str, Any]],
    configured: list[dict[str, Any]],
    *,
    inject_missing: bool = True,
) -> None:
    """Use YAML regular titles as headings (keeping transcript details in subheadings) and optionally inject missing slots."""
    if not configured or not days:
        return

    day_items: list[tuple[str, dict[str, Any]]] = []
    if isinstance(days, dict):
        day_items = [(str(k), v) for k, v in days.items() if isinstance(v, dict)]
    elif isinstance(days, list):
        day_items = [(str(d.get("date") or ""), d) for d in days if isinstance(d, dict)]

    all_specs: list[_ProgramSpec] = []
    seen_canonical: set[tuple[str, str]] = set()
    for entry in configured:
        spec = _build_program_spec(entry)
        if spec is not None and spec.canonical_key not in seen_canonical:
            seen_canonical.add(spec.canonical_key)
            all_specs.append(spec)

    for iso_day, day_obj in day_items:
        try:
            weekday = _WEEKDAY_NAMES[date.fromisoformat(iso_day).weekday()]
        except ValueError:
            weekday = ""
        slots: list[dict[str, Any]] = day_obj.setdefault("slots", [])
        by_time = {str(s.get("time") or ""): s for s in slots}

        for entry in configured:
            allowed_days = entry.get("days")
            if isinstance(allowed_days, list) and allowed_days and weekday and weekday not in allowed_days:
                continue
            configured_spec = _build_program_spec(entry)
            if configured_spec is None:
                continue

            for hhmm, end_hhmm in _expand_entry_times(entry.get("time")):
                slot_min = hhmm_to_minutes(hhmm)
                if slot_min is None:
                    continue
                existing = by_time.get(hhmm)
                if existing is not None:
                    effective_spec = _resolve_effective_program(configured_spec, all_specs, existing)
                    prog = existing.setdefault("program", {"kn": "", "en": "", "rom": ""})
                    heading_dict = existing.get("heading")
                    heading_map: dict[str, str] = dict(heading_dict) if isinstance(heading_dict, dict) else {}
                    sub_dict = existing.get("subheading")
                    sub_map: dict[str, str] = dict(sub_dict) if isinstance(sub_dict, dict) else {}

                    for lang_key, yaml_val, prefixes in (
                        ("kn", effective_spec.kn, effective_spec.kn_prefixes),
                        ("en", effective_spec.en, ()),
                        ("rom", effective_spec.rom, ()),
                    ):
                        if not yaml_val:
                            continue
                        head, sub = _merge_regular_title_and_transcript(
                            yaml_val,
                            str(prog.get(lang_key) or ""),
                            extra_prefixes=prefixes,
                            existing_subheading=str(sub_map.get(lang_key) or ""),
                        )
                        prog[lang_key] = f"{head}\n{sub}" if sub else head
                        heading_map[lang_key] = head
                        if sub:
                            sub_map[lang_key] = sub
                        else:
                            sub_map.pop(lang_key, None)

                    if heading_map:
                        existing["heading"] = heading_map
                    if sub_map:
                        existing["subheading"] = sub_map
                    if effective_spec.kn or effective_spec.en:
                        existing["configured_program_tag"] = effective_spec.kn or effective_spec.en
                    if end_hhmm:
                        existing["end_time"] = end_hhmm
                elif inject_missing:
                    new_slot: dict[str, Any] = {
                        "time": hhmm,
                        "period": period_from_minutes(slot_min),
                        "time_kn": "",
                        "program": {
                            "kn": configured_spec.kn,
                            "en": configured_spec.en,
                            "rom": configured_spec.rom,
                        },
                        "title_unverified": False,
                        "configured_program_tag": configured_spec.kn or configured_spec.en,
                        "expected_from_schedule": True,
                        "sources": [],
                        "has_conflict": False,
                        "conflicts": [],
                        "archived": False,
                        "archive_coverage": "missing",
                        "archive_files": [],
                    }
                    if end_hhmm:
                        new_slot["end_time"] = end_hhmm
                    slots.append(new_slot)
                    by_time[hhmm] = new_slot

        if inject_missing:
            slots.sort(key=lambda s: s["time"])


def detect_regular_program_clusters(
    days: dict[str, dict[str, Any]],
    *,
    min_days: int = 2,
) -> list[dict[str, Any]]:
    """Group recurring `(time, title)` slots appearing on at least `min_days` distinct dates."""
    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for iso_day, day_obj in sorted(days.items()):
        for slot in day_obj.get("slots") or []:
            hhmm = str(slot.get("time") or "").strip()
            prog = slot.get("program") or {}
            kn = str(prog.get("kn") or "").strip()
            en = str(prog.get("en") or "").strip()
            rom = str(prog.get("rom") or "").strip()
            if not hhmm or slot.get("unscheduled") or en.startswith("Broadcast ("):
                continue
            label_key = (str(slot.get("configured_program_tag") or kn or en)).split()[0].lower()
            if not label_key:
                continue
            bkey = (hhmm, label_key)
            entry = buckets.setdefault(
                bkey,
                {
                    "time": hhmm,
                    "program": {"kn": kn, "en": en, "rom": rom},
                    "dates": [],
                    "days_count": 0,
                },
            )
            if iso_day not in entry["dates"]:
                entry["dates"].append(iso_day)
                entry["days_count"] += 1
            for lang, val in (("kn", kn), ("en", en), ("rom", rom)):
                if not entry["program"][lang] and val:
                    entry["program"][lang] = val

    clusters = [b for b in buckets.values() if b["days_count"] >= min_days]
    clusters.sort(key=lambda c: (c["time"], -c["days_count"]))
    return clusters
