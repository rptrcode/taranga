"""Click command wiring for the HTTP-only reminders CLI module."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import click

from app.cli.core import CliApiError

from . import api, view


@click.group("reminders", help="Manage program reminders and Android Calendar .ics feeds.")
def reminders_group() -> None:
    """Program reminders commands."""


@reminders_group.command("list")
@click.pass_obj
def list_cmd(obj: dict[str, Any]) -> None:
    """List all saved program reminders."""
    try:
        data = api.list_reminders(obj["client"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_reminders_list(data, as_json=obj["as_json"])


@reminders_group.command("feed-url")
@click.pass_obj
def feed_url_cmd(obj: dict[str, Any]) -> None:
    """Show the live subscribable .ics / webcal:// calendar feed URL."""
    try:
        data = api.list_reminders(obj["client"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_feed_urls(data, as_json=obj["as_json"])


@reminders_group.command("add")
@click.option("--station", "station_id", required=True, help="Station ID (e.g. mysuru).")
@click.option("--station-name", default="", help="Station display name.")
@click.option("--date", "schedule_date", required=True, help="Start/only date (YYYY-MM-DD).")
@click.option("--time", "slot_time", required=True, help="Broadcast time in 24h IST (HH:MM).")
@click.option("--title", "program_en", default="", help="English program title.")
@click.option("--title-kn", "program_kn", default="", help="Kannada program title.")
@click.option("--duration", "duration_minutes", type=int, default=None, help="Duration in minutes.")
@click.option(
    "--repeat",
    "repeat_type",
    default="once",
    type=click.Choice(["once", "daily", "weekdays", "weekends", "weekly", "monthly"], case_sensitive=False),
    help="Recurrence pattern.",
)
@click.option(
    "--days",
    default="",
    help="Comma-separated weekdays for --repeat weekly (e.g. MO,WE,FR).",
)
@click.option("--until", "repeat_until", default="", help="Optional repeat end date (YYYY-MM-DD).")
@click.option("--lead", "lead_minutes", type=int, default=None, help="Alert lead time in minutes.")
@click.option("--notes", default="", help="Optional reminder notes.")
@click.pass_obj
def add_cmd(
    obj: dict[str, Any],
    station_id: str,
    station_name: str,
    schedule_date: str,
    slot_time: str,
    program_en: str,
    program_kn: str,
    duration_minutes: int | None,
    repeat_type: str,
    days: str,
    repeat_until: str,
    lead_minutes: int | None,
    notes: str,
) -> None:
    """Create a one-time or recurring program reminder."""
    repeat_days = [d.strip().upper() for d in days.split(",") if d.strip()] if days else []
    payload: dict[str, Any] = {
        "station_id": station_id,
        "station_name": station_name,
        "schedule_date": schedule_date,
        "slot_time": slot_time,
        "program_en": program_en,
        "program_kn": program_kn,
        "repeat_type": repeat_type.lower(),
        "repeat_days": repeat_days,
        "repeat_until": repeat_until,
        "notes": notes,
    }
    if duration_minutes is not None:
        payload["duration_minutes"] = duration_minutes
    if lead_minutes is not None:
        payload["lead_minutes"] = lead_minutes

    try:
        data = api.create_reminder(obj["client"], payload)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_reminder_mutation(data, action="Created", as_json=obj["as_json"])


@reminders_group.command("update")
@click.argument("reminder_id", type=int)
@click.option("--date", "schedule_date", default=None, help="Updated date (YYYY-MM-DD).")
@click.option("--time", "slot_time", default=None, help="Updated time (HH:MM).")
@click.option("--duration", "duration_minutes", type=int, default=None, help="Duration in minutes.")
@click.option(
    "--repeat",
    "repeat_type",
    default=None,
    type=click.Choice(["once", "daily", "weekdays", "weekends", "weekly", "monthly"], case_sensitive=False),
    help="Recurrence pattern.",
)
@click.option("--days", default=None, help="Comma-separated weekdays for weekly repeat.")
@click.option("--until", "repeat_until", default=None, help="Repeat end date (YYYY-MM-DD or empty).")
@click.option("--lead", "lead_minutes", type=int, default=None, help="Alert lead time in minutes.")
@click.option("--enable/--disable", "enabled", default=None, help="Enable or pause this reminder.")
@click.option("--notes", default=None, help="Optional reminder notes.")
@click.pass_obj
def update_cmd(
    obj: dict[str, Any],
    reminder_id: int,
    schedule_date: str | None,
    slot_time: str | None,
    duration_minutes: int | None,
    repeat_type: str | None,
    days: str | None,
    repeat_until: str | None,
    lead_minutes: int | None,
    enabled: bool | None,
    notes: str | None,
) -> None:
    """Update an existing program reminder."""
    payload: dict[str, Any] = {}
    if schedule_date is not None:
        payload["schedule_date"] = schedule_date
    if slot_time is not None:
        payload["slot_time"] = slot_time
    if duration_minutes is not None:
        payload["duration_minutes"] = duration_minutes
    if repeat_type is not None:
        payload["repeat_type"] = repeat_type.lower()
    if days is not None:
        payload["repeat_days"] = [d.strip().upper() for d in days.split(",") if d.strip()]
    if repeat_until is not None:
        payload["repeat_until"] = repeat_until
    if lead_minutes is not None:
        payload["lead_minutes"] = lead_minutes
    if enabled is not None:
        payload["enabled"] = enabled
    if notes is not None:
        payload["notes"] = notes

    if not payload:
        raise click.ClickException("Specify at least one field to update.")

    try:
        data = api.update_reminder(obj["client"], reminder_id, payload)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_reminder_mutation(data, action="Updated", as_json=obj["as_json"])


@reminders_group.command("delete")
@click.argument("reminder_id", type=int)
@click.pass_obj
def delete_cmd(obj: dict[str, Any], reminder_id: int) -> None:
    """Delete a program reminder."""
    try:
        data = api.delete_reminder(obj["client"], reminder_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_reminder_mutation(data, action="Deleted", as_json=obj["as_json"])


@reminders_group.command("export-ics")
@click.option("--id", "reminder_id", type=int, default=None, help="Export a single reminder ID instead of the full feed.")
@click.option("--output", "output_path", type=click.Path(path_type=Path), default=None, help="Write .ics to a file instead of stdout.")
@click.pass_obj
def export_ics_cmd(obj: dict[str, Any], reminder_id: int | None, output_path: Path | None) -> None:
    """Export the full reminders feed or a single reminder as an RFC 5545 .ics file."""
    try:
        ics_text = (
            api.fetch_single_ics(obj["client"], reminder_id)
            if reminder_id is not None
            else api.fetch_feed_ics(obj["client"])
        )
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc

    if output_path is not None:
        output_path.write_text(ics_text, encoding="utf-8")
        click.echo(f"Wrote {output_path}")
    else:
        click.echo(ics_text, nl=False)
