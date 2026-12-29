"""Thin FastAPI router for system status, Colab quota, background sync jobs (SSE), and recurring schedules."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse

from app.modules.auth import ADMIN_COOKIE_NAME, AuthServiceDep, require_admin

from .dependencies import SyncJobsServiceDep
from .models import ACTIVE_JOB_STATUSES
from .schemas import CreateScheduleRequest, StartSyncJobRequest, UpdateScheduleRequest

router = APIRouter(dependencies=[Depends(require_admin)])
public_router = APIRouter()


@public_router.get("/api/capture/status", tags=["sync"])
def get_public_capture_status(service: SyncJobsServiceDep) -> dict[str, Any]:
    """Return safe public live-capture summary counts for listener views (60s TTL cached)."""
    return service.get_public_capture_summary()


@router.get("/api/system/status", tags=["sync"])
def get_system_status(service: SyncJobsServiceDep) -> dict[str, Any]:
    """Return live archive, pending WAV, extract cache, disk, OCI/Colab config, and active job."""
    return service.get_system_status()


@router.post("/api/system/restart", status_code=202, tags=["sync"])
def restart_service(
    service: SyncJobsServiceDep,
    force: bool = Query(default=False),
    when_idle: bool = Query(default=False),
) -> dict[str, Any]:
    """Trigger a clean delayed restart of the local backend service (or arm restart-after-job)."""
    return service.restart_service(force=force, when_idle=when_idle)


@router.delete("/api/system/restart", tags=["sync"])
def cancel_armed_restart(service: SyncJobsServiceDep) -> dict[str, Any]:
    """Cancel an armed restart-after-job trigger."""
    return service.cancel_armed_restart()


@router.get("/api/colab/usage", tags=["sync"])
def get_colab_usage(
    service: SyncJobsServiceDep,
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    """Return live Google Colab compute-unit quota, burn rate, and active assignments."""
    return service.get_colab_usage(refresh=refresh)


@router.get("/api/sync/oci-status", tags=["sync"])
def get_oci_status(
    service: SyncJobsServiceDep,
    refresh: bool = Query(default=False),
) -> dict[str, Any]:
    """Return cached/live OCI watcher status, disk usage, bulletin WAV queue, and Colab progress table."""
    return service.get_oci_status(refresh=refresh)


@router.get("/api/jobs", tags=["jobs"])
def list_jobs(
    service: SyncJobsServiceDep,
    limit: int = Query(default=25, ge=1, le=100),
) -> dict[str, Any]:
    """Return recent background sync jobs and currently active job metadata."""
    return service.list_jobs(limit=limit)


@router.post("/api/jobs/sync", status_code=201, tags=["jobs"])
def start_sync_job(
    payload: StartSyncJobRequest,
    service: SyncJobsServiceDep,
) -> dict[str, Any]:
    """Launch a detached background `taranga sync` job."""
    job = service.start_sync_job(payload.model_dump(), triggered_by="manual")
    return {"ok": True, "job": job}


@router.post("/api/jobs/logs/prune", tags=["jobs"])
def prune_sync_logs(
    service: SyncJobsServiceDep,
    dry_run: bool = Query(default=False),
) -> dict[str, Any]:
    """Prune old `job_*.log` and `cli_*.log` files per `config/sync_jobs.yaml` retention rules."""
    result = service.prune_logs(dry_run=dry_run)
    return {"ok": True, **result}


@router.get("/api/jobs/console/latest", tags=["jobs"])
def list_console_logs(
    service: SyncJobsServiceDep,
    limit: int = Query(default=10, ge=1, le=50),
) -> dict[str, Any]:
    """Return the latest standalone terminal `taranga sync` logs mirrored to `web/logs/cli_*.log`."""
    return service.list_console_logs(limit=limit)


@router.get("/api/jobs/console/{log_name}/stream", tags=["jobs"])
async def stream_console_log(
    log_name: str,
    request: Request,
    service: SyncJobsServiceDep,
    auth_service: AuthServiceDep,
    offset: int = Query(default=0, ge=0),
) -> StreamingResponse:
    """Stream a standalone terminal `taranga sync` log (`cli_*.log`) via Server-Sent Events."""
    target_path, _initial_entry = service.resolve_console_log(log_name)

    async def _console_event_gen() -> AsyncIterator[str]:
        pos = offset
        last_status: str | None = None
        last_keepalive = asyncio.get_running_loop().time()

        while True:
            token = request.cookies.get(ADMIN_COOKIE_NAME)
            if not auth_service.is_authenticated(token) or await request.is_disconnected():
                break

            entry = service.find_console_log_entry(log_name)
            if entry is None:
                break

            if entry["status"] != last_status:
                last_status = entry["status"]
                yield f"event: status\ndata: {json.dumps(entry)}\n\n"

            chunk_sent = False
            if target_path.is_file():
                try:
                    with target_path.open("rb") as fh:
                        fh.seek(pos)
                        raw = fh.read(32768)
                        if raw:
                            pos += len(raw)
                            text = service.redact_log(raw.decode("utf-8", errors="replace"))
                            yield f"event: log\ndata: {json.dumps({'offset': pos, 'chunk': text})}\n\n"
                            chunk_sent = True
                except OSError:
                    pass

            if entry["status"] != "running" and not chunk_sent:
                yield f"event: done\ndata: {json.dumps(entry)}\n\n"
                break

            now_mono = asyncio.get_running_loop().time()
            if not chunk_sent and (now_mono - last_keepalive) >= 15.0:
                last_keepalive = now_mono
                yield ": keepalive\n\n"

            await asyncio.sleep(0.25 if chunk_sent else 0.4)

    return StreamingResponse(
        _console_event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/api/jobs/{job_id}", tags=["jobs"])
def get_job(
    job_id: int,
    service: SyncJobsServiceDep,
    include_log: bool = Query(default=False),
) -> dict[str, Any]:
    """Return metadata (and optional log tail) for a specific background job."""
    return {"job": service.get_job(job_id, include_log=include_log)}


@router.get("/api/jobs/{job_id}/stream", tags=["jobs"])
async def stream_job_logs(
    job_id: int,
    request: Request,
    service: SyncJobsServiceDep,
    auth_service: AuthServiceDep,
    offset: int = Query(default=0, ge=0),
) -> StreamingResponse:
    """Stream live job logs and stage transitions via Server-Sent Events (SSE)."""
    service.get_job(job_id)  # Raises 404 NotFoundError if job does not exist.

    async def _event_gen() -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        live_queue: asyncio.Queue[tuple[int, str] | None] = asyncio.Queue()
        subscribed = service.subscribe_job_logs(job_id, loop, live_queue)
        pos = offset
        last_state_key: tuple[Any, ...] | None = None
        last_keepalive = loop.time()

        try:
            while True:
                token = request.cookies.get(ADMIN_COOKIE_NAME)
                if not auth_service.is_authenticated(token) or await request.is_disconnected():
                    break

                try:
                    current = service.get_job(job_id)
                except Exception:
                    break

                state_key = (
                    current["status"],
                    current["current_stage"],
                    tuple(current["completed_stages"]),
                    tuple(current.get("skipped_stages") or ()),
                    current.get("current_substage"),
                    tuple(current.get("completed_substages") or ()),
                    current.get("substage_detail"),
                    json.dumps(current.get("stage_metrics") or {}, sort_keys=True),
                    current["exit_code"],
                )
                if state_key != last_state_key:
                    last_state_key = state_key
                    yield f"event: status\ndata: {json.dumps(current)}\n\n"

                log_path = Path(current["log_path"])
                chunk_sent = False
                if log_path.is_file():
                    try:
                        with log_path.open("rb") as fh:
                            fh.seek(pos)
                            raw = fh.read(32768)
                            if raw:
                                pos += len(raw)
                                text = service.redact_log(raw.decode("utf-8", errors="replace"))
                                yield f"event: log\ndata: {json.dumps({'offset': pos, 'chunk': text})}\n\n"
                                chunk_sent = True
                    except OSError:
                        pass

                if current["status"] not in ACTIVE_JOB_STATUSES and not chunk_sent:
                    yield f"event: done\ndata: {json.dumps(current)}\n\n"
                    break

                if chunk_sent:
                    continue

                if subscribed:
                    try:
                        pushed = await asyncio.wait_for(live_queue.get(), timeout=15.0)
                    except asyncio.TimeoutError:
                        last_keepalive = loop.time()
                        yield ": keepalive\n\n"
                        continue
                    if pushed is None:
                        continue
                    new_offset, text = pushed
                    if new_offset > pos:
                        pos = new_offset
                        safe_text = service.redact_log(text)
                        yield f"event: log\ndata: {json.dumps({'offset': pos, 'chunk': safe_text})}\n\n"
                    continue

                now_mono = loop.time()
                if (now_mono - last_keepalive) >= 15.0:
                    last_keepalive = now_mono
                    yield ": keepalive\n\n"
                await asyncio.sleep(0.4)
        finally:
            if subscribed:
                service.unsubscribe_job_logs(job_id, loop, live_queue)

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-store",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/api/jobs/{job_id}/cancel", tags=["jobs"])
def cancel_job(job_id: int, service: SyncJobsServiceDep) -> dict[str, Any]:
    """Cancel a running background sync job."""
    return {"ok": True, "job": service.cancel_job(job_id)}


@router.post("/api/jobs/{job_id}/rerun", status_code=201, tags=["jobs"])
def rerun_job(job_id: int, service: SyncJobsServiceDep) -> dict[str, Any]:
    """Re-launch a previous job with identical parameters."""
    return {"ok": True, "job": service.rerun_job(job_id)}


@router.get("/api/schedules", tags=["schedules"])
def list_schedules(service: SyncJobsServiceDep) -> dict[str, Any]:
    """Return all recurring background sync schedules."""
    return {"schedules": service.list_schedules()}


@router.post("/api/schedules", status_code=201, tags=["schedules"])
def create_schedule(
    payload: CreateScheduleRequest,
    service: SyncJobsServiceDep,
) -> dict[str, Any]:
    """Create a new daily, weekly, or staggered interval recurring sync schedule."""
    sched = service.create_schedule(
        name=payload.name,
        enabled=payload.enabled,
        cadence=payload.cadence,
        time_hhmm=payload.time_hhmm,
        weekday=payload.weekday,
        interval_minutes=payload.interval_minutes,
        window_start_hhmm=payload.window_start_hhmm,
        window_end_hhmm=payload.window_end_hhmm,
        rotate_stations=payload.rotate_stations,
        params=payload.params,
    )
    return {"ok": True, "schedule": sched}


@router.put("/api/schedules/{schedule_id}", tags=["schedules"])
def update_schedule(
    schedule_id: int,
    payload: UpdateScheduleRequest,
    service: SyncJobsServiceDep,
) -> dict[str, Any]:
    """Update or toggle an existing recurring sync schedule."""
    updates = {k: v for k, v in payload.model_dump(exclude_unset=True).items()}
    sched = service.update_schedule(schedule_id, updates)
    return {"ok": True, "schedule": sched}


@router.delete("/api/schedules/{schedule_id}", tags=["schedules"])
def delete_schedule(schedule_id: int, service: SyncJobsServiceDep) -> dict[str, Any]:
    """Delete a recurring sync schedule."""
    service.delete_schedule(schedule_id)
    return {"ok": True}


@router.post("/api/schedules/{schedule_id}/run", status_code=201, tags=["schedules"])
def trigger_schedule_now(schedule_id: int, service: SyncJobsServiceDep) -> dict[str, Any]:
    """Trigger a saved recurring schedule immediately in the background."""
    job = service.trigger_schedule_now(schedule_id)
    return {"ok": True, "job": job}
