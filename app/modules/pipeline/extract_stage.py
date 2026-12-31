"""Schedule extraction stage: builds `web/data/stations.json` and `web/data/<station_id>.json`."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.exceptions import ValidationError
from app.core.syndication import SyndicatedCatalog, load_syndicated_catalog

from .extractor import (
    apply_configured_regular_programs,
    attach_archive_coverage,
    build_station_alias_map,
    build_unscheduled_slots,
    detect_regular_program_clusters,
    extract_station_transcript_days,
    index_archive_files,
    load_station_regular_programs,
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
    station_aliases = build_station_alias_map(stations_cfg)
    ui_strings = load_yaml_mapping(station_config_path.parent / "ui_strings.yaml")
    kn_strings = ui_strings.get("kn") if isinstance(ui_strings.get("kn"), dict) else {}
    en_strings = ui_strings.get("en") if isinstance(ui_strings.get("en"), dict) else {}
    unsched_title_kn = str(kn_strings.get("unscheduled_recording_title") or "ಧ್ವನಿಮುದ್ರಿತ ಕಾರ್ಯಕ್ರಮ")
    unsched_title_en = str(en_strings.get("unscheduled_recording_title") or "Recorded Broadcast")
    syndicated_catalog = load_syndicated_catalog(station_config_path.parent / "syndicated_programs.yaml")
    aliases = _load_heading_aliases(program_headings_path)
    archive_index = index_archive_files(archive_dir, station_aliases=station_aliases)

    allowed = set(stations_filter) if stations_filter else None
    data_dir = resolved_web / "data"
    manifest_entries: list[dict[str, Any]] = []
    written_stations: list[str] = []
    total_days = 0
    total_slots = 0
    generated_at = datetime.now(timezone.utc).isoformat()

    # Pass 1: Extract each station's schedule days, attach local archive coverage, and stamp syndicated_id.
    built_stations: list[tuple[str, dict[str, Any], dict[str, dict[str, Any]], int]] = []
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

        # Attach archive coverage to scheduled slots, and group any remaining unmatched
        # recordings (full-day for bulletin-less stations, or partial-day schedule gaps)
        # into clean hourly `unscheduled: True` slots.
        for iso_day, recordings in sorted(archive_by_day.items()):
            day_obj = days_map[iso_day]
            slots = day_obj["slots"]
            unmatched = attach_archive_coverage(slots, recordings, chunk_duration_min=chunk_duration_min)
            if unmatched:
                slots.extend(
                    build_unscheduled_slots(
                        unmatched,
                        chunk_duration_min=chunk_duration_min,
                        title_kn=unsched_title_kn,
                        title_en=unsched_title_en,
                    )
                )
                slots.sort(key=lambda s: s["time"])

        _stamp_syndicated_ids(days_map, syndicated_catalog)
        days_map = dict(sorted(days_map.items()))
        built_stations.append((station_id, meta, days_map, files_processed))

    # Pass 2: Cross-station subheading enrichment and audio fallback for syndicated broadcasts.
    _apply_syndicated_cross_station_enrichment(
        [(st_id, days_map) for st_id, _meta, days_map, _fp in built_stations],
        syndicated_catalog,
    )

    for station_id, meta, days_map, files_processed in built_stations:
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


def _stamp_syndicated_ids(
    days_map: dict[str, dict[str, Any]],
    catalog: SyndicatedCatalog,
) -> None:
    if not catalog.key_to_id:
        return
    for day_obj in days_map.values():
        for slot in day_obj.get("slots") or []:
            if not isinstance(slot, dict) or slot.get("unscheduled"):
                continue
            heading = slot.get("heading") if isinstance(slot.get("heading"), dict) else {}
            prog = slot.get("program") if isinstance(slot.get("program"), dict) else {}
            syn_id = catalog.resolve_id(
                title_kn=str(heading.get("kn") or prog.get("kn") or ""),
                title_en=str(heading.get("en") or prog.get("en") or ""),
                configured_tag=str(slot.get("configured_program_tag") or ""),
            )
            if syn_id:
                slot["syndicated_id"] = syn_id


def _apply_syndicated_cross_station_enrichment(
    station_days: list[tuple[str, dict[str, dict[str, Any]]]],
    catalog: SyndicatedCatalog,
) -> None:
    """Enrich missing subheadings and attach fallback audio across sibling syndicated slots."""
    if len(station_days) < 2 or not catalog.key_to_id:
        return

    grouped: dict[tuple[str, str, str], list[tuple[str, dict[str, Any]]]] = {}
    for station_id, days_map in station_days:
        for iso_day, day_obj in days_map.items():
            for slot in day_obj.get("slots") or []:
                syn_id = slot.get("syndicated_id") if isinstance(slot, dict) else None
                t = str(slot.get("time") or "").strip() if isinstance(slot, dict) else ""
                if syn_id and t:
                    grouped.setdefault((str(syn_id), iso_day, t), []).append((station_id, slot))

    for (syn_id, _iso_day, _t), siblings in grouped.items():
        if len(siblings) < 2:
            continue

        # 1. Pick richest non-empty subheading per language from siblings.
        best_sub: dict[str, str] = {"kn": "", "en": ""}
        for _st_id, sl in siblings:
            sub = sl.get("subheading") if isinstance(sl.get("subheading"), dict) else {}
            for lang in ("kn", "en"):
                val = str(sub.get(lang) or "").strip()
                if len(val) > len(best_sub[lang]):
                    best_sub[lang] = val

        if best_sub["kn"] or best_sub["en"]:
            for _st_id, sl in siblings:
                sub = sl.get("subheading") if isinstance(sl.get("subheading"), dict) else {}
                updated = False
                new_sub = dict(sub)
                for lang in ("kn", "en"):
                    if not str(new_sub.get(lang) or "").strip() and best_sub[lang]:
                        new_sub[lang] = best_sub[lang]
                        updated = True
                if updated:
                    sl["subheading"] = new_sub

        # 2. Pick best healthy sibling recording for any sibling missing local audio.
        donors = [
            (st_id, sl)
            for st_id, sl in siblings
            if sl.get("archive_files") and not sl.get("fallback_station")
        ]
        if not donors:
            continue
        donors.sort(
            key=lambda pair: (
                0 if pair[1].get("archive_coverage") == "full" else 1,
                catalog.station_rank(syn_id, pair[0]),
            )
        )
        donor_station, donor_slot = donors[0]
        donor_files = list(donor_slot.get("archive_files") or [])
        donor_cov = str(donor_slot.get("archive_coverage") or "full")

        for st_id, sl in siblings:
            if st_id == donor_station or sl.get("archive_files"):
                continue
            sl["archive_files"] = list(donor_files)
            sl["archived"] = True
            sl["archive_coverage"] = donor_cov
            sl["fallback_station"] = donor_station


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
