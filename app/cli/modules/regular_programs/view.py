"""Humble terminal/JSON view helpers for the read-only regular_programs CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_json(payload: Any) -> None:
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def render_regular_programs(data: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        render_json(data)
        return
    groups = data.get("groups") or []
    if not groups:
        click.echo("No regular programs found.")
        return
    for group in groups:
        click.echo(f"[{group.get('time', '')}]")
        for item in group.get("programs") or []:
            prog = item.get("program") or {}
            title = prog.get("kn") or prog.get("en") or prog.get("rom") or "(untitled)"
            tags = ", ".join(item.get("tags") or [])
            tags_part = f" | tags: {tags}" if tags else ""
            weekdays = item.get("weekdays") or []
            if len(weekdays) == 7 or (item.get("yaml_configured") and not weekdays):
                days_part = " | Daily"
            elif weekdays:
                days_part = f" | {', '.join(weekdays)}"
            else:
                days_part = ""
            days_count = item.get("days_count", 0)
            syn_sts = item.get("syndicated_stations") or []
            syn_part = f" [{len(syn_sts)} stations]" if len(syn_sts) > 1 else ""
            click.echo(f"  - {item.get('station_id')} | {title} ({days_count} airings){syn_part}{days_part}{tags_part}")
