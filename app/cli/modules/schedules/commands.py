"""Click command wiring for the schedules CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import SchedulesCliApi
from .view import (
    render_catalog,
    render_deep_link,
    render_on_now,
    render_schedule,
    render_search_results,
    render_stations,
    render_transcript_text,
    render_transcripts,
)


@click.group(name="schedules", help="Browse stations, schedules, program catalog, and transcripts.")
def schedules_group() -> None:
    pass


@schedules_group.command("stations")
@click.pass_obj
def schedules_stations(ctx: dict) -> None:
    """List stations from /data/stations.json."""
    try:
        data = SchedulesCliApi(ctx["client"]).get_stations()
        render_stations(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("show")
@click.argument("station_id")
@click.option("--date", "date_filter", default=None, help="Filter to a specific YYYY-MM-DD date.")
@click.pass_obj
def schedules_show(ctx: dict, station_id: str, date_filter: str | None) -> None:
    """Display schedule slots for a station."""
    try:
        data = SchedulesCliApi(ctx["client"]).get_station_schedule(station_id)
        render_schedule(data, date_filter=date_filter, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("catalog")
@click.pass_obj
def schedules_catalog(ctx: dict) -> None:
    """Fetch canonical program headings from /api/program-catalog."""
    try:
        data = SchedulesCliApi(ctx["client"]).get_program_catalog()
        render_catalog(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("transcripts")
@click.option("--station", "station_id", default=None, help="Filter transcripts to one station.")
@click.pass_obj
def schedules_transcripts(ctx: dict, station_id: str | None) -> None:
    """List admin bulletin transcripts (admin-only)."""
    try:
        data = SchedulesCliApi(ctx["client"]).list_transcripts(station_id=station_id)
        render_transcripts(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("transcript")
@click.argument("station_id")
@click.argument("source")
@click.pass_obj
def schedules_transcript(ctx: dict, station_id: str, source: str) -> None:
    """Read a single bulletin transcript (admin-only)."""
    try:
        data = SchedulesCliApi(ctx["client"]).get_transcript(station_id, source)
        render_transcript_text(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("search")
@click.argument("query")
@click.option("--station", "station_id", default=None, help="Limit search to one station.")
@click.option("--include-unrecorded", is_flag=True, default=False, help="Include slots without recordings.")
@click.option("--limit", default=50, type=int, help="Maximum number of results (1-200).")
@click.pass_obj
def schedules_search(
    ctx: dict,
    query: str,
    station_id: str | None,
    include_unrecorded: bool,
    limit: int,
) -> None:
    """Search Kannada, English, and romanized program titles across dates and stations."""
    try:
        data = SchedulesCliApi(ctx["client"]).search_schedules(
            query,
            station_id=station_id,
            recorded_only=not include_unrecorded,
            limit=limit,
        )
        render_search_results(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("link")
@click.argument("station_id")
@click.option("--date", "date_str", default=None, help="Schedule date (YYYY-MM-DD).")
@click.option("--time", "time_str", default=None, help="Program slot time (HH:MM).")
@click.pass_obj
def schedules_link(
    ctx: dict,
    station_id: str,
    date_str: str | None,
    time_str: str | None,
) -> None:
    """Validate a show slot and print its shareable deep link URL."""
    try:
        data = SchedulesCliApi(ctx["client"]).build_deep_link(
            station_id,
            date_str=date_str,
            time_str=time_str,
        )
        render_deep_link(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("on-now")
@click.option("--date", "date_str", default=None, help="Override IST date (YYYY-MM-DD).")
@click.option("--time", "time_str", default=None, help="Override IST time (HH:MM).")
@click.pass_obj
def schedules_on_now(
    ctx: dict,
    date_str: str | None,
    time_str: str | None,
) -> None:
    """Show what is currently airing across all configured stations."""
    try:
        data = SchedulesCliApi(ctx["client"]).get_on_now(date_str=date_str, time_str=time_str)
        render_on_now(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
