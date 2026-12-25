"""Click command wiring for the Telegram HTTP CLI module."""

from __future__ import annotations

from typing import Any

import click

from app.cli.core import CliApiError

from . import api, view


@click.group("telegram", help="Inspect or trigger Telegram active-user listening updates.")
def telegram_group() -> None:
    pass


@telegram_group.command("status")
@click.pass_obj
def status_cmd(obj: dict[str, Any]) -> None:
    """Show Telegram reporter configuration and delivery status (admin-only)."""
    try:
        data = api.get_status(obj["client"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_status(data, as_json=obj["as_json"])


@telegram_group.command("send-now")
@click.pass_obj
def send_now_cmd(obj: dict[str, Any]) -> None:
    """Trigger an immediate Telegram active-user listening update (admin-only)."""
    try:
        data = api.send_now(obj["client"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_send_result(data, as_json=obj["as_json"])


@telegram_group.command("ops-check")
@click.option("--force", is_flag=True, default=False, help="Bypass cooldown and quiet hours.")
@click.option("--no-streams", is_flag=True, default=False, help="Skip live .m3u8 stream probes.")
@click.pass_obj
def ops_check_cmd(obj: dict[str, Any], force: bool, no_streams: bool) -> None:
    """Run proactive ops health checks and dispatch Telegram alert if needed (admin-only)."""
    try:
        data = api.run_ops_check(obj["client"], force=force, check_streams=not no_streams)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_ops_check(data, as_json=obj["as_json"])


@telegram_group.command("daily-digest")
@click.pass_obj
def daily_digest_cmd(obj: dict[str, Any]) -> None:
    """Send the silent daily health digest immediately (admin-only)."""
    try:
        data = api.send_daily_digest(obj["client"], force=True)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_daily_digest(data, as_json=obj["as_json"])
