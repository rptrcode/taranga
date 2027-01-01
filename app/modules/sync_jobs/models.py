"""Domain constants and internal records for the sync_jobs module."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

VALID_STAGES: tuple[str, ...] = ("pull", "pull_transcripts", "prep", "colab", "extract")
ACTIVE_JOB_STATUSES: frozenset[str] = frozenset({"queued", "running"})
TERMINAL_JOB_STATUSES: frozenset[str] = frozenset({"succeeded", "failed", "cancelled"})
VALID_DATE_MODES: frozenset[str] = frozenset({"all", "last_days", "custom", "today"})
VALID_CADENCES: frozenset[str] = frozenset({"daily", "weekly", "interval"})
CONSOLE_LOG_FILENAME_RE = re.compile(r"^cli_[A-Za-z0-9._-]+\.log$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
DDMMYY_RE = re.compile(r"^\d{6}$")


@dataclass(frozen=True)
class SyncJobsConfig:
    """Resolved live YAML configuration for sync_jobs."""

    logs_dir: Path
    pending_wavs_dir: Path
    ssh_host: str = "colorcode-vm"
    default_gpu: str = "T4"
    supported_gpus: tuple[str, ...] = ("T4", "L4", "A100")
    colab_usage_ttl_seconds: float = 30.0
    colab_usage_command: tuple[str, ...] = ("colab", "usage")
    runner_command: tuple[str, ...] = ("taranga", "sync")
    default_stages: tuple[str, ...] = VALID_STAGES
    scheduler_poll_interval_seconds: float = 15.0
    today_live_sync: dict[str, Any] = field(default_factory=dict)
    log_max_age_days: int = 14
    log_max_job_logs: int = 40
    log_max_console_logs: int = 20
    log_cleanup_interval_days: int = 7
    log_auto_prune_on_launch: bool = True
    log_redact_secrets: bool = True


@dataclass
class SyncJobRecord:
    """Persisted background sync job state."""

    id: int
    title: str
    status: str
    triggered_by: str
    schedule_id: int | None
    params: dict[str, Any]
    current_stage: str | None
    completed_stages: list[str]
    log_path: str
    pid: int | None
    exit_code: int | None
    summary_text: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    skipped_stages: list[str] = field(default_factory=list)
    current_substage: str | None = None
    completed_substages: list[str] = field(default_factory=list)
    substage_detail: str | None = None
    stage_metrics: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_dict(self, *, log_text: str | None = None) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "triggered_by": self.triggered_by,
            "schedule_id": self.schedule_id,
            "params": self.params,
            "current_stage": self.current_stage,
            "completed_stages": list(self.completed_stages),
            "skipped_stages": list(self.skipped_stages),
            "current_substage": self.current_substage,
            "completed_substages": list(self.completed_substages),
            "substage_detail": self.substage_detail,
            "stage_metrics": dict(self.stage_metrics),
            "log_path": self.log_path,
            "pid": self.pid,
            "exit_code": self.exit_code,
            "summary_text": self.summary_text,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }
        if log_text is not None:
            payload["log_text"] = log_text
        return payload


@dataclass
class SyncScheduleRecord:
    """Persisted recurring background sync schedule (daily, weekly, or interval)."""

    id: int
    name: str
    enabled: bool
    cadence: str
    time_hhmm: str
    weekday: int | None
    interval_minutes: int | None
    window_start_hhmm: str | None
    window_end_hhmm: str | None
    rotate_stations: bool
    rotation_index: int
    params: dict[str, Any]
    last_run_at: str | None
    next_run_at: str | None
    last_job_id: int | None
    created_at: str
    updated_at: str

    def next_station(self) -> str | None:
        """Return the station scheduled for the next interval slot when rotation is enabled."""
        if not self.rotate_stations:
            return None
        stations = self.params.get("stations")
        if not isinstance(stations, list) or not stations:
            return None
        return str(stations[self.rotation_index % len(stations)])

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "cadence": self.cadence,
            "time_hhmm": self.time_hhmm,
            "weekday": self.weekday,
            "interval_minutes": self.interval_minutes,
            "window_start_hhmm": self.window_start_hhmm,
            "window_end_hhmm": self.window_end_hhmm,
            "rotate_stations": self.rotate_stations,
            "rotation_index": self.rotation_index,
            "next_station": self.next_station(),
            "params": self.params,
            "last_run_at": self.last_run_at,
            "next_run_at": self.next_run_at,
            "last_job_id": self.last_job_id,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }
