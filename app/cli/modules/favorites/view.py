"""Terminal and JSON rendering for the favorites CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_favorites(data: dict[str, Any], *, as_json: bool) -> None:
    """Render favorites list or mutation responses."""
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return

    if "favorited" in data and "key" in data:
        state = "favorited" if data["favorited"] else "removed"
        click.echo(f"{data['key']}: {state}")

    favorites = data.get("favorites") or []
    if not favorites:
        click.echo("No shared favorites saved.")
        return
    for item in favorites:
        title = item.get("program_kn") or item.get("program_en") or item.get("program_rom") or "(untitled)"
        click.echo(
            f"- {item.get('station_id')} | {item.get('schedule_date')} {item.get('slot_time')} | {title}"
        )
