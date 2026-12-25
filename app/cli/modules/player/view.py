"""Terminal presentation helpers for the player CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_archive_check(info: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(info, ensure_ascii=False, indent=2))
        return
    click.echo(
        f"OK ({info['status_code']}) | {info['rel_path']} | "
        f"{info['content_type']} | {info['content_length']} bytes | ranges={info['accept_ranges']}"
    )


def render_sw_check(info: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(info, ensure_ascii=False, indent=2))
        return
    click.echo(
        f"SW OK ({info['status_code']}) | {info['content_type']} | "
        f"cache={info['cache_control']} | {info['bytes']} bytes"
    )
