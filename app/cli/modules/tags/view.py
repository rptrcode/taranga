"""Terminal and JSON rendering for the tags CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_json_or(data: dict[str, Any], *, as_json: bool, formatter: Any) -> None:
    """Output raw JSON when `--json` is set, otherwise call the human formatter."""
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    formatter(data)


def render_tags_list(data: dict[str, Any], *, as_json: bool) -> None:
    def _fmt(payload: dict[str, Any]) -> None:
        tags = payload.get("tags") or []
        if not tags:
            click.echo("No tags found.")
            return
        for item in tags:
            click.echo(
                f"- {item['tag']} (total={item['count']}, manual={item['manual_count']}, auto={item['auto_count']})"
            )

    render_json_or(data, as_json=as_json, formatter=_fmt)


def render_tagged_programs(data: dict[str, Any], *, as_json: bool) -> None:
    def _fmt(payload: dict[str, Any]) -> None:
        programs = payload.get("programs") or []
        if not programs:
            click.echo("No matching tagged programs.")
            return
        for item in programs:
            title = item.get("program_kn") or item.get("program_en") or "(untitled)"
            tags_str = ", ".join(item.get("tags") or [])
            syn_sts = item.get("syndicated_stations") or []
            syn_part = f" ({len(syn_sts)} stations)" if len(syn_sts) > 1 else ""
            click.echo(
                f"- {item['station_id']} | {item['schedule_date']} {item['slot_time']} | {title}{syn_part} [{tags_str}]"
            )

    render_json_or(data, as_json=as_json, formatter=_fmt)


def render_rules(data: dict[str, Any], *, as_json: bool) -> None:
    def _fmt(payload: dict[str, Any]) -> None:
        rules = payload.get("rules") or []
        if not rules:
            click.echo("No auto-tag rules defined.")
            return
        for r in rules:
            state = "on" if r.get("enabled") else "off"
            kws = ", ".join(r.get("keywords") or [])
            click.echo(
                f"#{r['id']} [{state}] {r['tag']} | station={r.get('station_id') or '*'} "
                f"time={r.get('slot_time') or '*'} kw=[{kws}] matches={r.get('match_count', 0)}"
            )

    render_json_or(data, as_json=as_json, formatter=_fmt)


def render_exclusions(data: dict[str, Any], *, as_json: bool) -> None:
    def _fmt(payload: dict[str, Any]) -> None:
        exclusions = payload.get("exclusions") or []
        if not exclusions:
            click.echo("No tag exclusions.")
            return
        for ex in exclusions:
            click.echo(
                f"#{ex['id']} {ex['station_id']} | {ex['schedule_date']} {ex['slot_time']} | -{ex['tag']}"
            )

    render_json_or(data, as_json=as_json, formatter=_fmt)


def render_simple_result(data: dict[str, Any], *, as_json: bool, summary: str) -> None:
    render_json_or(data, as_json=as_json, formatter=lambda _: click.echo(summary))
