"""Click command wiring for the player CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import PlayerCliApi
from .view import render_archive_check, render_sw_check


@click.group(name="player", help="Verify archive audio streaming and PWA service worker endpoints.")
def player_group() -> None:
    pass


@player_group.command("check")
@click.argument("rel_path")
@click.pass_obj
def player_check(ctx: dict, rel_path: str) -> None:
    """Verify HEAD /archive/{rel_path} headers and Range support."""
    try:
        data = PlayerCliApi(ctx["client"]).check_archive(rel_path)
        render_archive_check(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@player_group.command("sw")
@click.pass_obj
def player_sw(ctx: dict) -> None:
    """Verify GET /sw.js pass-through PWA service worker."""
    try:
        data = PlayerCliApi(ctx["client"]).check_service_worker()
        render_sw_check(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
