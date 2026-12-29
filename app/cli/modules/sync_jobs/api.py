"""HTTP API wrapper for the sync_jobs CLI module (strictly HTTP-only)."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


def get_system_status(client: TarangaApiClient) -> dict[str, Any]:
    return client.get("/api/system/status")


def get_colab_usage(client: TarangaApiClient, *, refresh: bool = False) -> dict[str, Any]:
    return client.get("/api/colab/usage", params={"refresh": str(refresh).lower()})


def get_oci_status(client: TarangaApiClient, *, refresh: bool = False) -> dict[str, Any]:
    return client.get("/api/sync/oci-status", params={"refresh": str(refresh).lower()})


def restart_service(client: TarangaApiClient, *, force: bool = False, when_idle: bool = False) -> dict[str, Any]:
    return client.post(
        "/api/system/restart",
        params={"force": str(force).lower(), "when_idle": str(when_idle).lower()},
    )


def cancel_armed_restart(client: TarangaApiClient) -> dict[str, Any]:
    return client.delete("/api/system/restart")


def list_jobs(client: TarangaApiClient, *, limit: int = 25) -> dict[str, Any]:
    return client.get("/api/jobs", params={"limit": limit})


def get_job(client: TarangaApiClient, job_id: int, *, include_log: bool = False) -> dict[str, Any]:
    return client.get(f"/api/jobs/{job_id}", params={"include_log": str(include_log).lower()})


def start_sync_job(client: TarangaApiClient, payload: dict[str, Any]) -> dict[str, Any]:
    return client.post("/api/jobs/sync", json_body=payload)


def cancel_job(client: TarangaApiClient, job_id: int) -> dict[str, Any]:
    return client.post(f"/api/jobs/{job_id}/cancel")


def rerun_job(client: TarangaApiClient, job_id: int) -> dict[str, Any]:
    return client.post(f"/api/jobs/{job_id}/rerun")


def list_console_logs(client: TarangaApiClient, *, limit: int = 10) -> dict[str, Any]:
    return client.get("/api/jobs/console/latest", params={"limit": limit})


def prune_logs(client: TarangaApiClient, *, dry_run: bool = False) -> dict[str, Any]:
    return client.post("/api/jobs/logs/prune", params={"dry_run": str(dry_run).lower()})


def list_schedules(client: TarangaApiClient) -> dict[str, Any]:
    return client.get("/api/schedules")


def create_schedule(client: TarangaApiClient, payload: dict[str, Any]) -> dict[str, Any]:
    return client.post("/api/schedules", json_body=payload)


def update_schedule(client: TarangaApiClient, schedule_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    return client.put(f"/api/schedules/{schedule_id}", json_body=payload)


def delete_schedule(client: TarangaApiClient, schedule_id: int) -> dict[str, Any]:
    return client.delete(f"/api/schedules/{schedule_id}")


def run_schedule_now(client: TarangaApiClient, schedule_id: int) -> dict[str, Any]:
    return client.post(f"/api/schedules/{schedule_id}/run")
