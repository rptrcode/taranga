"""Pure business logic for system status, Colab quota caching, background sync jobs, and recurring schedules."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
import threading
import time
from typing import Any, Callable

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.core.timezone import IST, now_ist

from .eta import record_job_eta, record_oci_eta
from .interfaces import (
    ColabUsageProviderProtocol,
    ConsoleLogProviderProtocol,
    OciStatusProviderProtocol,
    ServiceRestarterProtocol,
    SyncCommandRunnerProtocol,
    SyncConfigProviderProtocol,
    SyncJobsRepositoryProtocol,
    SystemStatusProviderProtocol,
)
from .log_hygiene import prune_old_logs, redact_log_text
from .models import (
    ACTIVE_JOB_STATUSES,
    CONSOLE_LOG_FILENAME_RE,
    DDMMYY_RE,
    HHMM_RE,
    SyncJobRecord,
    SyncScheduleRecord,
    VALID_CADENCES,
    VALID_DATE_MODES,
    VALID_STAGES,
)
from .progress_parser import order_stages, parse_job_log_progress

_LOG = logging.getLogger(__name__)


class SyncJobsService:
    """Pure service orchestrating sync jobs, Colab usage cache, console logs, and recurring schedules."""

    def __init__(
        self,
        *,
        repository: SyncJobsRepositoryProtocol,
        runner: SyncCommandRunnerProtocol,
        colab_usage_provider: ColabUsageProviderProtocol,
        system_status_provider: SystemStatusProviderProtocol,
        console_log_provider: ConsoleLogProviderProtocol,
        config_provider: SyncConfigProviderProtocol,
        oci_status_provider: OciStatusProviderProtocol | None = None,
        service_restarter: ServiceRestarterProtocol | None = None,
        on_schedule_change: Callable[[], None] | None = None,
    ) -> None:
        self._repo = repository
        self._runner = runner
        self._colab_provider = colab_usage_provider
        self._status_provider = system_status_provider
        self._console_provider = console_log_provider
        self._config_provider = config_provider
        self._oci_provider = oci_status_provider
        self._service_restarter = service_restarter
        self._on_schedule_change = on_schedule_change
        self._colab_lock = threading.Lock()
        self._colab_cache_ts: float = 0.0
        self._colab_cache_data: dict[str, Any] | None = None
        self._oci_lock = threading.Lock()
        self._oci_cache_ts: float = 0.0
        self._oci_cache_data: dict[str, Any] | None = None
        self._restart_lock = threading.Lock()
        self._restart_after_job: bool = False
        self._launch_lock = threading.Lock()
        self._on_job_failed: Callable[[dict[str, Any]], None] | None = None
        self._eta_observations: dict[int, dict[str, Any]] = {}
        self._eta_completed_jobs: set[int] = set()
        self._eta_lock = threading.Lock()
        self._oci_eta_observations: dict[int, dict[str, Any]] = {}
        self._oci_eta_completed_runs: set[int] = set()
        self._oci_eta_lock = threading.Lock()

    def set_on_schedule_change(self, callback: Callable[[], None] | None) -> None:
        """Register or clear the callback invoked whenever recurring schedules change."""
        self._on_schedule_change = callback

    def set_on_job_failed(self, callback: Callable[[dict[str, Any]], None] | None) -> None:
        """Register or clear the callback invoked immediately when a background sync job fails."""
        self._on_job_failed = callback

    def subscribe_job_logs(self, job_id: int, loop: Any, queue: Any) -> bool:
        """Subscribe to live stdout/stderr chunks for an active job if the runner supports push."""
        fn = getattr(self._runner, "subscribe_logs", None)
        if callable(fn):
            fn(job_id, loop, queue)
            return True
        return False

    def unsubscribe_job_logs(self, job_id: int, loop: Any, queue: Any) -> None:
        """Unsubscribe from live stdout/stderr chunks for a job."""
        fn = getattr(self._runner, "unsubscribe_logs", None)
        if callable(fn):
            fn(job_id, loop, queue)

    def _notify_schedule_change(self) -> None:
        cb = self._on_schedule_change
        if cb is not None:
            try:
                cb()
            except Exception:
                _LOG.debug("on_schedule_change callback failed", exc_info=True)

    def get_scheduler_interval_seconds(self) -> float:
        """Return the configured recurring scheduler poll interval in seconds."""
        return self._config_provider.get_config().scheduler_poll_interval_seconds

    def seconds_until_next_due(self, *, now: datetime | None = None) -> float | None:
        """Return seconds until the earliest enabled schedule's next_run_at, or None if none enabled."""
        local_now = now or _local_now()
        now_utc = local_now.astimezone(timezone.utc)
        earliest: datetime | None = None

        for sched in self._repo.list_schedules():
            if not sched.enabled or not sched.next_run_at:
                continue
            try:
                due_at = datetime.fromisoformat(sched.next_run_at)
                if due_at.tzinfo is None:
                    due_at = due_at.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if earliest is None or due_at < earliest:
                earliest = due_at

        if earliest is None:
            return None
        return max(0.0, (earliest - now_utc).total_seconds())

    def get_system_status(self) -> dict[str, Any]:
        """Return live archive, pending WAV, extract cache, disk, OCI/Colab config, restart state, and active job."""
        cfg = self._config_provider.get_config()
        payload = self._status_provider.collect_status(cfg)
        active = self._repo.get_active_job()
        payload["active_job"] = _hydrate_job_dict(active) if active is not None else None
        restart_info = dict(payload.get("service_restart") or {"pending": False, "changed_count": 0, "changed_files": []})
        with self._restart_lock:
            armed = self._restart_after_job
        restart_info["active_job_blocking"] = active is not None
        restart_info["active_job_id"] = active.id if active is not None else None
        restart_info["restart_after_job_armed"] = armed
        restart_info["restart_supported"] = self._service_restarter is not None
        payload["service_restart"] = restart_info
        return payload

    def restart_service(self, *, force: bool = False, when_idle: bool = False) -> dict[str, Any]:
        """Trigger a clean delayed service restart, or arm deferred auto-restart when a sync job is active."""
        if self._service_restarter is None:
            return {"ok": False, "restarting": False, "supported": False, "error": "Service restarter is not configured."}
        active = self._repo.get_active_job()
        if active is not None and not force:
            if when_idle:
                with self._restart_lock:
                    self._restart_after_job = True
                _LOG.info("Armed deferred service restart after active job #%d finishes.", active.id)
                return {
                    "ok": True,
                    "restarting": False,
                    "armed": True,
                    "waiting_for_job_id": active.id,
                }
            raise ConflictError(
                f"Sync job #{active.id} is currently {active.status}; wait for it to finish, "
                "arm Restart After Job, or pass force=true."
            )
        with self._restart_lock:
            self._restart_after_job = False
        result = self._service_restarter.restart_service()
        return {"ok": bool(result.get("restarting")), "armed": False, **result}

    def cancel_armed_restart(self) -> dict[str, Any]:
        """Disarm a pending restart-after-job trigger."""
        with self._restart_lock:
            was_armed = self._restart_after_job
            self._restart_after_job = False
        return {"ok": True, "armed": False, "was_armed": was_armed}

    def _maybe_trigger_armed_restart(self) -> None:
        if self._service_restarter is None:
            return
        with self._restart_lock:
            if not self._restart_after_job:
                return
            if self._repo.get_active_job() is not None:
                return
            self._restart_after_job = False
        _LOG.info("Active sync job finished; triggering armed service restart.")
        try:
            self._service_restarter.restart_service()
        except Exception:
            _LOG.warning("Armed service restart failed", exc_info=True)

    def get_colab_usage(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return live Google Colab compute-unit quota with a thread-safe TTL cache."""
        ttl = self._config_provider.get_config().colab_usage_ttl_seconds
        now = time.monotonic()
        with self._colab_lock:
            if not refresh and self._colab_cache_data is not None and (now - self._colab_cache_ts) < ttl:
                return {**self._colab_cache_data, "cached": True}

        fresh = self._colab_provider.fetch_usage()
        with self._colab_lock:
            self._colab_cache_ts = time.monotonic()
            self._colab_cache_data = dict(fresh)
        return {**fresh, "cached": False}

    def get_oci_status(self, *, refresh: bool = False) -> dict[str, Any]:
        """Return OCI watcher health, disk, bulletin WAV queue, and live Colab progress table (15s TTL)."""
        cfg = self._config_provider.get_config()
        if self._oci_provider is None:
            return {
                "available": False,
                "ssh_host": cfg.ssh_host,
                "error": "OCI status provider is not configured.",
                "cached": False,
            }
        ttl = 15.0
        now = time.monotonic()
        with self._oci_lock:
            if not refresh and self._oci_cache_data is not None and (now - self._oci_cache_ts) < ttl:
                return {**self._oci_cache_data, "cached": True}

        fresh = self._oci_provider.fetch_oci_status(cfg)
        with self._oci_lock:
            self._oci_cache_ts = time.monotonic()
            self._oci_cache_data = dict(fresh)
        with self._oci_eta_lock:
            record_oci_eta(fresh, _local_now(), self._oci_eta_observations, self._oci_eta_completed_runs)
        return {**fresh, "cached": False}

    def get_public_capture_summary(self) -> dict[str, Any]:
        """Return safe, listener-facing live capture counts without exposing hostnames, PIDs, or paths."""
        status = self.get_oci_status(refresh=False)
        if not status.get("available"):
            return {
                "available": False,
                "shravana_active": False,
                "capturing_count": 0,
                "total_stations": 0,
                "checked_at": status.get("checked_at"),
            }
        capture = status.get("capture") if isinstance(status.get("capture"), dict) else {}
        return {
            "available": True,
            "shravana_active": bool(capture.get("shravana_active")),
            "capturing_count": int(capture.get("capturing_count") or 0),
            "total_stations": int(capture.get("total_stations") or 0),
            "checked_at": status.get("checked_at"),
        }

    def list_jobs(self, *, limit: int = 25) -> dict[str, Any]:
        """Return recent background sync jobs and the currently active job ID."""
        records = self._repo.list_jobs(limit=limit)
        active = self._repo.get_active_job()
        now = _local_now()
        # Polling supplements runner updates and keeps estimates flowing during quiet stages.
        with self._eta_lock:
            for record in records:
                metrics = _hydrate_job_dict(record).get("stage_metrics", {})
                record_job_eta(
                    replace(record, stage_metrics=metrics), records, now,
                    self._eta_observations, self._eta_completed_jobs,
                )
        # Hydrate active job and the most recent job so Pipeline State always shows dynamic telemetry.
        hydrated = [
            _hydrate_job_dict(r) if (idx == 0 or r.status in ACTIVE_JOB_STATUSES) else r.to_dict()
            for idx, r in enumerate(records)
        ]
        return {
            "jobs": hydrated,
            "active_job_id": active.id if active is not None else None,
        }

    def _record_job_eta(self, record: SyncJobRecord) -> None:
        """Record host ETA observations from runner lifecycle updates without a UI poll."""
        history = self._repo.list_jobs(limit=100)
        metrics = _hydrate_job_dict(record).get("stage_metrics", {})
        candidate = replace(record, stage_metrics=metrics)
        history = [candidate if item.id == record.id else item for item in history]
        with self._eta_lock:
            record_job_eta(candidate, history, _local_now(), self._eta_observations, self._eta_completed_jobs)

    def redact_log(self, text: str) -> str:
        """Scrub secrets from log text when `log_retention.redact_secrets` is enabled."""
        if not text:
            return text
        if self._config_provider.get_config().log_redact_secrets:
            return redact_log_text(text)
        return text

    def prune_logs(self, *, dry_run: bool = False) -> dict[str, Any]:
        """Prune old `job_*.log` and `cli_*.log` files using live YAML retention limits."""
        cfg = self._config_provider.get_config()
        active_paths: set[Path] = set()
        active_job = self._repo.get_active_job()
        if active_job is not None and active_job.log_path:
            active_paths.add(Path(active_job.log_path))
        for item in self._console_provider.list_console_logs(cfg.logs_dir, limit=50):
            if item.get("status") == "running" and item.get("log_name"):
                resolved = self._console_provider.resolve_console_log(cfg.logs_dir, str(item["log_name"]))
                if resolved is not None:
                    active_paths.add(resolved)
        return prune_old_logs(
            cfg.logs_dir,
            max_age_days=cfg.log_max_age_days,
            max_job_logs=cfg.log_max_job_logs,
            max_console_logs=cfg.log_max_console_logs,
            active_log_paths=active_paths,
            dry_run=dry_run,
        )

    def log_cleanup_interval_seconds(self) -> int:
        """Return the configured interval for periodic host log cleanup."""
        return max(1, self._config_provider.get_config().log_cleanup_interval_days) * 24 * 60 * 60

    def get_job(self, job_id: int, *, include_log: bool = False) -> dict[str, Any]:
        """Return metadata (and optional log tail) for a specific job or raise NotFoundError."""
        record = self._repo.get_job(job_id)
        if record is None:
            raise NotFoundError(f"Job #{job_id} not found")
        log_text: str | None = None
        if include_log:
            log_text = self.redact_log(_read_log_tail(Path(record.log_path)))
        return _hydrate_job_dict(record, log_text=log_text)

    def start_sync_job(
        self,
        raw_params: dict[str, Any],
        *,
        triggered_by: str = "manual",
        schedule_id: int | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Validate params, ensure no conflicting active job, persist, and launch in background."""
        cfg = self._config_provider.get_config()
        local_now = now or _local_now()
        params = self._normalize_job_params(raw_params, cfg.default_gpu, local_now)
        title = _build_job_title(params)

        with self._launch_lock:
            active = self._repo.get_active_job()
            if active is not None:
                raise ConflictError(f"Job #{active.id} ({active.title}) is already {active.status}")

            created_iso = local_now.astimezone(IST).isoformat()
            placeholder_log = str(cfg.logs_dir / "pending.log")
            record = self._repo.create_job(
                title=title,
                triggered_by=triggered_by,
                schedule_id=schedule_id,
                params=params,
                log_path=placeholder_log,
                created_at=created_iso,
            )
            final_log = cfg.logs_dir / f"job_{record.id}.log"
            updated = self._repo.update_job(record.id, log_path=str(final_log)) or record

            def _on_update(jid: int, fields: dict[str, Any]) -> None:
                updated_rec = self._repo.update_job(jid, **fields)
                if updated_rec is not None:
                    self._record_job_eta(updated_rec)
                new_status = fields.get("status")
                if new_status == "failed" and self._on_job_failed is not None:
                    try:
                        payload = updated_rec.to_dict() if updated_rec is not None else {"id": jid, **fields}
                        self._on_job_failed(payload)
                    except Exception:
                        _LOG.debug("on_job_failed callback raised", exc_info=True)
                if new_status in {"succeeded", "failed", "cancelled"}:
                    self._maybe_trigger_armed_restart()

            self._runner.launch(
                job_id=updated.id,
                params=params,
                log_path=final_log,
                on_update=_on_update,
            )
            if cfg.log_auto_prune_on_launch:
                try:
                    self.prune_logs(dry_run=False)
                except Exception as exc:
                    _LOG.warning("Auto log prune failed on job #%d launch: %s", updated.id, exc)
            latest = self._repo.get_job(updated.id) or updated
            return latest.to_dict()

    def cancel_job(self, job_id: int) -> dict[str, Any]:
        """Cancel a queued or running background sync job."""
        record = self._repo.get_job(job_id)
        if record is None:
            raise NotFoundError(f"Job #{job_id} not found")
        if record.status not in ACTIVE_JOB_STATUSES:
            raise ValidationError(f"Job #{job_id} is already {record.status}")

        self._runner.cancel(job_id=record.id, pid=record.pid)
        updated = self._repo.update_job(
            record.id,
            status="cancelled",
            finished_at=_now_ist_iso(),
        )
        return (updated or record).to_dict()

    def rerun_job(self, job_id: int) -> dict[str, Any]:
        """Re-launch a previous job with identical parameters."""
        record = self._repo.get_job(job_id)
        if record is None:
            raise NotFoundError(f"Job #{job_id} not found")
        return self.start_sync_job(
            dict(record.params),
            triggered_by=f"rerun:{job_id}",
            schedule_id=record.schedule_id,
        )

    def list_console_logs(self, *, limit: int = 10) -> dict[str, Any]:
        """Return recent standalone terminal `taranga sync` logs (`cli_*.log`)."""
        logs_dir = self._config_provider.get_config().logs_dir
        items = self._console_provider.list_console_logs(logs_dir, limit=limit)
        return {
            "latest": items[0] if items else None,
            "logs": items,
        }

    def resolve_console_log(self, log_name: str) -> tuple[Path, dict[str, Any]]:
        """Validate and resolve a console log filename or raise ValidationError / NotFoundError."""
        if not CONSOLE_LOG_FILENAME_RE.fullmatch(log_name):
            raise ValidationError("Invalid console log filename")
        logs_dir = self._config_provider.get_config().logs_dir
        target = self._console_provider.resolve_console_log(logs_dir, log_name)
        if target is None:
            raise NotFoundError(f"Console log {log_name!r} not found")
        entry = self.find_console_log_entry(log_name)
        if entry is None:
            raise NotFoundError(f"Console log {log_name!r} not found")
        return target, entry

    def find_console_log_entry(self, log_name: str) -> dict[str, Any] | None:
        """Look up metadata for a specific console log filename."""
        logs_dir = self._config_provider.get_config().logs_dir
        for item in self._console_provider.list_console_logs(logs_dir, limit=50):
            if item.get("log_name") == log_name:
                return item
        return None

    def list_schedules(self) -> list[dict[str, Any]]:
        """Return all recurring sync schedules."""
        return [s.to_dict() for s in self._repo.list_schedules()]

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
        params: dict[str, Any],
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Validate and create a daily, weekly, or staggered interval recurring sync schedule."""
        clean_name = name.strip()
        if not clean_name:
            raise ValidationError("Schedule name is required")

        cfg = self._config_provider.get_config()
        norm_cadence, norm_time, norm_weekday, norm_interval, norm_wstart, norm_wend = _validate_schedule_timing(
            cadence=cadence,
            time_hhmm=time_hhmm,
            weekday=weekday,
            interval_minutes=interval_minutes,
            window_start_hhmm=window_start_hhmm,
            window_end_hhmm=window_end_hhmm,
        )
        norm_params = _normalize_schedule_params(params, cfg)
        local_now = now or _local_now()
        next_run = (
            compute_next_run_at(
                cadence=norm_cadence,
                time_hhmm=norm_time,
                weekday=norm_weekday,
                interval_minutes=norm_interval,
                window_start_hhmm=norm_wstart,
                window_end_hhmm=norm_wend,
                now=local_now,
            )
            if enabled
            else None
        )
        created = self._repo.create_schedule(
            name=clean_name,
            enabled=enabled,
            cadence=norm_cadence,
            time_hhmm=norm_time,
            weekday=norm_weekday,
            interval_minutes=norm_interval,
            window_start_hhmm=norm_wstart,
            window_end_hhmm=norm_wend,
            rotate_stations=bool(rotate_stations),
            rotation_index=0,
            params=norm_params,
            next_run_at=next_run,
            now_iso=local_now.astimezone(IST).isoformat(),
        )
        self._notify_schedule_change()
        return created.to_dict()

    def update_schedule(
        self,
        schedule_id: int,
        updates: dict[str, Any],
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Update or toggle an existing recurring sync schedule."""
        existing = self._repo.get_schedule(schedule_id)
        if existing is None:
            raise NotFoundError(f"Schedule #{schedule_id} not found")

        cfg = self._config_provider.get_config()
        merged_name = str(updates.get("name", existing.name)).strip()
        if not merged_name:
            raise ValidationError("Schedule name cannot be empty")
        merged_enabled = bool(updates.get("enabled", existing.enabled))
        merged_cadence = str(updates.get("cadence", existing.cadence))
        merged_time = str(updates.get("time_hhmm", existing.time_hhmm))
        merged_weekday = updates["weekday"] if "weekday" in updates else existing.weekday
        merged_interval = updates["interval_minutes"] if "interval_minutes" in updates else existing.interval_minutes
        merged_wstart = updates["window_start_hhmm"] if "window_start_hhmm" in updates else existing.window_start_hhmm
        merged_wend = updates["window_end_hhmm"] if "window_end_hhmm" in updates else existing.window_end_hhmm
        merged_rotate = bool(updates.get("rotate_stations", existing.rotate_stations))
        merged_rot_idx = int(updates.get("rotation_index", existing.rotation_index))
        if merged_rot_idx < 0:
            raise ValidationError("rotation_index must be >= 0")

        norm_cadence, norm_time, norm_weekday, norm_interval, norm_wstart, norm_wend = _validate_schedule_timing(
            cadence=merged_cadence,
            time_hhmm=merged_time,
            weekday=merged_weekday,
            interval_minutes=merged_interval,
            window_start_hhmm=merged_wstart,
            window_end_hhmm=merged_wend,
        )
        merged_params = (
            _normalize_schedule_params(updates["params"], cfg) if "params" in updates else existing.params
        )
        local_now = now or _local_now()
        next_run = (
            compute_next_run_at(
                cadence=norm_cadence,
                time_hhmm=norm_time,
                weekday=norm_weekday,
                interval_minutes=norm_interval,
                window_start_hhmm=norm_wstart,
                window_end_hhmm=norm_wend,
                now=local_now,
            )
            if merged_enabled
            else None
        )
        saved = self._repo.update_schedule(
            schedule_id,
            {
                "name": merged_name,
                "enabled": merged_enabled,
                "cadence": norm_cadence,
                "time_hhmm": norm_time,
                "weekday": norm_weekday,
                "interval_minutes": norm_interval,
                "window_start_hhmm": norm_wstart,
                "window_end_hhmm": norm_wend,
                "rotate_stations": merged_rotate,
                "rotation_index": merged_rot_idx,
                "params": merged_params,
                "next_run_at": next_run,
                "updated_at": local_now.astimezone(IST).isoformat(),
            },
        )
        self._notify_schedule_change()
        return (saved or existing).to_dict()

    def delete_schedule(self, schedule_id: int) -> None:
        """Delete a recurring sync schedule or raise NotFoundError."""
        if not self._repo.delete_schedule(schedule_id):
            raise NotFoundError(f"Schedule #{schedule_id} not found")
        self._notify_schedule_change()

    def trigger_schedule_now(self, schedule_id: int, *, now: datetime | None = None) -> dict[str, Any]:
        """Trigger a saved recurring schedule immediately (advancing station rotation if enabled)."""
        sched = self._repo.get_schedule(schedule_id)
        if sched is None:
            raise NotFoundError(f"Schedule #{schedule_id} not found")
        local_now = now or _local_now()
        run_params, next_rot_idx = _build_schedule_run_params(sched)
        job = self.start_sync_job(
            run_params,
            triggered_by=f"schedule:{sched.id}",
            schedule_id=sched.id,
            now=local_now,
        )
        self._repo.update_schedule(
            sched.id,
            {
                "last_run_at": local_now.astimezone(IST).isoformat(),
                "last_job_id": job["id"],
                "rotation_index": next_rot_idx,
                "updated_at": local_now.astimezone(IST).isoformat(),
            },
        )
        return job

    def tick_due_schedules(self, *, now: datetime | None = None) -> list[dict[str, Any]]:
        """Check enabled schedules and launch any whose `next_run_at` is due."""
        local_now = now or _local_now()
        now_utc = local_now.astimezone(timezone.utc)
        launched: list[dict[str, Any]] = []

        for sched in self._repo.list_schedules():
            if not sched.enabled or not sched.next_run_at:
                continue
            try:
                due_at = datetime.fromisoformat(sched.next_run_at)
                if due_at.tzinfo is None:
                    due_at = due_at.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if due_at > now_utc:
                continue

            next_run = compute_next_run_at(
                cadence=sched.cadence,
                time_hhmm=sched.time_hhmm,
                weekday=sched.weekday,
                interval_minutes=sched.interval_minutes,
                window_start_hhmm=sched.window_start_hhmm,
                window_end_hhmm=sched.window_end_hhmm,
                now=local_now + timedelta(seconds=1),
            )
            run_params, next_rot_idx = _build_schedule_run_params(sched)
            try:
                job = self.start_sync_job(
                    run_params,
                    triggered_by=f"schedule:{sched.id}",
                    schedule_id=sched.id,
                    now=local_now,
                )
            except ConflictError as exc:
                _LOG.info("Skipping due schedule #%s (%s): %s", sched.id, sched.name, exc)
                self._repo.update_schedule(
                    sched.id,
                    {
                        "next_run_at": next_run,
                        "updated_at": now_utc.astimezone(IST).isoformat(),
                    },
                )
                continue

            self._repo.update_schedule(
                sched.id,
                {
                    "last_run_at": now_utc.astimezone(IST).isoformat(),
                    "last_job_id": job["id"],
                    "rotation_index": next_rot_idx,
                    "next_run_at": next_run,
                    "updated_at": now_utc.astimezone(IST).isoformat(),
                },
            )
            launched.append(job)

        return launched

    def _normalize_job_params(
        self,
        raw: dict[str, Any],
        default_gpu: str,
        local_now: datetime,
    ) -> dict[str, Any]:
        stages_raw = raw.get("stages")
        stages = order_stages([str(s).strip().lower() for s in stages_raw]) if isinstance(stages_raw, list) else list(VALID_STAGES)
        if not stages:
            raise ValidationError(f"Select at least one valid stage ({', '.join(VALID_STAGES)})")

        date_mode = str(raw.get("date_mode") or "all").strip().lower()
        if date_mode not in VALID_DATE_MODES:
            raise ValidationError(f"Invalid date_mode '{date_mode}'. Expected one of {sorted(VALID_DATE_MODES)}")

        dates_raw = raw.get("dates") or []
        if isinstance(dates_raw, str):
            dates = [tok.strip() for tok in dates_raw.replace(",", " ").split() if tok.strip()]
        elif isinstance(dates_raw, list):
            dates = [str(tok).strip() for tok in dates_raw if str(tok).strip()]
        else:
            dates = []

        include_today = bool(raw.get("include_today", False))
        keep_remote = bool(raw.get("keep_remote", False))
        skip_existing = bool(raw.get("skip_existing", False))
        force = bool(raw.get("force", False))
        recheck_archive = bool(raw.get("recheck_archive", False))
        colab_only_bulletin = bool(raw.get("colab_only_on_bulletin_overlap", False))
        colab_include_past_raw = raw.get("colab_include_past_wavs")
        today_min_age_raw = raw.get("today_min_age_min")

        if date_mode == "today":
            # Today-only live sync safety guardrails:
            # 1. Resolve today's DDMMYY dynamically.
            # 2. Enforce the configured age floor before copying today's recordings.
            # 3. Copy missing files only (skip_existing=True, force=False) and NEVER delete OCI source (keep_remote=True).
            # 4. Run prep only when newly pulled files overlap configured bulletin windows; drain past pending WAVs in Colab by default.
            today_cfg = self._config_provider.get_config().today_live_sync
            min_age_floor = max(1, int(today_cfg.get("today_min_age_min", 20)))
            requested_age = min_age_floor if today_min_age_raw is None else int(today_min_age_raw)
            dates = [local_now.strftime("%d%m%y")]
            include_today = True
            keep_remote = True
            skip_existing = True
            force = False
            recheck_archive = False
            today_min_age_min = max(min_age_floor, requested_age)
            colab_only_bulletin = bool(
                raw.get("colab_only_on_bulletin_overlap", today_cfg.get("colab_only_on_bulletin_overlap", True))
            )
            colab_include_past_wavs = (
                bool(today_cfg.get("colab_include_past_wavs", True))
                if colab_include_past_raw is None
                else bool(colab_include_past_raw)
            )
        else:
            today_min_age_min = 20 if today_min_age_raw is None else max(0, int(today_min_age_raw))
            if date_mode == "custom":
                if not dates:
                    raise ValidationError("Custom date mode requires at least one DDMMYY date")
                for d in dates:
                    if not DDMMYY_RE.fullmatch(d):
                        raise ValidationError(f"Invalid date '{d}' (expected DDMMYY)")
                colab_include_past_wavs = False if colab_include_past_raw is None else bool(colab_include_past_raw)
            else:
                colab_include_past_wavs = True if colab_include_past_raw is None else bool(colab_include_past_raw)

        stations_raw = raw.get("stations") or []
        stations = [str(s).strip() for s in stations_raw if str(s).strip()] if isinstance(stations_raw, list) else []

        gpu_val = raw.get("gpu")
        gpu = str(gpu_val).strip() if gpu_val else default_gpu

        return {
            "stages": stages,
            "apply": bool(raw.get("apply", False)),
            "date_mode": date_mode,
            "last_days": max(1, min(int(raw.get("last_days") or 2), 30)),
            "dates": dates,
            "stations": stations,
            "gpu": gpu,
            "allow_t4_fallback": bool(raw.get("allow_t4_fallback", False)),
            "batch_days": int(raw["batch_days"]) if raw.get("batch_days") is not None else None,
            "force": force,
            "recheck_archive": recheck_archive,
            "keep_remote": keep_remote,
            "skip_existing": skip_existing,
            "include_today": include_today,
            "today_min_age_min": today_min_age_min,
            "colab_only_on_bulletin_overlap": colab_only_bulletin,
            "colab_include_past_wavs": colab_include_past_wavs,
            "keep_wav": bool(raw.get("keep_wav", False)),
            "verbose": bool(raw.get("verbose", False)),
        }


def compute_next_run_at(
    *,
    cadence: str,
    time_hhmm: str,
    weekday: int | None,
    interval_minutes: int | None,
    window_start_hhmm: str | None,
    window_end_hhmm: str | None,
    now: datetime,
) -> str:
    """Compute the next scheduled UTC ISO timestamp for daily, weekly, or windowed interval cadence."""
    if cadence == "interval":
        assert interval_minutes is not None and window_start_hhmm and window_end_hhmm
        start_h, start_m = _parse_hhmm(window_start_hhmm)
        end_h, end_m = _parse_hhmm(window_end_hhmm)
        start_today = now.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
        end_today = now.replace(hour=end_h, minute=end_m, second=0, microsecond=0)

        if now <= start_today:
            candidate = start_today
        elif now <= end_today:
            elapsed_sec = (now - start_today).total_seconds()
            step_sec = interval_minutes * 60
            slot_idx = int((elapsed_sec + step_sec - 1) // step_sec)
            candidate = start_today + timedelta(minutes=slot_idx * interval_minutes)
            if candidate > end_today:
                candidate = start_today + timedelta(days=1)
        else:
            candidate = start_today + timedelta(days=1)
        return candidate.astimezone(timezone.utc).isoformat()

    hour, minute = _parse_hhmm(time_hhmm)
    candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if cadence == "daily":
        if candidate <= now:
            candidate += timedelta(days=1)
        return candidate.astimezone(timezone.utc).isoformat()

    # Weekly: weekday 0=Mon..6=Sun
    target_wd = int(weekday if weekday is not None else 0)
    days_ahead = (target_wd - candidate.weekday()) % 7
    candidate += timedelta(days=days_ahead)
    if candidate <= now:
        candidate += timedelta(days=7)
    return candidate.astimezone(timezone.utc).isoformat()


def _validate_schedule_timing(
    *,
    cadence: str,
    time_hhmm: str,
    weekday: int | None,
    interval_minutes: int | None,
    window_start_hhmm: str | None,
    window_end_hhmm: str | None,
) -> tuple[str, str, int | None, int | None, str | None, str | None]:
    norm_cadence = cadence.strip().lower()
    if norm_cadence not in VALID_CADENCES:
        raise ValidationError(f"Invalid cadence '{cadence}'. Expected daily, weekly, or interval")

    if norm_cadence == "interval":
        w_start = (window_start_hhmm or time_hhmm or "07:00").strip()
        w_end = (window_end_hhmm or "23:00").strip()
        _parse_hhmm(w_start)
        _parse_hhmm(w_end)
        if _hhmm_to_minutes(w_end) <= _hhmm_to_minutes(w_start):
            raise ValidationError("window_end_hhmm must be later than window_start_hhmm")
        step = int(interval_minutes or 30)
        if step < 5 or step > 720:
            raise ValidationError("interval_minutes must be between 5 and 720")
        return norm_cadence, w_start, None, step, w_start, w_end

    norm_time = time_hhmm.strip()
    _parse_hhmm(norm_time)
    if norm_cadence == "weekly":
        if weekday is None or not (0 <= int(weekday) <= 6):
            raise ValidationError("Weekly cadence requires weekday 0 (Mon) through 6 (Sun)")
        return norm_cadence, norm_time, int(weekday), None, None, None
    return norm_cadence, norm_time, None, None, None, None


def _normalize_schedule_params(params: dict[str, Any], cfg: Any) -> dict[str, Any]:
    out = dict(params or {})
    stages = out.get("stages")
    if not isinstance(stages, list) or not stages:
        out["stages"] = list(cfg.default_stages)
    if not out.get("gpu"):
        out.pop("gpu", None)
    date_mode = str(out.get("date_mode") or "last_days").strip().lower()
    if date_mode not in VALID_DATE_MODES:
        raise ValidationError(f"Invalid schedule date_mode '{date_mode}'")
    out["date_mode"] = date_mode
    return out


def _build_schedule_run_params(sched: SyncScheduleRecord) -> tuple[dict[str, Any], int]:
    run_params = dict(sched.params)
    next_rot_idx = sched.rotation_index
    if sched.rotate_stations:
        stations = run_params.get("stations")
        if isinstance(stations, list) and stations:
            chosen = str(stations[sched.rotation_index % len(stations)])
            run_params["stations"] = [chosen]
            next_rot_idx = (sched.rotation_index + 1) % len(stations)
    return run_params, next_rot_idx


def _build_job_title(params: dict[str, Any]) -> str:
    stages = "→".join(params.get("stages") or [])
    mode = "Apply" if params.get("apply") else "Dry-Run"
    stations = params.get("stations") or []
    if not stations or len(stations) >= 6:
        st_part = " · All stations"
    elif len(stations) >= 4:
        st_part = f" · {len(stations)} stations"
    else:
        st_part = f" · {', '.join(stations)}"
    date_part = " · Today" if params.get("date_mode") == "today" else ""
    return f"Sync ({stages}) [{mode}]{date_part}{st_part}"


def _parse_hhmm(val: str) -> tuple[int, int]:
    match = HHMM_RE.fullmatch(val.strip())
    if not match:
        raise ValidationError(f"Invalid time '{val}' (expected HH:MM in 24h format)")
    return int(match.group(1)), int(match.group(2))


def _hhmm_to_minutes(val: str) -> int:
    h, m = _parse_hhmm(val)
    return h * 60 + m


def _read_log_tail(log_path: Path, max_bytes: int = 65536) -> str:
    if not log_path.is_file():
        return ""
    try:
        size = log_path.stat().st_size
        with log_path.open("rb") as fh:
            if size > max_bytes:
                fh.seek(size - max_bytes)
            return fh.read().decode("utf-8", errors="replace")
    except OSError:
        return ""


def _hydrate_job_dict(record: SyncJobRecord, *, log_text: str | None = None) -> dict[str, Any]:
    """Return job dict, hydrating stage_metrics & substage fields from log_path if not persisted yet."""
    payload = record.to_dict(log_text=log_text)
    if payload.get("stage_metrics") or not record.log_path:
        return payload
    log_path = Path(record.log_path)
    if not log_path.is_file():
        return payload
    raw_stages = record.params.get("stages")
    stages = [str(s) for s in raw_stages] if isinstance(raw_stages, list) else list(VALID_STAGES)
    parsed = parse_job_log_progress(log_path, stages, job_status=record.status)
    payload["stage_metrics"] = parsed.get("stage_metrics", {})
    if not payload.get("skipped_stages"):
        payload["skipped_stages"] = parsed.get("skipped_stages", [])
    if not payload.get("completed_substages"):
        payload["completed_substages"] = parsed.get("completed_substages", [])
    if not payload.get("current_substage") and record.status in ACTIVE_JOB_STATUSES:
        payload["current_substage"] = parsed.get("current_substage")
    if not payload.get("substage_detail"):
        payload["substage_detail"] = parsed.get("substage_detail")
    if not payload.get("completed_stages") and parsed.get("completed_stages"):
        payload["completed_stages"] = parsed["completed_stages"]
    return payload


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _now_ist_iso() -> str:
    return now_ist().isoformat()
