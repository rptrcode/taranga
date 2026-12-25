"""Regular-program YAML injection (`expected_from_schedule`) and recurring cluster detection."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from app.core.config import load_yaml_mapping

from .time_parser import hhmm_to_minutes, period_from_minutes

_WEEKDAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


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


def _expand_entry_times(raw_time: Any) -> list[str]:
    if isinstance(raw_time, str):
        return [raw_time.strip()] if hhmm_to_minutes(raw_time.strip()) is not None else []
    if isinstance(raw_time, list):
        return [str(t).strip() for t in raw_time if hhmm_to_minutes(str(t).strip()) is not None]
    return []


def apply_configured_regular_programs(
    days: dict[str, dict[str, Any]],
    configured: list[dict[str, Any]],
) -> None:
    """Enrich matching slots and inject missing `expected_from_schedule` slots for every known day."""
    if not configured or not days:
        return

    for iso_day, day_obj in days.items():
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

            for hhmm in _expand_entry_times(entry.get("time")):
                slot_min = hhmm_to_minutes(hhmm)
                if slot_min is None:
                    continue
                existing = by_time.get(hhmm)
                if existing is not None:
                    prog = existing.setdefault("program", {"kn": "", "en": "", "rom": ""})
                    if not prog.get("kn") and kn:
                        prog["kn"] = kn
                    if not prog.get("en") and en:
                        prog["en"] = en
                    if not prog.get("rom") and rom:
                        prog["rom"] = rom
                    if kn and not existing.get("configured_program_tag"):
                        existing["configured_program_tag"] = kn
                else:
                    new_slot = {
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
                    slots.append(new_slot)
                    by_time[hhmm] = new_slot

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
