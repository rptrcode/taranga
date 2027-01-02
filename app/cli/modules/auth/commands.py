"""Click command wiring for the auth CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import AuthCliApi
from .view import render_auth_result, render_listener_name, render_now_playing, render_session_status


@click.group(name="auth", help="Admin session and Now Playing commands.")
def auth_group() -> None:
    pass


@auth_group.command("status")
@click.pass_obj
def auth_status(ctx: dict) -> None:
    """Check whether admin auth is configured and active."""
    try:
        data = AuthCliApi(ctx["client"]).get_session()
        render_session_status(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@auth_group.command("login")
@click.option("--password", prompt=True, hide_input=True, help="Admin password.")
@click.option("--remember/--no-remember", default=True, help="Remember this CLI browser for 30 days.")
@click.pass_obj
def auth_login(ctx: dict, password: str, remember: bool) -> None:
    """Sign in as admin and persist the session cookie locally."""
    try:
        data = AuthCliApi(ctx["client"]).login(password, remember=remember)
        render_auth_result(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@auth_group.command("logout")
@click.pass_obj
def auth_logout(ctx: dict) -> None:
    """Revoke the active admin session and clear the saved cookie."""
    try:
        data = AuthCliApi(ctx["client"]).logout()
        render_auth_result(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@auth_group.command("now-playing")
@click.pass_obj
def auth_now_playing(ctx: dict) -> None:
    """Show active recordings and online listener profiles (admin-only)."""
    try:
        data = AuthCliApi(ctx["client"]).get_now_playing()
        render_now_playing(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@auth_group.command("set-listener-name")
@click.argument("browser_id")
@click.argument("display_name")
@click.pass_obj
def auth_set_listener_name(ctx: dict, browser_id: str, display_name: str) -> None:
    """Assign or clear a display name for an anonymous browser profile (admin-only)."""
    try:
        data = AuthCliApi(ctx["client"]).set_listener_name(browser_id, display_name)
        render_listener_name(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
