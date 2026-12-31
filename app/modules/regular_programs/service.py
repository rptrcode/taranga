"""Pure read-only domain service for YAML-driven recurring shows and automatic episode tags."""

from __future__ import annotations

from typing import Any

from app.core.syndication import load_syndicated_catalog

from .interfaces import (
    RegularCatalogProviderProtocol,
    RegularScheduleProviderProtocol,
)
from .models import (
    RegularScheduleCorpus,
    RegularScheduleSlot,
    apply_regular_title_parts,
    cleanup_title_matches,
    date_to_weekday,
    normalize_tag,
    regular_titles_match,
)

_WEEKDAY_ORDER: tuple[str, ...] = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def _ordered_weekdays(raw_days: set[str]) -> list[str]:
    """Return weekday names in canonical Monday-Sunday order."""
    return [day for day in _WEEKDAY_ORDER if day in raw_days]


def _observed_weekdays(
    station_id: str,
    clock: str,
    dates: list[str],
    slots_by_key: dict[str, RegularScheduleSlot],
) -> list[str]:
    """Derive canonical Monday-Sunday weekdays from an auto-detected show's airing dates."""
    found: set[str] = set()
    for day in dates:
        slot = slots_by_key.get(f"{station_id}|{day}|{clock}")
        wday = slot.weekday if slot and slot.weekday else date_to_weekday(day)
        if wday:
            found.add(wday)
    return _ordered_weekdays(found)


def _merge_unique_tags(*tag_groups: tuple[str, ...] | list[str]) -> list[str]:
    """Merge multiple tag iterables preserving order and first-seen casing."""
    deduped: dict[str, str] = {}
    for group in tag_groups:
        for raw in group:
            clean = normalize_tag(raw)
            if clean:
                deduped.setdefault(clean.lower(), clean)
    return list(deduped.values())


def _catalog_entry_matches_slot(entry: dict[str, Any], slot: RegularScheduleSlot) -> bool:
    """Return True when a station's YAML catalog entry matches a broadcast slot."""
    if entry["slot_time"] != slot.slot_time:
        return False
    weekdays: set[str] = entry["weekdays"]
    if weekdays and slot.weekday not in weekdays:
        return False
    if cleanup_title_matches(
        {"program_kn": slot.program_kn, "program_en": slot.program_en},
        entry,
    ):
        return True
    return regular_titles_match(slot.program_dict, entry["program"])


def _suggestion_program(suggestion: dict[str, Any]) -> dict[str, str]:
    """Extract normalized `{kn, en, rom}` dict from a regular_programs cluster (`program` or `title`)."""
    raw = suggestion.get("program")
    if not isinstance(raw, dict) or not any(str(raw.get(k) or "").strip() for k in ("kn", "en", "rom")):
        raw = suggestion.get("title")
    if not isinstance(raw, dict):
        return {}
    return {
        "kn": str(raw.get("kn") or "").strip(),
        "en": str(raw.get("en") or "").strip(),
        "rom": str(raw.get("rom") or "").strip(),
    }


def _catalog_entry_matches_suggestion(entry: dict[str, Any], suggestion: dict[str, Any]) -> bool:
    """Return True when a YAML catalog entry covers an auto-detected regular_programs cluster."""
    if entry["slot_time"] != str(suggestion.get("time") or ""):
        return False
    prog = _suggestion_program(suggestion)
    if cleanup_title_matches(
        {"program_kn": prog.get("kn", ""), "program_en": prog.get("en", "")},
        entry,
    ):
        return True
    return regular_titles_match(prog, entry["program"])


class RegularProgramsService:
    """Resolves recurring shows and automatic episode tags declaratively from YAML + schedules."""

    def __init__(
        self,
        schedule_provider: RegularScheduleProviderProtocol,
        catalog_provider: RegularCatalogProviderProtocol,
    ) -> None:
        self._schedule = schedule_provider
        self._catalog = catalog_provider

    @staticmethod
    def _build_catalog_groups(
        catalog: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]],
    ) -> dict[str, list[dict[str, Any]]]:
        """Collapse daily + multi-weekday YAML slot items into one logical show per (time, title)."""
        by_station: dict[str, list[dict[str, Any]]] = {}
        for station_id, (daily, weekly) in catalog.items():
            grouped: dict[tuple[str, str, str, str], dict[str, Any]] = {}
            for raw_item in daily + weekly:
                clock = str(raw_item.get("slot_time") or "")
                kn = str(raw_item.get("kn") or "").strip()
                en = str(raw_item.get("en") or "").strip()
                rom = str(raw_item.get("rom") or "").strip()
                if not clock or not (kn or en or rom):
                    continue
                key = (clock, kn, en, rom)
                entry = grouped.get(key)
                if entry is None:
                    entry = {
                        "station_id": station_id,
                        "slot_time": clock,
                        "kn": kn,
                        "en": en,
                        "rom": rom,
                        "program": {"kn": kn, "en": en, "rom": rom},
                        "cleanup_kn_prefixes": set(raw_item.get("cleanup_kn_prefixes") or ()),
                        "weekdays": set(),
                        "has_daily": False,
                        "tags": [],
                        "matched_dates": set(),
                        "recorded_dates": set(),
                    }
                    grouped[key] = entry
                else:
                    entry["cleanup_kn_prefixes"].update(raw_item.get("cleanup_kn_prefixes") or ())

                wday = str(raw_item.get("weekday") or "").strip()
                if wday:
                    entry["weekdays"].add(wday)
                else:
                    entry["has_daily"] = True

                raw_tags = raw_item.get("tags") or ()
                entry["tags"] = _merge_unique_tags(entry["tags"], raw_tags)

            station_entries: list[dict[str, Any]] = []
            for entry in grouped.values():
                if entry["has_daily"]:
                    entry["weekdays"] = set()
                entry["cleanup_kn_prefixes"] = tuple(sorted(entry["cleanup_kn_prefixes"]))
                station_entries.append(entry)
            if station_entries:
                by_station[station_id] = station_entries
        return by_station

    def _resolve_all(
        self,
        corpus: RegularScheduleCorpus,
    ) -> tuple[
        dict[str, list[dict[str, Any]]],
        dict[str, dict[str, str]],
        dict[str, dict[str, dict[str, str]]],
        dict[str, list[str]],
    ]:
        """Resolve YAML catalog shows, unmatched detected clusters, episode overrides, and tags."""
        catalog = self._catalog.load_station_slots()
        catalog_by_station = self._build_catalog_groups(catalog)
        excluded_titles = self._catalog.load_excluded_auto_detected_titles()
        min_auto_detected_days = max(1, int(self._catalog.load_min_auto_detected_days()))

        regular_episodes: dict[str, dict[str, str]] = {}
        regular_episode_title_parts: dict[str, dict[str, dict[str, str]]] = {}
        episode_tags: dict[str, list[str]] = {}
        yaml_covered_dates: dict[tuple[str, str], set[str]] = {}

        # 1. Match broadcast slots against each station's YAML catalog entries.
        for slot in corpus.slots_by_key.values():
            station_entries = catalog_by_station.get(slot.station_id)
            if not station_entries:
                continue
            for entry in station_entries:
                if not _catalog_entry_matches_slot(entry, slot):
                    continue
                entry["matched_dates"].add(slot.schedule_date)
                if slot.archive_files:
                    entry["recorded_dates"].add(slot.schedule_date)
                yaml_covered_dates.setdefault((slot.station_id, slot.slot_time), set()).add(
                    slot.schedule_date
                )
                title_parts = {
                    lang: {"heading": val}
                    for lang, val in entry["program"].items()
                    if val
                }
                if title_parts and slot.key not in regular_episodes:
                    regular_episodes[slot.key] = apply_regular_title_parts(
                        slot.program_dict, title_parts
                    )
                    regular_episode_title_parts[slot.key] = title_parts
                elif slot.key not in regular_episodes:
                    regular_episodes[slot.key] = {}

                if entry["tags"]:
                    merged = _merge_unique_tags(episode_tags.get(slot.key, []), entry["tags"])
                    if merged:
                        episode_tags[slot.key] = merged

        # 2. Build per-station regular program items: YAML entries first, then unmatched detected clusters.
        items_by_station: dict[str, list[dict[str, Any]]] = {}
        all_stations = sorted(set(catalog_by_station.keys()) | set(corpus.regular_programs.keys()))

        for station_id in all_stations:
            station_items: list[dict[str, Any]] = []
            station_catalog = catalog_by_station.get(station_id, [])

            for entry in station_catalog:
                dates = sorted(entry["matched_dates"])
                recorded_dates = sorted(entry["recorded_dates"])
                title_parts = {
                    lang: {"heading": val}
                    for lang, val in entry["program"].items()
                    if val
                }
                station_items.append(
                    {
                        "station_id": station_id,
                        "time": entry["slot_time"],
                        "source_program": dict(entry["program"]),
                        "program": dict(entry["program"]),
                        "title_parts": title_parts,
                        "tags": list(entry["tags"]),
                        "dates": dates,
                        "days_count": len(dates),
                        "weekdays": _ordered_weekdays(entry["weekdays"]),
                        "recorded_dates": recorded_dates,
                        "recorded_days_count": len(recorded_dates),
                        "yaml_configured": True,
                    }
                )

            for suggestion in corpus.regular_programs.get(station_id, []):
                clock = str(suggestion.get("time") or "")
                sugg_dates = list(suggestion.get("dates") or [])
                covered = yaml_covered_dates.get((station_id, clock), set())
                if any(_catalog_entry_matches_suggestion(entry, suggestion) for entry in station_catalog):
                    continue
                if sugg_dates and all(day in covered for day in sugg_dates):
                    continue

                source_prog = _suggestion_program(suggestion)
                if not any(source_prog.values()):
                    continue
                normalized_titles = {normalize_tag(value).lower() for value in source_prog.values() if normalize_tag(value)}
                if normalized_titles.intersection(excluded_titles.get(station_id, ())):
                    continue
                days_count = int(
                    suggestion.get("days_count")
                    or suggestion.get("count")
                    or len(sugg_dates)
                )
                if days_count < min_auto_detected_days:
                    continue
                recorded_dates = [
                    day
                    for day in sugg_dates
                    if (slot := corpus.slots_by_key.get(f"{station_id}|{day}|{clock}")) is not None
                    and bool(slot.archive_files)
                ]
                station_items.append(
                    {
                        "station_id": station_id,
                        "time": clock,
                        "source_program": source_prog,
                        "program": dict(source_prog),
                        "title_parts": {},
                        "tags": [],
                        "dates": sugg_dates,
                        "days_count": days_count,
                        "weekdays": _observed_weekdays(
                            station_id,
                            clock,
                            sugg_dates,
                            corpus.slots_by_key,
                        ),
                        "recorded_dates": recorded_dates,
                        "recorded_days_count": len(recorded_dates),
                        "yaml_configured": False,
                    }
                )
                for day in sugg_dates:
                    slot_key = f"{station_id}|{day}|{clock}"
                    if slot_key in corpus.slots_by_key and slot_key not in regular_episodes:
                        regular_episodes[slot_key] = {}

            if station_items:
                items_by_station[station_id] = station_items

        return items_by_station, regular_episodes, regular_episode_title_parts, episode_tags

    def get_resolved_snapshot(self, *, hidden_tags: set[str] | None = None) -> dict[str, Any]:
        """Return resolved regular-program metadata and YAML episode tags for TagsService."""
        hidden = {normalize_tag(t).lower() for t in (hidden_tags or set()) if normalize_tag(t)}
        corpus = self._schedule.load_corpus()
        _, regular_episodes, regular_episode_title_parts, episode_tags = self._resolve_all(corpus)

        if hidden:
            redacted_episode_tags: dict[str, list[str]] = {}
            for key, tags in episode_tags.items():
                visible = [t for t in tags if t.lower() not in hidden]
                if visible:
                    redacted_episode_tags[key] = visible
            episode_tags = redacted_episode_tags

        return {
            "cleaned_regular_programs": {},
            "regular_edits": {},
            "saved_regular_programs": {},
            "regular_episodes": regular_episodes,
            "regular_episode_title_parts": regular_episode_title_parts,
            "episode_tags": episode_tags,
        }

    def list_regular_programs(
        self,
        *,
        station_id: str | None = None,
        hidden_tags: set[str] | None = None,
    ) -> dict[str, Any]:
        """Return recurring programs grouped by start time for Web UI and CLI."""
        hidden = {normalize_tag(t).lower() for t in (hidden_tags or set()) if normalize_tag(t)}
        corpus = self._schedule.load_corpus()
        items_by_station, regular_episodes, regular_episode_title_parts, _ = self._resolve_all(
            corpus
        )

        catalog = load_syndicated_catalog()
        # Index all stations carrying each (syndicated_id, time) across the full corpus.
        syn_stations_by_key: dict[tuple[str, str], set[str]] = {}
        for st_id, st_items in items_by_station.items():
            for item in st_items:
                prog = item.get("program") or {}
                syn_id = catalog.resolve_id(
                    title_kn=str(prog.get("kn") or ""),
                    title_en=str(prog.get("en") or ""),
                )
                if syn_id:
                    syn_stations_by_key.setdefault((syn_id, item["time"]), set()).add(st_id)

        target_stations = (
            [station_id.strip()]
            if station_id and station_id.strip()
            else sorted(items_by_station.keys())
        )
        single_station_mode = bool(station_id and station_id.strip())

        raw_items: list[dict[str, Any]] = []
        for st_id in target_stations:
            for item in items_by_station.get(st_id, []):
                tags = (
                    [t for t in item["tags"] if t.lower() not in hidden]
                    if hidden
                    else list(item["tags"])
                )
                prog = item.get("program") or {}
                syn_id = catalog.resolve_id(
                    title_kn=str(prog.get("kn") or ""),
                    title_en=str(prog.get("en") or ""),
                )
                siblings = sorted(
                    syn_stations_by_key.get((syn_id, item["time"]), {st_id}) if syn_id else set(),
                    key=lambda s: catalog.station_rank(syn_id, s) if syn_id else (0, s),
                )
                raw_items.append(
                    {
                        **item,
                        "tags": tags,
                        "syndicated_id": syn_id,
                        "syndicated_stations": siblings if len(siblings) > 1 else [],
                    }
                )

        if single_station_mode:
            items = raw_items
        else:
            # Deduplicate syndicated programs across stations by (syndicated_id, time).
            deduped: list[dict[str, Any]] = []
            syn_groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
            for item in raw_items:
                syn_id = item.get("syndicated_id")
                if syn_id:
                    syn_groups.setdefault((syn_id, item["time"]), []).append(item)
                else:
                    deduped.append(item)

            weekday_order = {w: i for i, w in enumerate(_WEEKDAY_ORDER)}
            for (syn_id, _clock), group in syn_groups.items():
                group.sort(
                    key=lambda it: (
                        0 if it.get("recorded_days_count", 0) > 0 else 1,
                        catalog.station_rank(syn_id, it["station_id"]),
                        -int(it.get("recorded_days_count", 0)),
                    )
                )
                primary = dict(group[0])
                all_dates = sorted({d for it in group for d in (it.get("dates") or [])}, reverse=True)
                rec_dates = sorted({d for it in group for d in (it.get("recorded_dates") or [])}, reverse=True)
                merged_weekdays = sorted(
                    {w for it in group for w in (it.get("weekdays") or [])},
                    key=lambda w: weekday_order.get(w, 99),
                )
                merged_tags_map: dict[str, str] = {}
                for it in group:
                    for t in it.get("tags") or []:
                        merged_tags_map.setdefault(t.lower(), t)
                siblings = sorted(
                    {it["station_id"] for it in group},
                    key=lambda s: catalog.station_rank(syn_id, s),
                )
                spec = catalog.specs_by_id.get(syn_id)
                if spec and (spec.title_kn or spec.title_en):
                    prog = dict(primary.get("program") or {})
                    if spec.title_kn:
                        prog["kn"] = spec.title_kn
                    if spec.title_en:
                        prog["en"] = spec.title_en
                    primary["program"] = prog
                primary["dates"] = all_dates
                primary["days_count"] = len(all_dates)
                primary["recorded_dates"] = rec_dates
                primary["recorded_days_count"] = len(rec_dates)
                primary["weekdays"] = merged_weekdays
                primary["tags"] = list(merged_tags_map.values())
                primary["syndicated_id"] = syn_id
                primary["syndicated_stations"] = siblings if len(siblings) > 1 else []
                deduped.append(primary)
            items = deduped

        items.sort(
            key=lambda item: (
                item["time"],
                item["station_id"],
                (item["program"].get("kn") or item["program"].get("en") or "").lower(),
            )
        )

        grouped_by_time: dict[str, list[dict[str, Any]]] = {}
        for item in items:
            grouped_by_time.setdefault(item["time"], []).append(item)

        return {
            "station_id": station_id.strip() if station_id else "",
            "programs": items,
            "groups": [
                {"time": clock, "programs": progs}
                for clock, progs in sorted(grouped_by_time.items())
            ],
            "regular_episodes": regular_episodes,
            "regular_episode_title_parts": regular_episode_title_parts,
        }
