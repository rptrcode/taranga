"""Terminal presentation helpers for the settings CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_settings(payload: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    settings = payload.get("settings") or {}
    for key in sorted(settings):
        click.echo(f"{key} = {settings[key]}")
