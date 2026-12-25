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
