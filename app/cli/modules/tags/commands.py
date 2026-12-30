"""Click command wiring for the tags CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import TagsCliApi
from .view import (
    render_exclusions,
    render_rules,
    render_simple_result,
    render_tagged_programs,
    render_tags_list,
)


@click.group(name="tags", help="Manage topic tags, auto-tag rules, and exclusions.")
def tags_group() -> None:
    pass


@tags_group.command("list")
@click.pass_obj
def tags_list(ctx: dict) -> None:
    """List merged manual and auto tags with counts."""
    try:
        data = TagsCliApi(ctx["client"]).list_tags()
        render_tags_list(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("programs")
@click.option("--tag", default="", help="Filter by topic tag name.")
@click.option(
    "--recorded-only/--include-unrecorded",
    default=True,
    help="Show only programs with available recordings (default: on).",
)
@click.pass_obj
def tags_programs(ctx: dict, tag: str, recorded_only: bool) -> None:
    """List programs carrying a topic tag."""
    try:
        data = TagsCliApi(ctx["client"]).list_programs(tag=tag)
        if recorded_only and isinstance(data, dict) and isinstance(data.get("programs"), list):
            filtered = [p for p in data["programs"] if isinstance(p, dict) and (p.get("archive_files") or [])]
            data = {**data, "programs": filtered, "count": len(filtered)}
        render_tagged_programs(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("add")
@click.option("--station", "station_id", required=True, help="Station ID.")
@click.option("--date", "schedule_date", required=True, help="Schedule date (YYYY-MM-DD).")
@click.option("--time", "slot_time", required=True, help="Slot time (HH:MM).")
@click.option("--tag", "raw_tag", required=True, help="Tag or comma-separated tags.")
@click.option("--kn", "program_kn", default="", help="Kannada title.")
@click.option("--en", "program_en", default="", help="English title.")
@click.pass_obj
def tags_add(
    ctx: dict,
    station_id: str,
    schedule_date: str,
    slot_time: str,
    raw_tag: str,
    program_kn: str,
    program_en: str,
) -> None:
    """Attach one or more manual tags to a broadcast (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).add_tags(
            {
                "station_id": station_id,
                "schedule_date": schedule_date,
                "slot_time": slot_time,
                "tag": raw_tag,
                "program_kn": program_kn,
                "program_en": program_en,
            }
        )
        render_simple_result(
            data,
            as_json=ctx["as_json"],
            summary=f"Added {', '.join(data.get('added') or [])} to {data.get('key')}",
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("remove")
@click.option("--station", "station_id", required=True, help="Station ID.")
@click.option("--date", "schedule_date", required=True, help="Schedule date (YYYY-MM-DD).")
@click.option("--time", "slot_time", required=True, help="Slot time (HH:MM).")
@click.option("--tag", required=True, help="Tag name to remove.")
@click.pass_obj
def tags_remove(ctx: dict, station_id: str, schedule_date: str, slot_time: str, tag: str) -> None:
    """Remove a tag from a broadcast (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).remove_tag(
            station_id=station_id,
            schedule_date=schedule_date,
            slot_time=slot_time,
            tag=tag,
        )
        render_simple_result(
            data,
            as_json=ctx["as_json"],
            summary=f"Removed {data.get('tag')} from {data.get('key')} (suppressed_auto={data.get('suppressed_auto')})",
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("rename")
@click.argument("old_tag")
@click.argument("new_tag")
@click.pass_obj
def tags_rename(ctx: dict, old_tag: str, new_tag: str) -> None:
    """Atomically rename or merge a tag across programs, rules, and exclusions (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).rename_tag(old_tag=old_tag, new_tag=new_tag)
        render_simple_result(
            data,
            as_json=ctx["as_json"],
            summary=(
                f"Renamed {old_tag!r} -> {new_tag!r} "
                f"(programs={data.get('programs_updated', 0)}, "
                f"rules={data.get('rules_updated', 0)}, "
                f"exclusions={data.get('exclusions_updated', 0)})"
            ),
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("rules")
@click.pass_obj
def tags_rules(ctx: dict) -> None:
    """List auto-tag rules with live match counts (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).list_rules()
        render_rules(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("rule-add")
@click.option("--tag", required=True, help="Tag to apply.")
@click.option("--keywords", default="", help="Comma-separated keyword substrings.")
@click.option("--station", "station_id", default="", help="Optional station ID filter.")
@click.option("--time", "slot_time", default="", help="Optional slot time (HH:MM).")
@click.option("--tolerance", "time_tolerance_min", default=5, type=int, help="Time tolerance in minutes.")
@click.option("--weekday", default="", help="Optional weekday filter (e.g. Sunday).")
@click.pass_obj
def tags_rule_add(
    ctx: dict,
    tag: str,
    keywords: str,
    station_id: str,
    slot_time: str,
    time_tolerance_min: int,
    weekday: str,
) -> None:
    """Create a live-evaluated auto-tag rule (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).create_rule(
            {
                "tag": tag,
                "keywords": keywords,
                "station_id": station_id,
                "slot_time": slot_time,
                "time_tolerance_min": time_tolerance_min,
                "weekday": weekday,
                "enabled": True,
            }
        )
        rule = data.get("rule") or {}
        render_simple_result(
            data,
            as_json=ctx["as_json"],
            summary=f"Created rule #{rule.get('id')} for {rule.get('tag')} (matches={rule.get('match_count', 0)})",
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("rule-preview")
@click.option("--tag", required=True, help="Candidate tag name.")
@click.option("--keywords", default="", help="Comma-separated keyword substrings.")
@click.option("--station", "station_id", default="", help="Optional station ID filter.")
@click.option("--time", "slot_time", default="", help="Optional slot time (HH:MM).")
@click.option("--tolerance", "time_tolerance_min", default=5, type=int, help="Time tolerance in minutes.")
@click.option("--weekday", default="", help="Optional weekday filter.")
@click.pass_obj
def tags_rule_preview(
    ctx: dict,
    tag: str,
    keywords: str,
    station_id: str,
    slot_time: str,
    time_tolerance_min: int,
    weekday: str,
) -> None:
    """Dry-run a candidate auto-tag rule against loaded schedules (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).preview_rule(
            {
                "tag": tag,
                "keywords": keywords,
                "station_id": station_id,
                "slot_time": slot_time,
                "time_tolerance_min": time_tolerance_min,
                "weekday": weekday,
            }
        )
        render_simple_result(
            data,
            as_json=ctx["as_json"],
            summary=f"Preview for {tag}: {data.get('match_count', 0)} matching broadcast(s)",
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("rule-delete")
@click.argument("rule_id", type=int)
@click.pass_obj
def tags_rule_delete(ctx: dict, rule_id: int) -> None:
    """Delete an auto-tag rule by ID (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).delete_rule(rule_id)
        render_simple_result(data, as_json=ctx["as_json"], summary=f"Deleted rule #{rule_id}")
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("exclusions")
@click.pass_obj
def tags_exclusions(ctx: dict) -> None:
    """List single-date tag exclusions (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).list_exclusions()
        render_exclusions(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@tags_group.command("exclusion-cleanup")
@click.pass_obj
def tags_exclusion_cleanup(ctx: dict) -> None:
    """Clean up stale exclusions for deleted/disabled rules (admin-only)."""
    try:
        data = TagsCliApi(ctx["client"]).cleanup_exclusions()
        render_simple_result(
            data,
            as_json=ctx["as_json"],
            summary=f"Removed {data.get('removed', 0)} stale exclusion(s)",
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
