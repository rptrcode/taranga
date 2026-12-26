"""Click command wiring for the schedules CLI module (commands -> api / view)."""

from __future__ import annotations

import click

from app.cli.core import CliApiError

from .api import SchedulesCliApi
from .view import (
    render_archive_maintenance,
    render_catalog,
    render_deep_link,
    render_on_now,
    render_resolve_slot,
    render_schedule,
    render_search_results,
    render_stations,
    render_transcript_reindex,
    render_transcript_search_results,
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


@schedules_group.command("archive-maintenance")
@click.option("--station", "station_id", default=None, help="Limit to one station ID.")
@click.option("--date", "date_str", default=None, help="Limit to one date (YYYY-MM-DD).")
@click.option("--no-cleanup", is_flag=True, default=False, help="Skip bad/corrupt/silent file cleanup.")
@click.option("--no-combine", is_flag=True, default=False, help="Skip 15-min -> 1-hour combining.")
@click.option("--no-tag", is_flag=True, default=False, help="Skip ID3/MP4 metadata tagging.")
@click.option("--force-tag", is_flag=True, default=False, help="Rewrite tags even when existing tags match.")
@click.option("--limit", default=None, type=int, help="Cap number of files/groups processed.")
@click.option("--apply", "apply_changes", is_flag=True, default=False, help="Apply changes (default is dry-run).")
@click.pass_obj
def schedules_archive_maintenance(
    ctx: dict,
    station_id: str | None,
    date_str: str | None,
    no_cleanup: bool,
    no_combine: bool,
    no_tag: bool,
    force_tag: bool,
    limit: int | None,
    apply_changes: bool,
) -> None:
    """Run archive cleanup (#44), :00-aligned 1-hour combining, and ID3/MP4 tagging (#47) (admin-only)."""
    try:
        data = SchedulesCliApi(ctx["client"]).run_archive_maintenance(
            station_id=station_id,
            date_str=date_str,
            cleanup=not no_cleanup,
            combine=not no_combine,
            tag=not no_tag,
            dry_run=not apply_changes,
            force_tag=force_tag,
            limit=limit,
        )
        render_archive_maintenance(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("search-transcripts")
@click.argument("query")
@click.option("--station", "station_id", default=None, help="Filter to a station ID (e.g. AIR_Dharwad).")
@click.option(
    "--lang",
    default="all",
    type=click.Choice(["all", "kn", "en"], case_sensitive=False),
    help="Transcript language filter.",
)
@click.option("--recorded-only", is_flag=True, default=False, help="Only include slots with recordings.")
@click.option("--limit", default=30, type=int, help="Maximum hits to return (1-100).")
@click.pass_obj
def schedules_search_transcripts(
    ctx: dict,
    query: str,
    station_id: str | None,
    lang: str,
    recorded_only: bool,
    limit: int,
) -> None:
    """Search inside cleaned Kannada and English bulletin transcripts."""
    try:
        data = SchedulesCliApi(ctx["client"]).search_transcripts(
            query,
            station_id=station_id,
            lang=lang.lower(),
            recorded_only=recorded_only,
            limit=limit,
        )
        render_transcript_search_results(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("reindex-transcripts")
@click.pass_obj
def schedules_reindex_transcripts(ctx: dict) -> None:
    """Force an incremental SQLite FTS5 reindex of cleaned bulletin transcripts (admin)."""
    try:
        data = SchedulesCliApi(ctx["client"]).reindex_transcripts()
        render_transcript_reindex(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc


@schedules_group.command("resolve-slot")
@click.argument("station_id")
@click.option("--date", "date_str", required=True, help="Broadcast date (YYYY-MM-DD).")
@click.option("--time", "time_str", required=True, help="Broadcast time in 24h IST (HH:MM).")
@click.pass_obj
def schedules_resolve_slot(ctx: dict, station_id: str, date_str: str, time_str: str) -> None:
    """Resolve a live bookmark (station, date, time) to schedule metadata and/or archive audio."""
    try:
        data = SchedulesCliApi(ctx["client"]).resolve_slot(
            station_id,
            date_str=date_str,
            time_str=time_str,
        )
        render_resolve_slot(data, as_json=ctx["as_json"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
