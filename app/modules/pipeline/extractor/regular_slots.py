"""Regular-program YAML injection (`expected_from_schedule`) and recurring cluster detection."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import Any

from app.core.config import load_yaml_mapping

from .time_parser import hhmm_to_minutes, parse_time_slot_spec, period_from_minutes

_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_TRAILING_PUNCT_RE = re.compile(r"[\s.,:;—–\-/|]+$")
_LEADING_SEP_RE = re.compile(r"^(?:ದಲ್ಲಿ|ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ|ಕಾರ್ಯಕ್ರಮ\s*:?)?[\s,.:;—–\-/|]+")


def _norm_compare(text: str) -> str:
    return _TRAILING_PUNCT_RE.sub("", re.sub(r"\s+", " ", text.strip())).casefold()


def _merge_regular_title_and_transcript(
    yaml_title: str,
    existing_text: str,
    *,
    extra_prefixes: list[str] | tuple[str, ...] = (),
) -> str:
    """Use `yaml_title` as heading and `existing_text` transcription details as `\\n`-separated subheading."""
    title = yaml_title.strip()
    existing = str(existing_text or "").strip()
    if not title:
        return existing
    if not existing:
        return title

    if "\n" in existing:
        _first, _, rest = existing.partition("\n")
        sub = rest.strip()
        return f"{title}\n{sub}" if sub else title

    if _norm_compare(existing) == _norm_compare(title):
        return title

    candidates = [title, *[str(p).strip() for p in extra_prefixes if str(p).strip()]]
    candidates.sort(key=len, reverse=True)
    lower_existing = existing.casefold()
    for prefix in candidates:
        lower_prefix = prefix.casefold()
        if lower_existing.startswith(lower_prefix):
            tail = existing[len(prefix) :]
            if not tail.strip():
                return title
            cleaned_tail = _LEADING_SEP_RE.sub("", tail).strip()
            if cleaned_tail != tail.strip():
                return f"{title}\n{cleaned_tail}" if cleaned_tail else title

    return f"{title}\n{existing}"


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
            title = entry.get("title") if isinstance(entry.get("title"), dict) else {}
            kn = str(title.get("kn") or "").strip()
            en = str(title.get("en") or "").strip()
            rom = str(title.get("rom") or "").strip()
            if not (kn or en or rom):
                continue
            kn_prefixes = [str(p).strip() for p in (entry.get("cleanup_kn_prefixes") or []) if str(p).strip()]

            for hhmm, end_hhmm in _expand_entry_times(entry.get("time")):
                slot_min = hhmm_to_minutes(hhmm)
                if slot_min is None:
                    continue
                existing = by_time.get(hhmm)
                if existing is not None:
                    prog = existing.setdefault("program", {"kn": "", "en": "", "rom": ""})
                    if kn:
                        prog["kn"] = _merge_regular_title_and_transcript(
                            kn,
                            str(prog.get("kn") or ""),
                            extra_prefixes=kn_prefixes,
                        )
                    if en:
                        prog["en"] = _merge_regular_title_and_transcript(en, str(prog.get("en") or ""))
                    if rom:
                        prog["rom"] = _merge_regular_title_and_transcript(rom, str(prog.get("rom") or ""))
                    if kn or en:
                        existing["configured_program_tag"] = kn or en
                    if end_hhmm:
                        existing["end_time"] = end_hhmm
                elif inject_missing:
                    new_slot: dict[str, Any] = {
                        "time": hhmm,
                        "period": period_from_minutes(slot_min),
                        "time_kn": "",
                        "program": {"kn": kn, "en": en, "rom": rom},
                        "title_unverified": False,
                        "configured_program_tag": kn or en,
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
            if not hhmm or en.startswith("Broadcast ("):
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
