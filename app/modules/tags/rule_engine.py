"""Pure auto-tag rule matching, preview, and suggestion engine."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from .models import (
    ManualTagRecord,
    ScheduleBroadcast,
    TagExclusionRecord,
    TagRuleRecord,
    date_to_weekday,
    time_to_minutes,
)

_MAX_PREVIEW_SAMPLES = 50


def rule_matches_broadcast(rule: TagRuleRecord, broadcast: ScheduleBroadcast) -> bool:
    """Return True if a declarative auto-tag rule matches a schedule broadcast."""
    if rule.station_id and rule.station_id != broadcast.station_id:
        return False

    if rule.weekday:
        if date_to_weekday(broadcast.schedule_date) != rule.weekday:
            return False

    if rule.slot_time:
        rule_min = time_to_minutes(rule.slot_time)
        slot_min = time_to_minutes(broadcast.slot_time)
        if rule_min is None or slot_min is None:
            return False
        diff = abs(slot_min - rule_min)
        # Handle midnight wrap-around cleanly (e.g. 23:58 vs 00:02).
        diff = min(diff, 1440 - diff)
        if diff > rule.time_tolerance_min:
            return False

    if rule.keywords:
        haystack = " ".join(
            part for part in (broadcast.program_kn, broadcast.program_en, broadcast.program_rom) if part
        ).lower()
        if not any(kw.lower() in haystack for kw in rule.keywords):
            return False

    return True


class TagRuleEngine:
    """Evaluates auto-tag rules against schedule broadcasts with single-date exclusions."""

    @staticmethod
    def evaluate_rules(
        broadcasts: list[ScheduleBroadcast],
        rules: list[TagRuleRecord],
        exclusions: list[TagExclusionRecord],
    ) -> tuple[dict[str, list[str]], dict[int, int]]:
        """Return (auto_by_program_key, match_counts_by_rule_id)."""
        excluded_pairs = {(ex.key, ex.tag.lower()) for ex in exclusions}
        auto_by_program: dict[str, dict[str, str]] = defaultdict(dict)
        rule_counts: dict[int, int] = {rule.id: 0 for rule in rules}

        for rule in rules:
            if not rule.enabled:
                continue
            tag_lower = rule.tag.lower()
            for broadcast in broadcasts:
                if not rule_matches_broadcast(rule, broadcast):
                    continue
                if (broadcast.key, tag_lower) in excluded_pairs:
                    continue
                rule_counts[rule.id] += 1
                auto_by_program[broadcast.key].setdefault(tag_lower, rule.tag)

        return (
            {key: list(tag_map.values()) for key, tag_map in auto_by_program.items()},
            rule_counts,
        )

    @staticmethod
    def preview_rule(
        *,
        candidate: TagRuleRecord,
        broadcasts: list[ScheduleBroadcast],
        exclusions: list[TagExclusionRecord],
    ) -> dict[str, Any]:
        """Dry-run a candidate rule against loaded broadcasts and return counts + sample matches."""
        excluded_pairs = {(ex.key, ex.tag.lower()) for ex in exclusions}
        tag_lower = candidate.tag.lower()
        matches: list[dict[str, Any]] = []
        total = 0

        for broadcast in broadcasts:
            if not rule_matches_broadcast(candidate, broadcast):
                continue
            if (broadcast.key, tag_lower) in excluded_pairs:
                continue
            total += 1
            if len(matches) < _MAX_PREVIEW_SAMPLES:
                matches.append(
                    {
                        "key": broadcast.key,
                        "station_id": broadcast.station_id,
                        "station_name": broadcast.station_name,
                        "schedule_date": broadcast.schedule_date,
                        "slot_time": broadcast.slot_time,
                        "program_kn": broadcast.program_kn,
                        "program_en": broadcast.program_en,
                    }
                )

        return {
            "ok": True,
            "tag": candidate.tag,
            "match_count": total,
            "matches": matches,
        }

    @staticmethod
    def suggest_rules(
        *,
        manual_tags: list[ManualTagRecord],
        existing_rules: list[TagRuleRecord],
    ) -> list[dict[str, Any]]:
        """Suggest auto-tag rules from repeated manual tags not yet covered by an existing rule."""
        existing_signatures = {
            (r.tag.lower(), r.station_id, r.slot_time) for r in existing_rules
        }
        grouped: dict[tuple[str, str, str], list[ManualTagRecord]] = defaultdict(list)
        for item in manual_tags:
            grouped[(item.tag.lower(), item.station_id, item.slot_time)].append(item)

        suggestions: list[dict[str, Any]] = []
        for (tag_lower, station_id, slot_time), items in grouped.items():
            if len(items) < 2 or (tag_lower, station_id, slot_time) in existing_signatures:
                continue
            titles = Counter(
                (it.program_kn or it.program_en).strip()
                for it in items
                if (it.program_kn or it.program_en).strip()
            )
            top_keyword = titles.most_common(1)[0][0] if titles else ""
            suggestions.append(
                {
                    "tag": items[0].tag,
                    "station_id": station_id,
                    "slot_time": slot_time,
                    "keywords": [top_keyword] if top_keyword else [],
                    "time_tolerance_min": 5,
                    "manual_count": len(items),
                }
            )

        suggestions.sort(key=lambda item: (-item["manual_count"], item["tag"].lower()))
        return suggestions
