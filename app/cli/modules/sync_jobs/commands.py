"""Click command wiring for the HTTP-only sync_jobs CLI module."""

from __future__ import annotations

from typing import Any

import click

from app.cli.core import CliApiError

from . import api, view


@click.group("sync-jobs", help="Inspect system status, Colab quota, background sync jobs, and recurring schedules.")
def sync_jobs_group() -> None:
    pass


@sync_jobs_group.command("status")
@click.pass_obj
def status_cmd(obj: dict[str, Any]) -> None:
    """Fetch GET /api/system/status."""
    try:
        data = api.get_system_status(obj["client"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_system_status)


@sync_jobs_group.command("colab-usage")
@click.option("--refresh", is_flag=True, default=False, help="Bypass TTL cache and probe Colab live.")
@click.pass_obj
def colab_usage_cmd(obj: dict[str, Any], refresh: bool) -> None:
    """Fetch GET /api/colab/usage."""
    try:
        data = api.get_colab_usage(obj["client"], refresh=refresh)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_colab_usage)


@sync_jobs_group.command("oci-status")
@click.option("--refresh", is_flag=True, default=False, help="Bypass 60s TTL cache and probe OCI live via SSH.")
@click.pass_obj
def oci_status_cmd(obj: dict[str, Any], refresh: bool) -> None:
    """Fetch GET /api/sync/oci-status."""
    try:
        data = api.get_oci_status(obj["client"], refresh=refresh)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_oci_status)


@sync_jobs_group.command("restart-service")
@click.option("--force", is_flag=True, default=False, help="Restart even if a sync job is active.")
@click.option("--when-idle", is_flag=True, default=False, help="Arm auto-restart after the active sync job finishes.")
@click.option("--cancel-armed", is_flag=True, default=False, help="Cancel an armed restart-after-job trigger.")
@click.pass_obj
def restart_service_cmd(obj: dict[str, Any], force: bool, when_idle: bool, cancel_armed: bool) -> None:
    """Restart the local Taranga backend service (admin-only)."""
    try:
        if cancel_armed:
            data = api.cancel_armed_restart(obj["client"])
        else:
            data = api.restart_service(obj["client"], force=force, when_idle=when_idle)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc

    def _fmt(d: dict[str, Any]) -> None:
        if cancel_armed:
            click.echo("Cancelled armed auto-restart." if d.get("was_armed") else "No auto-restart was armed.")
        elif d.get("armed"):
            click.echo(f"Armed auto-restart after Job #{d.get('waiting_for_job_id')} finishes.")
        elif d.get("restarting"):
            click.echo(f"Restart scheduled for {d.get('unit') or 'taranga.service'}.")
        else:
            click.echo(f"Restart not performed: {d.get('error') or 'unknown error'}")

    view.render_output(data, as_json=obj["as_json"], formatter=_fmt)


@sync_jobs_group.command("list")
@click.option("--limit", default=25, type=int, help="Maximum jobs to return.")
@click.pass_obj
def list_cmd(obj: dict[str, Any], limit: int) -> None:
    """List recent background sync jobs."""
    try:
        data = api.list_jobs(obj["client"], limit=limit)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_jobs_list)


@sync_jobs_group.command("show")
@click.argument("job_id", type=int)
@click.option("--include-log", is_flag=True, default=False, help="Include log tail.")
@click.pass_obj
def show_cmd(obj: dict[str, Any], job_id: int, include_log: bool) -> None:
    """Show metadata (and optional log tail) for a sync job."""
    try:
        data = api.get_job(obj["client"], job_id, include_log=include_log)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_job_detail)


@sync_jobs_group.command("start")
@click.option("--stages", default="pull,pull_transcripts,extract", help="Comma-separated stages.")
@click.option("--apply", "apply_flag", is_flag=True, default=False, help="Apply changes (otherwise dry-run).")
@click.option(
    "--date-mode",
    type=click.Choice(["all", "last_days", "custom", "today"]),
    default="all",
    help="Date selection mode (use 'today' for live same-day sync).",
)
@click.option("--last-days", default=2, type=int)
@click.option("--date", "dates", multiple=True, help="Custom DDMMYY date(s).")
@click.option("--station", "stations", multiple=True, help="Station ID(s).")
@click.option("--gpu", default=None, help="Colab GPU (e.g. L4, A100, L4,T4).")
@click.option(
    "--colab-include-past-wavs/--no-colab-include-past-wavs",
    default=None,
    help="Include older pending WAVs during Colab stage (defaults to enabled except custom dates).",
)
@click.pass_obj
def start_cmd(
    obj: dict[str, Any],
    stages: str,
    apply_flag: bool,
    date_mode: str,
    last_days: int,
    dates: tuple[str, ...],
    stations: tuple[str, ...],
    gpu: str | None,
    colab_include_past_wavs: bool | None,
) -> None:
    """Start a detached background sync job."""
    payload: dict[str, Any] = {
        "stages": [s.strip() for s in stages.split(",") if s.strip()],
        "apply": apply_flag,
        "date_mode": date_mode,
        "last_days": last_days,
        "dates": list(dates),
        "stations": list(stations),
        "gpu": gpu,
    }
    if colab_include_past_wavs is not None:
        payload["colab_include_past_wavs"] = colab_include_past_wavs
    try:
        data = api.start_sync_job(obj["client"], payload)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_job_detail)


@sync_jobs_group.command("cancel")
@click.argument("job_id", type=int)
@click.pass_obj
def cancel_cmd(obj: dict[str, Any], job_id: int) -> None:
    """Cancel a running background sync job."""
    try:
        data = api.cancel_job(obj["client"], job_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_job_detail)


@sync_jobs_group.command("rerun")
@click.argument("job_id", type=int)
@click.pass_obj
def rerun_cmd(obj: dict[str, Any], job_id: int) -> None:
    """Re-launch a previous sync job."""
    try:
        data = api.rerun_job(obj["client"], job_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_job_detail)


@sync_jobs_group.command("console-logs")
@click.option("--limit", default=10, type=int)
@click.pass_obj
def console_logs_cmd(obj: dict[str, Any], limit: int) -> None:
    """List standalone console `cli_*.log` files."""
    try:
        data = api.list_console_logs(obj["client"], limit=limit)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_console_logs)


@sync_jobs_group.command("prune-logs")
@click.option("--dry-run", is_flag=True, default=False, help="Preview logs that would be pruned without deleting.")
@click.pass_obj
def prune_logs_cmd(obj: dict[str, Any], dry_run: bool) -> None:
    """Prune old `job_*.log` and `cli_*.log` files per `config/sync_jobs.yaml` retention rules."""
    try:
        data = api.prune_logs(obj["client"], dry_run=dry_run)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_prune_logs)


@sync_jobs_group.command("schedules-list")
@click.pass_obj
def schedules_list_cmd(obj: dict[str, Any]) -> None:
    """List all recurring sync schedules."""
    try:
        data = api.list_schedules(obj["client"])
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_schedules_list)


@sync_jobs_group.command("schedules-create")
@click.option("--name", required=True, help="Schedule name.")
@click.option("--cadence", type=click.Choice(["daily", "weekly", "interval"]), default="interval")
@click.option("--time", "time_hhmm", default="07:00", help="HH:MM time for daily/weekly.")
@click.option("--weekday", default=None, type=int, help="0=Mon..6=Sun for weekly.")
@click.option("--interval-minutes", default=60, type=int, help="Interval minutes for interval cadence.")
@click.option("--window-start", default="07:00", help="HH:MM start of window for interval cadence.")
@click.option("--window-end", default="23:00", help="HH:MM end of window for interval cadence.")
@click.option("--rotate-stations/--no-rotate-stations", default=False, help="Rotate one station per slot.")
@click.option("--date-mode", type=click.Choice(["all", "last_days", "custom", "today"]), default="today")
@click.option("--station", "stations", multiple=True, help="Station ID(s) in rotation order.")
@click.option(
    "--colab-include-past-wavs/--no-colab-include-past-wavs",
    default=True,
    help="Include older pending WAVs during Colab stage.",
)
@click.option("--apply/--dry-run", "apply_flag", default=True)
@click.pass_obj
def schedules_create_cmd(
    obj: dict[str, Any],
    name: str,
    cadence: str,
    time_hhmm: str,
    weekday: int | None,
    interval_minutes: int,
    window_start: str,
    window_end: str,
    rotate_stations: bool,
    date_mode: str,
    stations: tuple[str, ...],
    colab_include_past_wavs: bool,
    apply_flag: bool,
) -> None:
    """Create a recurring daily, weekly, or staggered interval sync schedule."""
    payload: dict[str, Any] = {
        "name": name,
        "enabled": True,
        "cadence": cadence,
        "time_hhmm": window_start if cadence == "interval" else time_hhmm,
        "weekday": weekday if cadence == "weekly" else None,
        "interval_minutes": interval_minutes if cadence == "interval" else None,
        "window_start_hhmm": window_start if cadence == "interval" else None,
        "window_end_hhmm": window_end if cadence == "interval" else None,
        "rotate_stations": rotate_stations if cadence == "interval" else False,
        "params": {
            "stages": ["pull", "pull_transcripts", "extract"],
            "apply": apply_flag,
            "date_mode": date_mode,
            "stations": list(stations),
            "colab_include_past_wavs": colab_include_past_wavs,
        },
    }
    try:
        data = api.create_schedule(obj["client"], payload)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_schedule_detail)


@sync_jobs_group.command("schedules-delete")
@click.argument("schedule_id", type=int)
@click.pass_obj
def schedules_delete_cmd(obj: dict[str, Any], schedule_id: int) -> None:
    """Delete a recurring sync schedule."""
    try:
        data = api.delete_schedule(obj["client"], schedule_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=lambda _d: click.echo(f"Deleted schedule #{schedule_id}"))


@sync_jobs_group.command("schedules-run")
@click.argument("schedule_id", type=int)
@click.pass_obj
def schedules_run_cmd(obj: dict[str, Any], schedule_id: int) -> None:
    """Trigger a recurring sync schedule immediately."""
    try:
        data = api.run_schedule_now(obj["client"], schedule_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_output(data, as_json=obj["as_json"], formatter=view.format_job_detail)
