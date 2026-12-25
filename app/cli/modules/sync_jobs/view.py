"""Humble terminal/JSON formatting helpers for the sync_jobs CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_output(data: Any, *, as_json: bool, formatter: Any) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    formatter(data)


def format_system_status(data: dict[str, Any]) -> None:
    arc = data.get("archive") or {}
    wavs = data.get("pending_wavs") or {}
    colab = data.get("colab") or {}
    active = data.get("active_job")
    click.echo(
        f"archive_days={arc.get('day_count')} (latest={arc.get('latest_day')}) | "
        f"disk_free={arc.get('disk_free_gb')} GB | pending_wavs={wavs.get('total', 0)} | "
        f"default_gpu={colab.get('default_gpu')} | active_job={active.get('id') if active else 'none'}"
    )


def format_colab_usage(data: dict[str, Any]) -> None:
    if data.get("available"):
        click.echo(
            f"balance={data.get('balance_cu')} CU | rate={data.get('usage_rate_text') or '-'} | "
            f"active={data.get('active_assignments', 0)} | cached={data.get('cached', False)}"
        )
        return
    click.echo(f"Colab usage unavailable: {data.get('error') or 'unknown error'}")


def format_jobs_list(data: dict[str, Any]) -> None:
    jobs = data.get("jobs") or []
    if not jobs:
        click.echo("No sync jobs found.")
        return
    for j in jobs:
        click.echo(f"#{j['id']} [{j['status']}] {j['title']} ({j['triggered_by']})")


def format_job_detail(data: dict[str, Any]) -> None:
    j = data.get("job") or data
    click.echo(f"Job #{j.get('id')} [{j.get('status')}] {j.get('title')}")
    if j.get("log_text"):
        click.echo(j["log_text"])


def format_console_logs(data: dict[str, Any]) -> None:
    logs = data.get("logs") or []
    if not logs:
        click.echo("No console logs found.")
        return
    for item in logs:
        click.echo(f"{item['log_name']} ({item['status']}, {item['size_bytes']} bytes)")


def format_prune_logs(data: dict[str, Any]) -> None:
    prefix = "[dry-run] Would prune" if data.get("dry_run") else "Pruned"
    click.echo(
        f"{prefix} {data.get('deleted_count', 0)} log(s) "
        f"({data.get('freed_bytes', 0)} bytes freed, {data.get('kept_count', 0)} kept)"
    )
    for name in data.get("deleted_files") or []:
        click.echo(f"  - {name}")


def format_schedules_list(data: dict[str, Any]) -> None:
    schedules = data.get("schedules") or []
    if not schedules:
        click.echo("No recurring schedules configured.")
        return
    for s in schedules:
        state = "enabled" if s.get("enabled") else "paused"
        if s.get("cadence") == "interval":
            timing = f"every {s.get('interval_minutes')}m ({s.get('window_start_hhmm')}-{s.get('window_end_hhmm')})"
        else:
            timing = f"{s.get('cadence')}@{s.get('time_hhmm')}"
        next_st = f" next_station={s['next_station']}" if s.get("next_station") else ""
        click.echo(f"#{s['id']} [{state}] {s['name']} | {timing} | next={s.get('next_run_at')}{next_st}")


def format_schedule_detail(data: dict[str, Any]) -> None:
    s = data.get("schedule") or data
    click.echo(f"Schedule #{s.get('id')} '{s.get('name')}' ({s.get('cadence')}) next={s.get('next_run_at')}")
