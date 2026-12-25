"""Protocol interfaces for the tags module."""

from __future__ import annotations

from typing import Any, Protocol

from .models import ManualTagRecord, ScheduleBroadcast, TagExclusionRecord, TagRuleRecord


class TagsRepositoryProtocol(Protocol):
    """Persistence contract for manual tags, auto-tag rules, and exclusions."""

    def list_manual_tags(self) -> list[ManualTagRecord]:
        ...

    def add_manual_tags(
        self,
        *,
        station_id: str,
        station_name: str,
        schedule_date: str,
        slot_time: str,
        tags: list[str],
        program_kn: str,
        program_en: str,
        archive_files: list[dict[str, Any]],
    ) -> list[str]:
        ...

    def delete_manual_tag(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> bool:
        ...

    def rename_tag(self, *, old_tag: str, new_tag: str) -> dict[str, int]:
        ...

    def list_rules(self) -> list[TagRuleRecord]:
        ...

    def get_rule(self, rule_id: int) -> TagRuleRecord | None:
        ...

    def add_rule(
        self,
        *,
        tag: str,
        keywords: list[str],
        station_id: str,
        slot_time: str,
        time_tolerance_min: int,
        weekday: str,
        enabled: bool,
    ) -> TagRuleRecord:
        ...

    def update_rule(
        self,
        rule_id: int,
        *,
        tag: str,
        keywords: list[str],
        station_id: str,
        slot_time: str,
        time_tolerance_min: int,
        weekday: str,
        enabled: bool,
    ) -> TagRuleRecord | None:
        ...

    def delete_rule(self, rule_id: int) -> bool:
        ...

    def list_exclusions(self) -> list[TagExclusionRecord]:
        ...

    def add_exclusion(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> TagExclusionRecord:
        ...

    def delete_exclusion(self, exclusion_id: int) -> bool:
        ...

    def cleanup_stale_exclusions(self) -> int:
        ...


class ScheduleCorpusProviderProtocol(Protocol):
    """Provides live `mtime`-cached schedule broadcasts for auto-tag rule evaluation."""

    def load_broadcasts(self) -> list[ScheduleBroadcast]:
        ...


class TagVisibilityProviderProtocol(Protocol):
    """Provides the set of lowercased hidden tag names for non-admin guests."""

    def get_hidden_tags(self) -> set[str]:
        ...


class RegularProgramsProviderProtocol(Protocol):
    """Decoupled contract for merging recurring-show metadata and YAML tags into tag views."""

    def get_resolved_snapshot(self, *, hidden_tags: set[str] | None = None) -> dict[str, Any]:
        ...
