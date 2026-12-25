"""Click command wiring for the favorites CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import FavoritesCliApi
from .view import render_favorites


@click.group(name="favorites", help="List and manage shared/legacy favorite programs.")
def favorites_group() -> None:
    pass


@favorites_group.command("list")
@click.pass_obj
def favorites_list(ctx: dict) -> None:
    """List saved shared favorites."""
    try:
        data = FavoritesCliApi(ctx["client"]).list_favorites()
        render_favorites(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@favorites_group.command("add")
@click.option("--station", "station_id", required=True, help="Station ID (e.g. AIR_Mysuru).")
@click.option("--date", "schedule_date", required=True, help="Schedule date (YYYY-MM-DD).")
@click.option("--time", "slot_time", required=True, help="Slot time (HH:MM).")
@click.option("--kn", "program_kn", default="", help="Kannada program title.")
@click.option("--en", "program_en", default="", help="English program title.")
@click.option("--rom", "program_rom", default="", help="Romanized program title.")
@click.pass_obj
def favorites_add(
    ctx: dict,
    station_id: str,
    schedule_date: str,
    slot_time: str,
    program_kn: str,
    program_en: str,
    program_rom: str,
) -> None:
    """Save a broadcast to shared favorites (admin-only)."""
    try:
        data = FavoritesCliApi(ctx["client"]).add_favorite(
            {
                "station_id": station_id,
                "schedule_date": schedule_date,
                "slot_time": slot_time,
                "program_kn": program_kn,
                "program_en": program_en,
                "program_rom": program_rom,
            }
        )
        render_favorites(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@favorites_group.command("toggle")
@click.option("--station", "station_id", required=True, help="Station ID (e.g. AIR_Mysuru).")
@click.option("--date", "schedule_date", required=True, help="Schedule date (YYYY-MM-DD).")
@click.option("--time", "slot_time", required=True, help="Slot time (HH:MM).")
@click.option("--kn", "program_kn", default="", help="Kannada program title.")
@click.option("--en", "program_en", default="", help="English program title.")
@click.pass_obj
def favorites_toggle(
    ctx: dict,
    station_id: str,
    schedule_date: str,
    slot_time: str,
    program_kn: str,
    program_en: str,
) -> None:
    """Toggle a broadcast in/out of shared favorites (admin-only)."""
    try:
        data = FavoritesCliApi(ctx["client"]).toggle_favorite(
            {
                "station_id": station_id,
                "schedule_date": schedule_date,
                "slot_time": slot_time,
                "program_kn": program_kn,
                "program_en": program_en,
            }
        )
        render_favorites(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@favorites_group.command("remove")
@click.option("--station", "station_id", required=True, help="Station ID.")
@click.option("--date", "schedule_date", required=True, help="Schedule date (YYYY-MM-DD).")
@click.option("--time", "slot_time", required=True, help="Slot time (HH:MM).")
@click.pass_obj
def favorites_remove(ctx: dict, station_id: str, schedule_date: str, slot_time: str) -> None:
    """Remove a broadcast from shared favorites (admin-only)."""
    try:
        data = FavoritesCliApi(ctx["client"]).delete_favorite(
            station_id=station_id,
            schedule_date=schedule_date,
            slot_time=slot_time,
        )
        render_favorites(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
