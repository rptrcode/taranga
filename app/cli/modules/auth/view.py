"""Terminal presentation helpers for the auth CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_json(payload: Any) -> None:
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def render_session_status(status: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(status)
        return
    configured = "yes" if status.get("configured") else "no"
    authenticated = "yes" if status.get("authenticated") else "no"
    click.echo(f"Admin configured: {configured} | Authenticated: {authenticated}")


def render_auth_result(result: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(result)
        return
    authenticated = "yes" if result.get("authenticated") else "no"
    click.echo(f"Authenticated: {authenticated}")


def render_now_playing(snapshot: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(snapshot)
        return
    recordings = snapshot.get("recordings") or []
    profiles = snapshot.get("profiles") or []
    click.echo(f"Active recordings ({len(recordings)}):")
    for rec in recordings:
        names = rec.get("usernames") or rec.get("browser_ids") or []
        who = f" [{', '.join(names)}]" if names else ""
        click.echo(
            f"  - {rec.get('station_id') or '-'} | {rec.get('filename')} ({rec.get('listeners')} listening){who}"
        )
    click.echo(f"Online listeners ({len(profiles)}):")
    for prof in profiles:
        name = prof.get("display_name") or prof.get("username") or str(prof.get("browser_id", ""))[:8] or "(unnamed)"
        state = "playing" if prof.get("playing") else "idle"
        click.echo(f"  - {name} [{state}]")


def render_listener_name(result: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(result)
        return
    name = result.get("display_name") or "(cleared)"
    click.echo(f"Listener display name saved: {name}")
