"""Schedule extraction stage: builds `web/data/stations.json` and `web/data/<station_id>.json`."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.exceptions import ValidationError

from .extractor import (
    apply_configured_regular_programs,
    attach_archive_coverage,
    detect_regular_program_clusters,
    extract_station_transcript_days,
    index_archive_files,
    load_station_regular_programs,
    period_from_minutes,
)
from .models import BulletinWindow, ExtractResult

_LOG = logging.getLogger(__name__)


def extract_schedules(
    *,
    transcripts_dir: Path,
    archive_dir: Path,
    output_web_dir: Path,
    station_config_path: Path,
    program_headings_path: Path,
    readonly_legacy_prefix: Path,
    regular_programs_dir: Path | None = None,
    bulletin_windows_by_station: dict[str, tuple[BulletinWindow, ...]] | None = None,
    bulletin_tolerance_minutes: int = 20,
    chunk_duration_min: int = 15,
    stations_filter: list[str] | None = None,
    apply: bool = False,
) -> ExtractResult:
    """Build `web/data/*.json` from bulletin transcripts + archive files + YAML configs."""
    resolved_web = Path(output_web_dir).resolve()
    resolved_legacy = Path(readonly_legacy_prefix).resolve()
    if apply and resolved_web.is_relative_to(resolved_legacy):
        raise ValidationError(
            f"Refusing to write extracted schedules into read-only legacy directory ({resolved_legacy}). "
            "Switch paths.web_dir in config/app.yaml to ./web before running `extract --apply`."
        )

    stations_raw = load_yaml_mapping(station_config_path).get("stations")
    stations_cfg = stations_raw if isinstance(stations_raw, dict) else {}
    aliases = _load_heading_aliases(program_headings_path)
    archive_index = index_archive_files(archive_dir)

    allowed = set(stations_filter) if stations_filter else None
    data_dir = resolved_web / "data"
    manifest_entries: list[dict[str, Any]] = []
    written_stations: list[str] = []
    total_days = 0
    total_slots = 0
    generated_at = datetime.now(timezone.utc).isoformat()

    for station_id, meta in stations_cfg.items():
        if not isinstance(station_id, str) or not isinstance(meta, dict):
            continue
        if allowed is not None and station_id not in allowed:
            continue

        st_windows: tuple[BulletinWindow, ...] | None = None
        if bulletin_windows_by_station is not None:
            if station_id in bulletin_windows_by_station:
                st_windows = bulletin_windows_by_station[station_id]
            elif "default" in bulletin_windows_by_station:
                st_windows = bulletin_windows_by_station["default"]

        days_map, files_processed = extract_station_transcript_days(
            station_id=station_id,
            transcripts_dir=transcripts_dir,
            aliases=aliases,
            bulletin_windows=st_windows,
            tolerance_min=bulletin_tolerance_minutes,
        )

        # Ensure every archive day exists so regular programs / audio-only slots can attach.
        archive_by_day = archive_index.get(station_id, {})
        for iso_day in archive_by_day:
            days_map.setdefault(iso_day, {"date": iso_day, "slots": []})

        configured_regulars = load_station_regular_programs(regular_programs_dir, station_id)
        apply_configured_regular_programs(days_map, configured_regulars)

        # Attach archive coverage; only fall back to `Broadcast (HH:MM)` if a day has neither
        # parsed bulletin slots nor configured regular-program slots.
        for iso_day, recordings in sorted(archive_by_day.items()):
            day_obj = days_map[iso_day]
            slots = day_obj["slots"]
            if not slots:
                for chunk_min, rel_path in recordings:
                    c_min = chunk_min if chunk_min is not None else 0
                    hhmm = f"{c_min // 60:02d}:{c_min % 60:02d}"
                    slots.append({
                        "time": hhmm,
                        "period": period_from_minutes(c_min),
                        "time_kn": "",
                        "program": {"kn": f"ಪ್ರಸಾರ ({hhmm})", "en": f"Broadcast ({hhmm})", "rom": ""},
                        "title_unverified": True,
                        "expected_from_schedule": False,
                        "sources": [],
                        "has_conflict": False,
                        "conflicts": [],
                        "archived": True,
                        "archive_coverage": "full",
                        "archive_files": [rel_path],
                    })
                slots.sort(key=lambda s: s["time"])
            else:
                attach_archive_coverage(slots, recordings, chunk_duration_min=chunk_duration_min)

        days_map = dict(sorted(days_map.items()))
        regular_clusters = detect_regular_program_clusters(days_map)
        day_count = len(days_map)
        slot_count = sum(len(d.get("slots") or []) for d in days_map.values())
        total_days += day_count
        total_slots += slot_count

        station_payload = {
            "station": {
                "id": station_id,
                "name": str(meta.get("display_name") or station_id),
                "name_kn": str(meta.get("name_kn") or ""),
                "city": str(meta.get("city") or ""),
                "city_kn": str(meta.get("city_kn") or ""),
            },
            "generated_at": generated_at,
            "files_processed": files_processed,
            "total_slots": slot_count,
            "conflict_count": 0,
            "regular_programs": regular_clusters,
            "days": days_map,
        }

        if apply:
            _atomic_write_json(data_dir / f"{station_id}.json", station_payload)
        written_stations.append(station_id)
        manifest_entries.append({
            "id": station_id,
            "name": str(meta.get("display_name") or station_id),
            "name_kn": str(meta.get("name_kn") or ""),
            "city": str(meta.get("city") or ""),
            "city_kn": str(meta.get("city_kn") or ""),
            "icon": str(meta.get("icon") or ""),
            "icon_kn": str(meta.get("icon_kn") or ""),
            "icon_svg": str(meta.get("icon_svg") or ""),
            "live_stream_url": str(meta.get("live_stream_url") or ""),
            "file": f"data/{station_id}.json",
            "days_count": day_count,
            "total_slots": slot_count,
        })

    if apply and allowed is None:
        _atomic_write_json(data_dir / "stations.json", {"stations": manifest_entries})

    return ExtractResult(
        apply=apply,
        output_dir=data_dir,
        stations_written=written_stations,
        total_days=total_days,
        total_slots=total_slots,
    )


def _load_heading_aliases(program_headings_path: Path) -> dict[str, str]:
    raw = load_yaml_mapping(program_headings_path).get("common_program_headings")
    aliases: dict[str, str] = {}
    if isinstance(raw, dict):
        for canonical, variants in raw.items():
            clean = str(canonical).strip()
            if not clean:
                continue
            if isinstance(variants, list):
                for v in variants:
                    vt = str(v).strip()
                    if vt:
                        aliases[vt] = clean
    return aliases


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    _LOG.debug("Wrote %s", path)
