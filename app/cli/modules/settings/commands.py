"""Click command wiring for the settings CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import SettingsCliApi
from .view import render_settings


@click.group(name="settings", help="View, update, and reset shared UI settings.")
def settings_group() -> None:
    pass


@settings_group.command("get")
@click.pass_obj
def settings_get(ctx: dict) -> None:
    """Show effective UI settings."""
    try:
        data = SettingsCliApi(ctx["client"]).get_settings()
        render_settings(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@settings_group.command("set")
@click.argument("key")
@click.argument("value")
@click.pass_obj
def settings_set(ctx: dict, key: str, value: str) -> None:
    """Persist a shared UI setting (admin-only)."""
    try:
        data = SettingsCliApi(ctx["client"]).update_settings({key: value})
        render_settings(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@settings_group.command("reset")
@click.pass_obj
def settings_reset(ctx: dict) -> None:
    """Reset shared UI settings to defaults while preserving hidden_tags (admin-only)."""
    try:
        data = SettingsCliApi(ctx["client"]).reset_settings()
        render_settings(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
