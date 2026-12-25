"""Terminal/JSON rendering helpers for the reminders CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def _format_repeat(item: dict[str, Any]) -> str:
    repeat_type = str(item.get("repeat_type") or "once")
    days = item.get("repeat_days") or []
    until = str(item.get("repeat_until") or "").strip()
    label = repeat_type
    if repeat_type == "weekly" and days:
        label = f"weekly({','.join(days)})"
    if until:
        label = f"{label} until {until}"
    return label


def render_reminders_list(data: dict[str, Any], *, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    reminders = data.get("reminders") or []
    click.echo(
        f"Reminders: {data.get('count', 0)} total ({data.get('enabled_count', 0)} enabled)"
    )
    click.echo(f"Feed URL:   {data.get('feed_url', '')}")
    click.echo(f"Webcal URL: {data.get('webcal_url', '')}")
    if not reminders:
        click.echo("No program reminders saved yet.")
        return
    for item in reminders:
        status = "ON " if item.get("enabled") else "OFF"
        title = item.get("program_kn") or item.get("program_en") or item.get("program_rom") or "(untitled)"
        station = item.get("station_name") or item.get("station_id") or ""
        click.echo(
            f"  #{item.get('id')} [{status}] {item.get('schedule_date')} {item.get('slot_time')} "
            f"({_format_repeat(item)}, -{item.get('lead_minutes', 10)}m) | {station} — {title}"
        )


def render_reminder_mutation(data: dict[str, Any], *, action: str, as_json: bool) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    item = data.get("reminder")
    if item:
        title = item.get("program_kn") or item.get("program_en") or item.get("program_rom") or ""
        click.echo(
            f"{action} reminder #{item.get('id')}: {item.get('schedule_date')} {item.get('slot_time')} "
            f"({_format_repeat(item)}) — {title}"
        )
        click.echo(f"  .ics download:   {item.get('ics_url', '')}")
        click.echo(f"  Google Calendar: {item.get('google_calendar_url', '')}")
    else:
        click.echo(
            f"{action} reminder #{data.get('deleted_id')} "
            f"(remaining: {data.get('count', 0)})"
        )


def render_feed_urls(data: dict[str, Any], *, as_json: bool) -> None:
    payload = {
        "feed_url": data.get("feed_url", ""),
        "webcal_url": data.get("webcal_url", ""),
        "enabled_count": data.get("enabled_count", 0),
    }
    if as_json:
        click.echo(json.dumps(payload, ensure_ascii=False, indent=2))
        return
    click.echo(f"HTTPS Feed URL:  {payload['feed_url']}")
    click.echo(f"Webcal Feed URL: {payload['webcal_url']}")
    click.echo(f"Enabled events:  {payload['enabled_count']}")
