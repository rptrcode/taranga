"""Protocol interfaces for the sync_jobs module (enforcing pure service DI)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Protocol

from .models import SyncJobRecord, SyncJobsConfig, SyncScheduleRecord


class SyncConfigProviderProtocol(Protocol):
    """Live YAML configuration provider for sync_jobs."""

    def get_config(self) -> SyncJobsConfig: ...


class SyncJobsRepositoryProtocol(Protocol):
    """Persistence contract for background sync jobs and recurring schedules."""

    def list_jobs(self, *, limit: int = 25) -> list[SyncJobRecord]: ...

    def get_job(self, job_id: int) -> SyncJobRecord | None: ...

    def get_active_job(self) -> SyncJobRecord | None: ...

    def create_job(
        self,
        *,
        title: str,
        triggered_by: str,
        schedule_id: int | None,
        params: dict[str, Any],
        log_path: str,
        created_at: str,
    ) -> SyncJobRecord: ...

    def update_job(self, job_id: int, **fields: Any) -> SyncJobRecord | None: ...

    def list_schedules(self) -> list[SyncScheduleRecord]: ...

    def get_schedule(self, schedule_id: int) -> SyncScheduleRecord | None: ...

    def create_schedule(
        self,
        *,
        name: str,
        enabled: bool,
        cadence: str,
        time_hhmm: str,
        weekday: int | None,
        interval_minutes: int | None,
        window_start_hhmm: str | None,
        window_end_hhmm: str | None,
        rotate_stations: bool,
        rotation_index: int,
        params: dict[str, Any],
        next_run_at: str | None,
        now_iso: str,
    ) -> SyncScheduleRecord: ...

    def update_schedule(self, schedule_id: int, updates: dict[str, Any]) -> SyncScheduleRecord | None: ...

    def delete_schedule(self, schedule_id: int) -> bool: ...


class SyncCommandRunnerProtocol(Protocol):
    """Detached background runner contract (swappable for Step 11 cli_pipeline)."""

    def launch(
        self,
        *,
        job_id: int,
        params: dict[str, Any],
        log_path: Path,
        on_update: Callable[[int, dict[str, Any]], None],
    ) -> int: ...

    def cancel(self, *, job_id: int, pid: int | None) -> bool: ...


class ColabUsageProviderProtocol(Protocol):
    """Fetches live Google Colab compute-unit quota and active assignments."""

    def fetch_usage(self) -> dict[str, Any]: ...


class SystemStatusProviderProtocol(Protocol):
    """Collects local archive, pending WAVs, schedule cache, disk, and config status."""

    def collect_status(self, config: SyncJobsConfig) -> dict[str, Any]: ...


class OciStatusProviderProtocol(Protocol):
    """Fetches remote OCI watcher status, disk, bulletin WAV queue, and live Colab progress table."""

    def fetch_oci_status(self, config: SyncJobsConfig) -> dict[str, Any]: ...


class ServiceRestarterProtocol(Protocol):
    """Triggers a clean delayed restart of the local backend service."""

    def restart_service(self) -> dict[str, Any]: ...


class ConsoleLogProviderProtocol(Protocol):
    """Lists and resolves standalone terminal `taranga sync` logs (`cli_*.log`)."""

    def list_console_logs(self, logs_dir: Path, *, limit: int = 10) -> list[dict[str, Any]]: ...

    def resolve_console_log(self, logs_dir: Path, log_name: str) -> Path | None: ...
