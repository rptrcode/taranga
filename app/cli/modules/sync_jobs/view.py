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
    sr = data.get("service_restart") or {}
    if sr.get("pending") or sr.get("restart_after_job_armed"):
        armed_txt = " [auto-restart armed]" if sr.get("restart_after_job_armed") else ""
        click.echo(f"service_restart_pending=yes ({sr.get('changed_count', 0)} backend file(s) updated){armed_txt}")
    alerts = data.get("health_alerts") or []
    if alerts:
        click.echo("\nHealth Alerts:")
        for alert in alerts:
            sev = str(alert.get("level") or "info").upper()
            st = alert.get("station_id") or "system"
            click.echo(f"  [{sev}] ({st}) {alert.get('message')}")
    rows = data.get("station_health") or []
    if rows:
        click.echo("\nStation Health:")
        for row in rows:
            rec = row.get("recording") or {}
            trn = row.get("transcription") or {}
            sch = row.get("schedule") or {}
            age = f"{rec.get('last_chunk_age_min')}m" if rec.get("last_chunk_age_min") is not None else "n/a"
            cov = f"{sch.get('playable_coverage_pct')}%" if sch.get("playable_coverage_pct") is not None else "n/a"
            click.echo(
                f"  {row.get('station_id'):<18} | "
                f"rec={rec.get('status')} ({rec.get('today_chunks')}/{rec.get('expected_today_chunks')} age={age}) | "
                f"trn={trn.get('status')} (latest={trn.get('latest_date') or '-'} lag={trn.get('untranscribed_days', 0)}d) | "
                f"sch={sch.get('status')} (latest={sch.get('latest_date') or '-'} play={cov} ph={sch.get('placeholder_slots', 0)})"
            )


def format_oci_status(data: dict[str, Any]) -> None:
    if not data.get("available"):
        click.echo(f"OCI status unavailable ({data.get('ssh_host') or 'oci'}): {data.get('error') or 'unknown error'}")
        return
    watcher = "ACTIVE" if data.get("watcher_active") else f"DOWN ({data.get('watcher_status') or 'unknown'})"
    disk_txt = (
        f"{data.get('disk_free_gb')} GB free / {data.get('disk_total_gb')} GB ({data.get('disk_used_pct')}% used)"
        if data.get("disk_free_gb") is not None
        else "n/a"
    )
    queue = data.get("pending_wavs") or {}
    click.echo(
        f"host={data.get('ssh_host')} | watcher={watcher} | disk={disk_txt} | "
        f"queued_wavs={queue.get('total', 0)} | cached={data.get('cached', False)}"
    )
    capture = data.get("capture") if isinstance(data.get("capture"), dict) else None
    if capture:
        shrav = "ACTIVE" if capture.get("shravana_active") else f"DOWN ({capture.get('shravana_status') or 'unknown'})"
        click.echo(
            f"  shravana={shrav} | capturing={capture.get('capturing_count', 0)}/{capture.get('total_stations', 0)} "
            f"(stalled={capture.get('stalled_count', 0)}, offline={capture.get('offline_count', 0)})"
        )
    by_station = queue.get("by_station") or []
    if by_station:
        parts = ", ".join(f"{item['station']}:{item['count']}" for item in by_station)
        click.echo(f"  queue_by_station: {parts}")
    session = data.get("colab_session") or {}
    if session:
        click.echo(
            f"  colab_session={session.get('session_name', 'active')} "
            f"started_at={session.get('started_at', '-') } "
            f"last_activity_at={session.get('last_activity_at', '-') }"
        )
    settings = data.get("pipeline_config") or {}
    watcher_cfg = settings.get("watcher") or {}
    colab_cfg = settings.get("colab") or {}
    live_cfg = settings.get("today_live_sync") or {}
    if settings:
        click.echo(
            "  configured: "
            f"debounce={watcher_cfg.get('debounce_sec', '-')}s "
            f"retry={watcher_cfg.get('retry_interval_sec', '-')}s "
            f"gpu={colab_cfg.get('default_gpu', '-')} "
            f"max_batch_wavs={colab_cfg.get('max_batch_wavs', '-')} "
            f"local_transcript_sync={live_cfg.get('interval_minutes', '-')}m"
        )
    queued = data.get("pending_wav_sample") or []
    if queued:
        click.echo("  next_queued_wavs:")
        for name in queued[:12]:
            click.echo(f"    {name}")
    activity = data.get("colab_activity") or []
    if activity:
        click.echo("\nRecent OCI Watcher / Colab Activity:")
        for line in activity[-14:]:
            click.echo(f"  {line}")
    progress = (data.get("colab_progress") or "").strip()
    if progress:
        click.echo("\nLive Colab Progress:")
        click.echo(progress)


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
    if j.get("current_stage") or j.get("current_substage"):
        sub = f" ({j['current_substage']})" if j.get("current_substage") else ""
        detail = f" — {j['substage_detail']}" if j.get("substage_detail") else ""
        click.echo(f"  progress: stage={j.get('current_stage') or '-'}{sub}{detail}")
    metrics = j.get("stage_metrics")
    if isinstance(metrics, dict) and metrics:
        for stage_id, st in metrics.items():
            if not isinstance(st, dict):
                continue
            parts: list[str] = []
            if st.get("summary"):
                parts.append(str(st["summary"]))
            stations = st.get("active_stations") or st.get("stations") or []
            if stations:
                parts.append(f"stations={','.join(str(s) for s in stations[:5])}")
            if st.get("status_note"):
                parts.append(str(st["status_note"]))
            if parts:
                click.echo(f"  [{stage_id}] {' | '.join(parts)}")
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
