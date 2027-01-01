"""JSON runtime persistence and live YAML configuration provider for sync_jobs."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.json_store import JsonFileStore

from .models import ACTIVE_JOB_STATUSES, SyncJobRecord, SyncJobsConfig, SyncScheduleRecord, VALID_STAGES

_LOG = logging.getLogger(__name__)

_ALLOWED_JOB_UPDATE_FIELDS = frozenset({
    "title",
    "status",
    "current_stage",
    "completed_stages",
    "skipped_stages",
    "current_substage",
    "completed_substages",
    "substage_detail",
    "stage_metrics",
    "log_path",
    "pid",
    "exit_code",
    "summary_text",
    "started_at",
    "finished_at",
})

_ALLOWED_SCHEDULE_UPDATE_FIELDS = frozenset({
    "name",
    "enabled",
    "cadence",
    "time_hhmm",
    "weekday",
    "interval_minutes",
    "window_start_hhmm",
    "window_end_hhmm",
    "rotate_stations",
    "rotation_index",
    "params",
    "last_run_at",
    "next_run_at",
    "last_job_id",
    "updated_at",
})


class YamlSyncConfigProvider:
    """Live mtime-cached loader for `config/sync_jobs.yaml`."""

    def __init__(self, config_path: Path, *, project_root: Path | None = None) -> None:
        self._path = Path(config_path)
        self._root = (project_root or self._path.resolve().parent.parent).resolve()
        self._cached_mtime: float | None = None
        self._cached: SyncJobsConfig | None = None

    def get_config(self) -> SyncJobsConfig:
        mtime = self._path.stat().st_mtime if self._path.is_file() else -1.0
        if self._cached is not None and self._cached_mtime == mtime:
            return self._cached

        raw = load_yaml_mapping(self._path)
        colab_raw = raw.get("colab") if isinstance(raw.get("colab"), dict) else {}
        runner_raw = raw.get("runner") if isinstance(raw.get("runner"), dict) else {}
        pull_raw = raw.get("remote_pull") if isinstance(raw.get("remote_pull"), dict) else {}
        sched_raw = raw.get("scheduler") if isinstance(raw.get("scheduler"), dict) else {}
        today_raw = raw.get("today_live_sync") if isinstance(raw.get("today_live_sync"), dict) else {}
        retention_raw = raw.get("log_retention") if isinstance(raw.get("log_retention"), dict) else {}

        logs_dir = self._resolve_rel(raw.get("logs_dir"), self._root / "web" / "logs")
        pending_wavs_dir = self._resolve_rel(raw.get("pending_wavs_dir"), self._root / "web" / "pending_wavs")

        supported_gpus = _as_str_tuple(colab_raw.get("supported_gpus"), ("T4", "L4", "A100"))
        default_gpu = str(colab_raw.get("default_gpu") or "T4").strip() or "T4"
        usage_ttl = _as_positive_float(colab_raw.get("usage_ttl_seconds"), 30.0)
        usage_cmd = _as_str_tuple(colab_raw.get("usage_command"), ("colab", "usage"))
        runner_cmd = _as_str_tuple(runner_raw.get("command"), ("taranga", "sync"))
        default_stages = _as_str_tuple(runner_raw.get("default_stages"), VALID_STAGES)
        poll_sec = _as_positive_float(sched_raw.get("poll_interval_seconds"), 15.0)
        ssh_host = str(pull_raw.get("ssh_host") or "colorcode-vm").strip() or "colorcode-vm"

        cfg = SyncJobsConfig(
            logs_dir=logs_dir,
            pending_wavs_dir=pending_wavs_dir,
            ssh_host=ssh_host,
            default_gpu=default_gpu,
            supported_gpus=supported_gpus,
            colab_usage_ttl_seconds=usage_ttl,
            colab_usage_command=usage_cmd,
            runner_command=runner_cmd,
            default_stages=default_stages,
            scheduler_poll_interval_seconds=poll_sec,
            today_live_sync=dict(today_raw),
            log_max_age_days=_as_non_negative_int(retention_raw.get("max_age_days"), 14),
            log_max_job_logs=_as_non_negative_int(retention_raw.get("max_job_logs"), 40),
            log_max_console_logs=_as_non_negative_int(retention_raw.get("max_console_logs"), 20),
            log_cleanup_interval_days=max(1, _as_non_negative_int(retention_raw.get("cleanup_interval_days"), 7)),
            log_auto_prune_on_launch=bool(retention_raw.get("auto_prune_on_launch", True)),
            log_redact_secrets=bool(retention_raw.get("redact_secrets", True)),
        )
        self._cached_mtime = mtime
        self._cached = cfg
        return cfg

    def _resolve_rel(self, value: Any, fallback: Path) -> Path:
        if not value or not isinstance(value, str):
            return fallback.resolve()
        candidate = Path(value).expanduser()
        if not candidate.is_absolute():
            candidate = self._root / candidate
        return candidate.resolve()


class SyncJobsRepository:
    """Thread-safe JSON runtime repository for `sync_jobs` and `sync_schedules` (`sync_state.json`)."""

    def __init__(self, state_path: Path) -> None:
        self._store = JsonFileStore(
            Path(state_path),
            default_factory=lambda: {
                "next_job_id": 1,
                "next_schedule_id": 1,
                "jobs": [],
                "schedules": [],
            },
        )

    def list_jobs(self, *, limit: int = 25) -> list[SyncJobRecord]:
        data = self._store.read()
        raw_jobs = data.get("jobs") if isinstance(data.get("jobs"), list) else []
        capped = max(1, min(limit, 100))
        records = [_dict_to_job(item) for item in raw_jobs if isinstance(item, dict)]
        records.sort(key=lambda r: r.id, reverse=True)
        return records[:capped]

    def get_job(self, job_id: int) -> SyncJobRecord | None:
        data = self._store.read()
        raw_jobs = data.get("jobs") if isinstance(data.get("jobs"), list) else []
        for item in raw_jobs:
            if isinstance(item, dict) and int(item.get("id", -1)) == job_id:
                return _dict_to_job(item)
        return None

    def get_active_job(self) -> SyncJobRecord | None:
        data = self._store.read()
        raw_jobs = data.get("jobs") if isinstance(data.get("jobs"), list) else []
        active = [
            _dict_to_job(item)
            for item in raw_jobs
            if isinstance(item, dict) and str(item.get("status", "")) in ACTIVE_JOB_STATUSES
        ]
        if not active:
            return None
        active.sort(key=lambda r: r.id, reverse=True)
        return active[0]

    def create_job(
        self,
        *,
        title: str,
        triggered_by: str,
        schedule_id: int | None,
        params: dict[str, Any],
        log_path: str,
        created_at: str,
    ) -> SyncJobRecord:
        def _apply(state: dict[str, Any]) -> SyncJobRecord:
            jobs = state.setdefault("jobs", [])
            next_id = _allocate_job_id(state, jobs)
            entry: dict[str, Any] = {
                "id": next_id,
                "title": title,
                "status": "queued",
                "triggered_by": triggered_by,
                "schedule_id": schedule_id,
                "params": dict(params),
                "current_stage": None,
                "completed_stages": [],
                "skipped_stages": [],
                "current_substage": None,
                "completed_substages": [],
                "substage_detail": None,
                "stage_metrics": {},
                "log_path": log_path,
                "pid": None,
                "exit_code": None,
                "summary_text": None,
                "created_at": created_at,
                "started_at": None,
                "finished_at": None,
            }
            jobs[:] = [item for item in jobs if not isinstance(item, dict) or int(item.get("id", -1)) != next_id]
            jobs.append(entry)
            state["next_job_id"] = 1 if next_id == 999 else next_id + 1
            return _dict_to_job(entry)

        return self._store.mutate(_apply)

    def update_job(self, job_id: int, **fields: Any) -> SyncJobRecord | None:
        prepared: dict[str, Any] = {}
        for key, value in fields.items():
            if key in {"completed_stages", "skipped_stages", "completed_substages"}:
                prepared[key] = [str(x) for x in value] if isinstance(value, list) else []
            elif key == "stage_metrics":
                prepared["stage_metrics"] = dict(value) if isinstance(value, dict) else {}
            elif key in _ALLOWED_JOB_UPDATE_FIELDS:
                prepared[key] = value
        if not prepared:
            return self.get_job(job_id)

        def _apply(state: dict[str, Any]) -> SyncJobRecord | None:
            jobs = state.setdefault("jobs", [])
            for entry in jobs:
                if isinstance(entry, dict) and int(entry.get("id", -1)) == job_id:
                    entry.update(prepared)
                    return _dict_to_job(entry)
            return None

        return self._store.mutate(_apply)

    def list_schedules(self) -> list[SyncScheduleRecord]:
        data = self._store.read()
        raw_schedules = data.get("schedules") if isinstance(data.get("schedules"), list) else []
        records = [_dict_to_schedule(item) for item in raw_schedules if isinstance(item, dict)]
        records.sort(key=lambda r: r.id)
        return records

    def get_schedule(self, schedule_id: int) -> SyncScheduleRecord | None:
        data = self._store.read()
        raw_schedules = data.get("schedules") if isinstance(data.get("schedules"), list) else []
        for item in raw_schedules:
            if isinstance(item, dict) and int(item.get("id", -1)) == schedule_id:
                return _dict_to_schedule(item)
        return None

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
    ) -> SyncScheduleRecord:
        def _apply(state: dict[str, Any]) -> SyncScheduleRecord:
            schedules = state.setdefault("schedules", [])
            next_id = max(int(state.get("next_schedule_id", 1)), _max_id(schedules) + 1)
            entry: dict[str, Any] = {
                "id": next_id,
                "name": name,
                "enabled": bool(enabled),
                "cadence": cadence,
                "time_hhmm": time_hhmm,
                "weekday": weekday,
                "interval_minutes": interval_minutes,
                "window_start_hhmm": window_start_hhmm,
                "window_end_hhmm": window_end_hhmm,
                "rotate_stations": bool(rotate_stations),
                "rotation_index": int(rotation_index),
                "params": dict(params),
                "last_run_at": None,
                "next_run_at": next_run_at,
                "last_job_id": None,
                "created_at": now_iso,
                "updated_at": now_iso,
            }
            schedules.append(entry)
            state["next_schedule_id"] = next_id + 1
            return _dict_to_schedule(entry)

        return self._store.mutate(_apply)

    def update_schedule(self, schedule_id: int, updates: dict[str, Any]) -> SyncScheduleRecord | None:
        prepared: dict[str, Any] = {}
        for key, value in updates.items():
            if key == "params":
                prepared["params"] = dict(value) if isinstance(value, dict) else {}
            elif key in {"enabled", "rotate_stations"}:
                prepared[key] = bool(value)
            elif key in _ALLOWED_SCHEDULE_UPDATE_FIELDS:
                prepared[key] = value
        if not prepared:
            return self.get_schedule(schedule_id)

        def _apply(state: dict[str, Any]) -> SyncScheduleRecord | None:
            schedules = state.setdefault("schedules", [])
            for entry in schedules:
                if isinstance(entry, dict) and int(entry.get("id", -1)) == schedule_id:
                    entry.update(prepared)
                    return _dict_to_schedule(entry)
            return None

        return self._store.mutate(_apply)

    def delete_schedule(self, schedule_id: int) -> bool:
        def _apply(state: dict[str, Any]) -> bool:
            schedules = state.setdefault("schedules", [])
            before = len(schedules)
            state["schedules"] = [
                entry
                for entry in schedules
                if not (isinstance(entry, dict) and int(entry.get("id", -1)) == schedule_id)
            ]
            return len(state["schedules"]) < before

        return self._store.mutate(_apply)


def _max_id(items: list[Any]) -> int:
    highest = 0
    for item in items:
        if isinstance(item, dict):
            try:
                highest = max(highest, int(item.get("id", 0)))
            except (TypeError, ValueError):
                pass
    return highest


def _entry_id(item: dict[str, Any]) -> int:
    try:
        return int(item.get("id", -1))
    except (TypeError, ValueError):
        return -1


def _allocate_job_id(state: dict[str, Any], jobs: list[Any]) -> int:
    """Allocate a local 1–999 job ID, recycling only completed records."""
    try:
        candidate = int(state.get("next_job_id", 1))
    except (TypeError, ValueError):
        candidate = 1
    if not 1 <= candidate <= 999:
        candidate = 1

    for offset in range(999):
        job_id = ((candidate - 1 + offset) % 999) + 1
        matching = [item for item in jobs if isinstance(item, dict) and _entry_id(item) == job_id]
        if any(str(item.get("status", "")) in ACTIVE_JOB_STATUSES for item in matching):
            continue
        jobs[:] = [item for item in jobs if not isinstance(item, dict) or _entry_id(item) != job_id]
        return job_id
    raise RuntimeError("All 999 sync job IDs are occupied by active jobs")


def _dict_to_job(row: dict[str, Any]) -> SyncJobRecord:
    raw_params = row.get("params")
    raw_stages = row.get("completed_stages")
    raw_skipped = row.get("skipped_stages")
    raw_completed_subs = row.get("completed_substages")
    raw_metrics = row.get("stage_metrics")
    return SyncJobRecord(
        id=int(row["id"]),
        title=str(row["title"]),
        status=str(row["status"]),
        triggered_by=str(row["triggered_by"]),
        schedule_id=int(row["schedule_id"]) if row.get("schedule_id") is not None else None,
        params=dict(raw_params) if isinstance(raw_params, dict) else {},
        current_stage=str(row["current_stage"]) if row.get("current_stage") else None,
        completed_stages=[str(x) for x in raw_stages] if isinstance(raw_stages, list) else [],
        skipped_stages=[str(x) for x in raw_skipped] if isinstance(raw_skipped, list) else [],
        current_substage=str(row["current_substage"]) if row.get("current_substage") else None,
        completed_substages=[str(x) for x in raw_completed_subs] if isinstance(raw_completed_subs, list) else [],
        substage_detail=str(row["substage_detail"]) if row.get("substage_detail") else None,
        stage_metrics=dict(raw_metrics) if isinstance(raw_metrics, dict) else {},
        log_path=str(row["log_path"]),
        pid=int(row["pid"]) if row.get("pid") is not None else None,
        exit_code=int(row["exit_code"]) if row.get("exit_code") is not None else None,
        summary_text=str(row["summary_text"]) if row.get("summary_text") is not None else None,
        created_at=str(row["created_at"]),
        started_at=str(row["started_at"]) if row.get("started_at") else None,
        finished_at=str(row["finished_at"]) if row.get("finished_at") else None,
    )


def _dict_to_schedule(row: dict[str, Any]) -> SyncScheduleRecord:
    raw_params = row.get("params")
    return SyncScheduleRecord(
        id=int(row["id"]),
        name=str(row["name"]),
        enabled=bool(row.get("enabled", True)),
        cadence=str(row["cadence"]),
        time_hhmm=str(row["time_hhmm"]),
        weekday=int(row["weekday"]) if row.get("weekday") is not None else None,
        interval_minutes=int(row["interval_minutes"]) if row.get("interval_minutes") is not None else None,
        window_start_hhmm=str(row["window_start_hhmm"]) if row.get("window_start_hhmm") else None,
        window_end_hhmm=str(row["window_end_hhmm"]) if row.get("window_end_hhmm") else None,
        rotate_stations=bool(row.get("rotate_stations", False)),
        rotation_index=int(row.get("rotation_index") or 0),
        params=dict(raw_params) if isinstance(raw_params, dict) else {},
        last_run_at=str(row["last_run_at"]) if row.get("last_run_at") else None,
        next_run_at=str(row["next_run_at"]) if row.get("next_run_at") else None,
        last_job_id=int(row["last_job_id"]) if row.get("last_job_id") is not None else None,
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
    )


def _as_str_tuple(raw: Any, fallback: tuple[str, ...]) -> tuple[str, ...]:
    if isinstance(raw, list):
        items = tuple(str(x).strip() for x in raw if str(x).strip())
        if items:
            return items
    return fallback


def _as_positive_float(raw: Any, fallback: float) -> float:
    try:
        val = float(raw)
        return val if val > 0 else fallback
    except (TypeError, ValueError):
        return fallback


def _as_non_negative_int(raw: Any, fallback: int) -> int:
    try:
        val = int(raw)
        return val if val >= 0 else fallback
    except (TypeError, ValueError):
        return fallback
