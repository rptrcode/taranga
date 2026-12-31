"""Pure domain service for topic tags, auto-tag rules, exclusions, and guest redaction."""

from __future__ import annotations

from collections import defaultdict
import logging
from typing import Any

from app.core.exceptions import NotFoundError, ValidationError
from app.core.syndication import load_syndicated_catalog

from .interfaces import (
    RegularProgramsProviderProtocol,
    ScheduleCorpusProviderProtocol,
    TagsRepositoryProtocol,
    TagVisibilityProviderProtocol,
)
from .models import (
    TagRuleRecord,
    make_program_key,
    normalize_tag,
    normalize_weekday,
    parse_keywords_input,
    parse_tags_input,
    validate_optional_slot_time,
    validate_slot_identity,
)
from .rule_engine import TagRuleEngine

_LOG = logging.getLogger(__name__)


class TagsService:
    """Coordinates manual tags, live auto-tag rules, exclusions, and guest visibility redaction."""

    def __init__(
        self,
        repository: TagsRepositoryProtocol,
        corpus_provider: ScheduleCorpusProviderProtocol,
        visibility_provider: TagVisibilityProviderProtocol | None = None,
        regular_programs_provider: RegularProgramsProviderProtocol | None = None,
    ) -> None:
        self._repo = repository
        self._corpus = corpus_provider
        self._visibility = visibility_provider
        self._regular_programs = regular_programs_provider
        self._engine = TagRuleEngine()

    def _hidden_for_viewer(self, *, is_admin: bool) -> set[str]:
        if is_admin or self._visibility is None:
            return set()
        return self._visibility.get_hidden_tags()

    def _merge_regular_episode_tags(
        self,
        auto_by_program: dict[str, list[str]],
        exclusions: list[Any],
        regular_snapshot: dict[str, Any],
    ) -> dict[str, list[str]]:
        episode_tags = regular_snapshot.get("episode_tags") or {}
        if not episode_tags:
            return auto_by_program
        excl_keys = {
            (e.station_id, e.schedule_date, e.slot_time, e.tag.lower())
            for e in exclusions
        }
        merged = {k: list(v) for k, v in auto_by_program.items()}
        for key, tags in episode_tags.items():
            parts = key.split("|", 2)
            if len(parts) != 3:
                continue
            st_id, sched_date, s_time = parts
            existing = merged.setdefault(key, [])
            existing_lower = {t.lower() for t in existing}
            for tag in tags:
                tl = tag.lower()
                if (st_id, sched_date, s_time, tl) in excl_keys or tl in existing_lower:
                    continue
                existing.append(tag)
                existing_lower.add(tl)
            if not existing:
                merged.pop(key, None)
        return merged

    def list_tags(self, *, is_admin: bool) -> dict[str, Any]:
        """Return merged manual + auto tag counts and per-program lookup maps, redacted for guests."""
        hidden = self._hidden_for_viewer(is_admin=is_admin)
        manual_records = self._repo.list_manual_tags()
        broadcasts = self._corpus.load_broadcasts()
        rules = self._repo.list_rules()
        exclusions = self._repo.list_exclusions()

        auto_by_program, _ = self._engine.evaluate_rules(broadcasts, rules, exclusions)
        regular_snapshot = (
            self._regular_programs.get_resolved_snapshot(hidden_tags=hidden)
            if self._regular_programs is not None
            else {}
        )
        auto_by_program = self._merge_regular_episode_tags(
            auto_by_program, exclusions, regular_snapshot
        )

        manual_by_program: dict[str, dict[str, str]] = defaultdict(dict)
        catalog = load_syndicated_catalog()
        broadcast_by_key = {b.key: b for b in broadcasts}
        dedup_key_by_program: dict[str, str] = {}
        recorded_keys: set[str] = set()
        for b in broadcasts:
            syn_id = b.syndicated_id or catalog.resolve_id(
                title_kn=b.heading.get("kn") or b.program_kn,
                title_en=b.heading.get("en") or b.program_en,
            )
            dkey = f"syn:{syn_id}|{b.schedule_date}|{b.slot_time}" if syn_id else b.key
            dedup_key_by_program[b.key] = dkey
            if b.archive_files:
                recorded_keys.add(dkey)
        for rec in manual_records:
            manual_by_program[rec.key].setdefault(rec.tag.lower(), rec.tag)
            dkey = dedup_key_by_program.get(rec.key)
            if dkey is None:
                syn_id = catalog.resolve_id(title_kn=rec.program_kn, title_en=rec.program_en)
                dkey = f"syn:{syn_id}|{rec.schedule_date}|{rec.slot_time}" if syn_id else rec.key
                dedup_key_by_program[rec.key] = dkey
            if rec.archive_files:
                recorded_keys.add(dkey)

        merged_by_program: dict[str, list[str]] = {}
        filtered_auto_by_program: dict[str, list[str]] = {}
        display_names: dict[str, str] = {}
        manual_counts: dict[str, set[str]] = defaultdict(set)
        auto_counts: dict[str, set[str]] = defaultdict(set)
        total_counts: dict[str, set[str]] = defaultdict(set)

        all_keys = set(manual_by_program.keys()) | set(auto_by_program.keys())
        for key in sorted(all_keys):
            count_key = dedup_key_by_program.get(key, key)
            combined: dict[str, str] = {}
            for lower, label in manual_by_program.get(key, {}).items():
                if lower in hidden:
                    continue
                combined.setdefault(lower, label)
                display_names.setdefault(lower, label)
                manual_counts[lower].add(count_key)
                total_counts[lower].add(count_key)

            visible_auto: list[str] = []
            for label in auto_by_program.get(key, []):
                lower = label.lower()
                if lower in hidden:
                    continue
                visible_auto.append(label)
                combined.setdefault(lower, label)
                display_names.setdefault(lower, label)
                auto_counts[lower].add(count_key)
                total_counts[lower].add(count_key)

            if combined:
                merged_by_program[key] = list(combined.values())
            if visible_auto:
                filtered_auto_by_program[key] = visible_auto

        tags_summary = [
            {
                "tag": display_names[lower],
                "count": len(keys),
                "recorded_count": sum(1 for k in keys if k in recorded_keys),
                "manual_count": len(manual_counts[lower]),
                "auto_count": len(auto_counts[lower]),
            }
            for lower, keys in total_counts.items()
        ]
        tags_summary.sort(key=lambda item: (-item["count"], item["tag"].lower()))

        return {
            "tags": tags_summary,
            "by_program": merged_by_program,
            "auto_by_program": filtered_auto_by_program,
            "cleaned_regular_programs": regular_snapshot.get("cleaned_regular_programs", {}),
            "regular_edits": regular_snapshot.get("regular_edits", {}),
            "saved_regular_programs": regular_snapshot.get("saved_regular_programs", {}),
            "regular_episodes": regular_snapshot.get("regular_episodes", {}),
            "regular_episode_title_parts": regular_snapshot.get("regular_episode_title_parts", {}),
        }

    def list_tagged_programs(self, *, tag_filter: str = "", is_admin: bool) -> dict[str, Any]:
        """Return all broadcasts carrying a tag (manual + auto), respecting guest hidden_tags."""
        hidden = self._hidden_for_viewer(is_admin=is_admin)
        normalized_filter = normalize_tag(tag_filter)
        if normalized_filter and normalized_filter.lower() in hidden:
            return {"tag": "", "programs": []}

        manual_records = self._repo.list_manual_tags()
        broadcasts = self._corpus.load_broadcasts()
        rules = self._repo.list_rules()
        exclusions = self._repo.list_exclusions()
        auto_by_program, _ = self._engine.evaluate_rules(broadcasts, rules, exclusions)
        regular_snapshot = (
            self._regular_programs.get_resolved_snapshot(hidden_tags=hidden)
            if self._regular_programs is not None
            else {}
        )
        auto_by_program = self._merge_regular_episode_tags(
            auto_by_program, exclusions, regular_snapshot
        )

        broadcast_map = {b.key: b for b in broadcasts}
        manual_by_key: dict[str, list[Any]] = defaultdict(list)
        for rec in manual_records:
            manual_by_key[rec.key].append(rec)

        programs: list[dict[str, Any]] = []
        catalog = load_syndicated_catalog()
        filter_lower = normalized_filter.lower()

        for key in sorted(set(manual_by_key.keys()) | set(auto_by_program.keys()), reverse=True):
            manual_list = [r.tag for r in manual_by_key.get(key, []) if r.tag.lower() not in hidden]
            auto_list = [t for t in auto_by_program.get(key, []) if t.lower() not in hidden]
            merged_map: dict[str, str] = {}
            for label in manual_list + auto_list:
                merged_map.setdefault(label.lower(), label)
            merged_tags = list(merged_map.values())
            if not merged_tags:
                continue
            if filter_lower and filter_lower not in merged_map:
                continue

            broadcast = broadcast_map.get(key)
            sample_manual = manual_by_key[key][0] if key in manual_by_key else None
            station_id = broadcast.station_id if broadcast else sample_manual.station_id
            station_name = (
                broadcast.station_name
                if broadcast
                else (sample_manual.station_name or sample_manual.station_id)
            )
            syn_id = (
                (broadcast.syndicated_id if broadcast else "")
                or catalog.resolve_id(
                    title_kn=(broadcast.heading.get("kn") if broadcast else "") or (broadcast.program_kn if broadcast else sample_manual.program_kn),
                    title_en=(broadcast.heading.get("en") if broadcast else "") or (broadcast.program_en if broadcast else sample_manual.program_en),
                )
                or ""
            )
            programs.append(
                {
                    "key": key,
                    "station_id": station_id,
                    "station_name": station_name,
                    "schedule_date": broadcast.schedule_date if broadcast else sample_manual.schedule_date,
                    "slot_time": broadcast.slot_time if broadcast else sample_manual.slot_time,
                    "program_kn": broadcast.program_kn if broadcast else sample_manual.program_kn,
                    "program_en": broadcast.program_en if broadcast else sample_manual.program_en,
                    "program_rom": broadcast.program_rom if broadcast else "",
                    "heading": dict(broadcast.heading) if broadcast else {},
                    "subheading": dict(broadcast.subheading) if broadcast else {},
                    "archive_files": list(broadcast.archive_files) if broadcast else list(sample_manual.archive_files),
                    "tags": merged_tags,
                    "manual_tags": manual_list,
                    "auto_tags": auto_list,
                    "syndicated_id": syn_id or None,
                    "syndicated_stations": [],
                }
            )

        # Deduplicate syndicated broadcasts sharing (syndicated_id, schedule_date, slot_time).
        deduped_programs: list[dict[str, Any]] = []
        syn_groups: dict[tuple[str, str, str], list[dict[str, Any]]] = defaultdict(list)
        for item in programs:
            syn_id = item.get("syndicated_id")
            if syn_id:
                syn_groups[(syn_id, item["schedule_date"], item["slot_time"])].append(item)
            else:
                deduped_programs.append(item)

        for (syn_id, _sched_date, _slot_time), group in syn_groups.items():
            group.sort(
                key=lambda it: (
                    0 if it.get("archive_files") else 1,
                    catalog.station_rank(syn_id, it["station_id"]),
                )
            )
            primary = dict(group[0])
            siblings = sorted(
                {it["station_id"] for it in group},
                key=lambda s: catalog.station_rank(syn_id, s),
            )
            all_tags: dict[str, str] = {}
            all_manual: dict[str, str] = {}
            all_auto: dict[str, str] = {}
            for it in group:
                for t in it.get("tags") or []:
                    all_tags.setdefault(t.lower(), t)
                for t in it.get("manual_tags") or []:
                    all_manual.setdefault(t.lower(), t)
                for t in it.get("auto_tags") or []:
                    all_auto.setdefault(t.lower(), t)
            primary["tags"] = list(all_tags.values())
            primary["manual_tags"] = list(all_manual.values())
            primary["auto_tags"] = list(all_auto.values())
            primary["syndicated_stations"] = siblings if len(siblings) > 1 else []
            deduped_programs.append(primary)

        deduped_programs.sort(key=lambda item: (item["schedule_date"], item["slot_time"]), reverse=True)
        return {"tag": normalized_filter, "programs": deduped_programs}

    def add_tags(
        self,
        *,
        station_id: str,
        station_name: str = "",
        schedule_date: str,
        slot_time: str,
        raw_tags: str | list[str],
        program_kn: str = "",
        program_en: str = "",
        archive_files: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Attach one or more manual topic tags to a broadcast."""
        st_id, sched_date, s_time = validate_slot_identity(station_id, schedule_date, slot_time)
        parsed = parse_tags_input(raw_tags)
        if not parsed:
            raise ValidationError("At least one non-empty tag is required.")
        added = self._repo.add_manual_tags(
            station_id=st_id,
            station_name=station_name.strip(),
            schedule_date=sched_date,
            slot_time=s_time,
            tags=parsed,
            program_kn=program_kn.strip(),
            program_en=program_en.strip(),
            archive_files=list(archive_files or []),
        )
        key = make_program_key(st_id, sched_date, s_time)
        _LOG.info("Added tag(s) %s to %s", added, key)
        return {"ok": True, "key": key, "added": added}

    def remove_tag(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> dict[str, Any]:
        """Remove a tag from a broadcast, adding a single-date exclusion if an auto-rule matched it."""
        st_id, sched_date, s_time = validate_slot_identity(station_id, schedule_date, slot_time)
        cleaned_tag = normalize_tag(tag)
        if not cleaned_tag:
            raise ValidationError("tag is required.")

        key = make_program_key(st_id, sched_date, s_time)
        removed_manual = self._repo.delete_manual_tag(
            station_id=st_id,
            schedule_date=sched_date,
            slot_time=s_time,
            tag=cleaned_tag,
        )

        # Suppress any matching auto-tag rule or regular-program shared tag for this date.
        exclusions = self._repo.list_exclusions()
        auto_by_program, _ = self._engine.evaluate_rules(
            self._corpus.load_broadcasts(),
            self._repo.list_rules(),
            exclusions,
        )
        if self._regular_programs is not None:
            auto_by_program = self._merge_regular_episode_tags(
                auto_by_program,
                exclusions,
                self._regular_programs.get_resolved_snapshot(),
            )
        is_auto = any(t.lower() == cleaned_tag.lower() for t in auto_by_program.get(key, []))
        suppressed = False
        if is_auto:
            self._repo.add_exclusion(
                station_id=st_id,
                schedule_date=sched_date,
                slot_time=s_time,
                tag=cleaned_tag,
            )
            suppressed = True

        _LOG.info(
            "Removed tag %r from %s (manual=%s, suppressed_auto=%s)",
            cleaned_tag,
            key,
            removed_manual,
            suppressed,
        )
        return {
            "ok": True,
            "key": key,
            "tag": cleaned_tag,
            "removed": removed_manual,
            "suppressed_auto": suppressed,
        }

    def rename_tag(self, *, old_tag: str, new_tag: str) -> dict[str, Any]:
        """Atomically rename or merge a tag across manual tags, rules, and exclusions."""
        old_clean = normalize_tag(old_tag)
        new_clean = normalize_tag(new_tag)
        if not old_clean or not new_clean:
            raise ValidationError("Both old_tag and new_tag are required.")
        counts = dict(self._repo.rename_tag(old_tag=old_clean, new_tag=new_clean))
        _LOG.info("Renamed tag %r -> %r (%s)", old_clean, new_clean, counts)
        return {"ok": True, "old_tag": old_clean, "new_tag": new_clean, **counts}

    def list_rules_with_counts(self) -> list[dict[str, Any]]:
        """List all auto-tag rules annotated with live schedule match counts."""
        rules = self._repo.list_rules()
        _, counts = self._engine.evaluate_rules(
            self._corpus.load_broadcasts(),
            rules,
            self._repo.list_exclusions(),
        )
        return [rule.to_dict(match_count=counts.get(rule.id, 0)) for rule in rules]

    def create_rule(
        self,
        *,
        tag: str,
        keywords: str | list[str] = "",
        station_id: str = "",
        slot_time: str = "",
        time_tolerance_min: int = 5,
        weekday: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        """Validate and create a new auto-tag rule, returning it with its live match count."""
        clean_tag, clean_keywords, clean_station, clean_time, clean_weekday = self._validate_rule_fields(
            tag=tag,
            keywords=keywords,
            station_id=station_id,
            slot_time=slot_time,
            weekday=weekday,
        )
        created = self._repo.add_rule(
            tag=clean_tag,
            keywords=clean_keywords,
            station_id=clean_station,
            slot_time=clean_time,
            time_tolerance_min=time_tolerance_min,
            weekday=clean_weekday,
            enabled=enabled,
        )
        enriched = next(
            (r for r in self.list_rules_with_counts() if r["id"] == created.id),
            created.to_dict(match_count=0),
        )
        return {"ok": True, "rule": enriched}

    def update_rule(
        self,
        rule_id: int,
        *,
        tag: str | None = None,
        keywords: str | list[str] | None = None,
        station_id: str | None = None,
        slot_time: str | None = None,
        time_tolerance_min: int | None = None,
        weekday: str | None = None,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Update or toggle an existing auto-tag rule."""
        existing = self._repo.get_rule(rule_id)
        if existing is None:
            raise NotFoundError(f"Tag rule {rule_id} not found.")

        clean_tag, clean_keywords, clean_station, clean_time, clean_weekday = self._validate_rule_fields(
            tag=existing.tag if tag is None else tag,
            keywords=existing.keywords if keywords is None else keywords,
            station_id=existing.station_id if station_id is None else station_id,
            slot_time=existing.slot_time if slot_time is None else slot_time,
            weekday=existing.weekday if weekday is None else weekday,
        )
        updated = self._repo.update_rule(
            rule_id,
            tag=clean_tag,
            keywords=clean_keywords,
            station_id=clean_station,
            slot_time=clean_time,
            time_tolerance_min=existing.time_tolerance_min if time_tolerance_min is None else time_tolerance_min,
            weekday=clean_weekday,
            enabled=existing.enabled if enabled is None else enabled,
        )
        if updated is None:
            raise NotFoundError(f"Tag rule {rule_id} not found.")
        enriched = next(
            (r for r in self.list_rules_with_counts() if r["id"] == updated.id),
            updated.to_dict(match_count=0),
        )
        return {"ok": True, "rule": enriched}

    def delete_rule(self, rule_id: int) -> dict[str, Any]:
        """Delete an auto-tag rule by ID."""
        if not self._repo.delete_rule(rule_id):
            raise NotFoundError(f"Tag rule {rule_id} not found.")
        return {"ok": True, "deleted_id": rule_id}

    def preview_rule(
        self,
        *,
        tag: str,
        keywords: str | list[str] = "",
        station_id: str = "",
        slot_time: str = "",
        time_tolerance_min: int = 5,
        weekday: str = "",
    ) -> dict[str, Any]:
        """Dry-run a candidate auto-tag rule against loaded schedules."""
        clean_tag, clean_keywords, clean_station, clean_time, clean_weekday = self._validate_rule_fields(
            tag=tag,
            keywords=keywords,
            station_id=station_id,
            slot_time=slot_time,
            weekday=weekday,
        )
        candidate = TagRuleRecord(
            id=0,
            tag=clean_tag,
            keywords=clean_keywords,
            station_id=clean_station,
            slot_time=clean_time,
            time_tolerance_min=time_tolerance_min,
            weekday=clean_weekday,
            enabled=True,
        )
        return self._engine.preview_rule(
            candidate=candidate,
            broadcasts=self._corpus.load_broadcasts(),
            exclusions=self._repo.list_exclusions(),
        )

    def suggest_rules(self) -> list[dict[str, Any]]:
        """Suggest auto-tag rules from repeated manual tags."""
        return self._engine.suggest_rules(
            manual_tags=self._repo.list_manual_tags(),
            existing_rules=self._repo.list_rules(),
        )

    def list_exclusions(self) -> list[dict[str, Any]]:
        """List all single-date exclusions."""
        return [ex.to_dict() for ex in self._repo.list_exclusions()]

    def add_exclusion(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> dict[str, Any]:
        """Create a single-date exclusion hiding an auto-applied tag on one broadcast."""
        st_id, sched_date, s_time = validate_slot_identity(station_id, schedule_date, slot_time)
        cleaned_tag = normalize_tag(tag)
        if not cleaned_tag:
            raise ValidationError("tag is required.")
        rec = self._repo.add_exclusion(
            station_id=st_id,
            schedule_date=sched_date,
            slot_time=s_time,
            tag=cleaned_tag,
        )
        return {"ok": True, "exclusion": rec.to_dict()}

    def delete_exclusion(self, exclusion_id: int) -> dict[str, Any]:
        """Remove a single-date exclusion by ID."""
        if not self._repo.delete_exclusion(exclusion_id):
            raise NotFoundError(f"Tag exclusion {exclusion_id} not found.")
        return {"ok": True, "deleted_id": exclusion_id}

    def cleanup_stale_exclusions(self) -> dict[str, Any]:
        """Remove exclusions whose tag no longer has any enabled auto-tag rule."""
        removed = self._repo.cleanup_stale_exclusions()
        return {"ok": True, "removed": removed}

    @staticmethod
    def _validate_rule_fields(
        *,
        tag: str,
        keywords: str | list[str],
        station_id: str,
        slot_time: str,
        weekday: str,
    ) -> tuple[str, list[str], str, str, str]:
        clean_tag = normalize_tag(tag)
        if not clean_tag:
            raise ValidationError("tag is required.")
        clean_keywords = parse_keywords_input(keywords)
        clean_station = (station_id or "").strip()
        clean_time = validate_optional_slot_time(slot_time)
        clean_weekday = normalize_weekday(weekday)
        if not (clean_keywords or clean_station or clean_time or clean_weekday):
            raise ValidationError("Rule must specify at least one condition (keywords, station_id, slot_time, or weekday).")
        return clean_tag, clean_keywords, clean_station, clean_time, clean_weekday
