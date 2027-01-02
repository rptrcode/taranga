"""Event-driven `inotify` watcher for OCI bulletin WAV slicing and delayed Colab dispatch.

Watches `archive_dir` for `close_write` / `moved_to` kernel events:
1. Pre-filters in memory (~0.1 ms): ignores non-audio files, stations without `bulletin_windows`,
   and chunks that do not overlap a configured bulletin window (~95% of chunks ignored).
2. Immediately slices matching bulletin chunks into `pending_wavs_dir` (e.g. `/data/hdd/code/scraper/bulletin_wavs`)
   so `fm_archive/` can be moved off OCI without waiting for Colab.
3. Starts queued work promptly after startup and waits the configured interval after each finished run.
4. Processes at most 10 WAVs across two dates per drain and leaves remaining work for the next run.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import logging
from pathlib import Path
import shutil
import signal
import subprocess
import threading
from typing import Callable

from app.core.exceptions import ServiceUnavailableError
from app.core.timezone import now_ist

from .colab.batcher import discover_pending_wavs, extract_ddmmyy
from .service import PipelineService

_LOG = logging.getLogger(__name__)


def colab_drain_delay_seconds(interval_minutes: int) -> float:
    """Return the relative cooldown before starting another Colab drain."""
    return max(1, int(interval_minutes)) * 60.0


def _processed_recombine_keys(run_result: object) -> set[tuple[str, str]]:
    """Return the station/date targets included in the single completed Colab batch."""
    colab_result = getattr(run_result, "colab", None)
    if not isinstance(colab_result, dict):
        return set()
    details = colab_result.get("batch_details")
    if not isinstance(details, list):
        return set()
    keys: set[tuple[str, str]] = set()
    for batch in details:
        if not isinstance(batch, dict):
            continue
        day_keys = batch.get("day_keys")
        if not isinstance(day_keys, list):
            continue
        for key in day_keys:
            if isinstance(key, dict) and key.get("station") and key.get("date"):
                keys.add((str(key["station"]), str(key["date"])))
    return keys


class BulletinEventCoordinator:
    """Pure, testable coordinator for bulletin prep and scheduled Colab queue drains."""

    def __init__(
        self,
        service: PipelineService,
        *,
        apply: bool = True,
        gpu: str | None = None,
        allow_t4_fallback: bool | None = None,
        drain_interval_minutes: int | None = None,
        reconcile_interval_sec: float | None = None,
        reconcile_max_retries: int | None = None,
        idle_reaper_interval_sec: float = 60.0,
        run_id_allocator: Callable[[], int] | None = None,
        emit: Callable[[str], None] | None = None,
    ) -> None:
        self._service = service
        self._apply = apply
        self._gpu = gpu
        self._allow_t4_fallback = allow_t4_fallback
        cfg = service._config_provider.get_config()  # noqa: SLF001
        self._drain_interval_minutes = max(
            1, int(drain_interval_minutes if drain_interval_minutes is not None else cfg.watcher_drain_interval_minutes)
        )
        self._reconcile_interval_sec = float(
            reconcile_interval_sec if reconcile_interval_sec is not None else cfg.watcher_reconcile_interval_sec
        )
        self._reconcile_max_retries = max(
            1,
            int(reconcile_max_retries if reconcile_max_retries is not None else cfg.watcher_reconcile_max_retries),
        )
        self._idle_reaper_interval_sec = max(0.0, float(idle_reaper_interval_sec))
        self._run_id_allocator = run_id_allocator or self._allocate_oci_run
        self._raw_emit = emit or (lambda msg: _LOG.info("%s", msg))
        self._run_log: Path | None = None
        self._run_log_lock = threading.Lock()
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._reconcile_timer: threading.Timer | None = None
        self._reaper_timer: threading.Timer | None = None
        self._run_log_retention_timer: threading.Timer | None = None
        self._colab_running = False
        self._colab_rerun_needed = False
        self._stopped = False
        self._reconcile_attempts: dict[str, int] = {}
        self._pending_recombine_keys: set[tuple[str, str]] = set()

    def _emit(self, message: str) -> None:
        """Emit watcher activity and persist lines while an OCI run is active."""
        self._raw_emit(message)
        with self._run_log_lock:
            run_log = self._run_log
            if run_log is not None:
                self._append_run_record(
                    run_log,
                    {"event": "log", "at": now_ist().isoformat(), "line": message},
                )

    def pending_wav_count(self) -> int:
        """Return the number of queued `.wav` files waiting in `pending_wavs_dir`."""
        cfg = self._service._config_provider.get_config()  # noqa: SLF001
        return len(discover_pending_wavs(cfg.pending_wavs_dir))

    def on_file_closed(self, path: Path) -> bool:
        """Handle a single `close_write` / `moved_to` path event; return True if a bulletin WAV was queued."""
        cfg = self._service._config_provider.get_config()  # noqa: SLF001
        try:
            pending_relative = path.resolve().relative_to(cfg.pending_wavs_dir.resolve())
        except ValueError:
            pending_relative = None
        if (
            pending_relative is not None
            and len(pending_relative.parts) == 2
            and path.suffix.lower() == ".wav"
        ):
            self._emit(f"[watch] pending WAV arrived: {pending_relative.as_posix()}")
            self.schedule_colab()
            return True

        matched = self._service.match_bulletin_audio_file(path)
        if matched is None:
            return False

        self._emit(f"[watch] bulletin chunk closed: {matched.station_id}/{path.name}")
        prep_res = self._service.run_prep(pulled_files=[matched], apply=self._apply)
        if prep_res.created_wavs:
            self._emit(
                f"[watch] queued {len(prep_res.created_wavs)} trimmed WAV(s); "
                f"queuing another Colab drain after {self._drain_interval_minutes} minute(s)"
            )
            self.schedule_colab()
            return True
        if self.pending_wav_count() > 0:
            self.schedule_colab()
        return False

    def reconcile_recent_bulletins(self, *, now_local: datetime | None = None) -> int:
        """Audit yesterday + today for missed raw bulletins or stale combined manifests and enqueue repairs."""
        report = self._service.audit_recent_bulletins(now_local=now_local)
        if not report.has_gaps:
            return 0

        queued_wavs = 0
        queued_recombines: list[tuple[str, str]] = []

        for miss in report.missing_raw:
            if miss.audio_path is None:
                continue
            attempts = self._reconcile_attempts.get(miss.retry_key, 0)
            if attempts >= self._reconcile_max_retries:
                continue
            matched = self._service.match_bulletin_audio_file(miss.audio_path)
            if matched is None:
                continue
            self._reconcile_attempts[miss.retry_key] = attempts + 1
            prep_res = self._service.run_prep(pulled_files=[matched], apply=self._apply)
            if prep_res.created_wavs:
                queued_wavs += len(prep_res.created_wavs)
                self._emit(
                    f"[watch] reconcile sliced missing bulletin {miss.station_id}/{miss.audio_path.name} "
                    f"(attempt {attempts + 1}/{self._reconcile_max_retries})"
                )

        for stale in report.stale_combined:
            attempts = self._reconcile_attempts.get(stale.retry_key, 0)
            if attempts >= self._reconcile_max_retries:
                continue
            self._reconcile_attempts[stale.retry_key] = attempts + 1
            key = (stale.station_id, stale.ddmmyy)
            with self._lock:
                self._pending_recombine_keys.add(key)
            queued_recombines.append(key)
            self._emit(
                f"[watch] reconcile queued 0-WAV recombine for {stale.station_id}/{stale.ddmmyy} "
                f"(missing={list(stale.missing_sources)}, attempt {attempts + 1}/{self._reconcile_max_retries})"
            )

        total_queued = queued_wavs + len(queued_recombines)
        if queued_wavs > 0:
            self.schedule_colab()
        return total_queued

    def _schedule_reconcile(self) -> None:
        with self._lock:
            if self._stopped or self._reconcile_interval_sec <= 0:
                return
            if self._reconcile_timer is not None:
                self._reconcile_timer.cancel()
            timer = threading.Timer(self._reconcile_interval_sec, self._run_periodic_reconcile)
            timer.daemon = True
            self._reconcile_timer = timer
            timer.start()

    def _run_periodic_reconcile(self) -> None:
        try:
            self.reconcile_recent_bulletins()
        except Exception as exc:  # pragma: no cover - defensive timer guard
            self._emit(f"[watch] periodic reconcile failed ({exc})")
        finally:
            self._schedule_reconcile()

    def _schedule_idle_reaper(self) -> None:
        with self._lock:
            if self._stopped or self._idle_reaper_interval_sec <= 0:
                return
            if self._reaper_timer is not None:
                self._reaper_timer.cancel()
            timer = threading.Timer(self._idle_reaper_interval_sec, self._run_idle_reaper)
            timer.daemon = True
            self._reaper_timer = timer
            timer.start()

    def _run_idle_reaper(self) -> None:
        try:
            with self._lock:
                running = self._colab_running
            stopped = self._service.cleanup_idle_colab_sessions(force_all_idle=not running)
            if stopped:
                self._emit(f"[watch] idle reaper stopped orphaned Colab session(s): {', '.join(stopped)}")
        except Exception as exc:  # pragma: no cover - defensive timer guard
            self._emit(f"[watch] idle reaper check failed ({exc})")
        finally:
            self._schedule_idle_reaper()

    def trigger_startup_check(self) -> None:
        """Reap any orphaned IDLE Colab sessions, reconcile recent bulletins, drain queued WAVs, and arm timers."""
        self._prune_oci_run_logs()
        self._schedule_run_log_retention()
        try:
            stopped = self._service.cleanup_idle_colab_sessions(force_all_idle=True)
            if stopped:
                self._emit(f"[watch] startup reaper stopped orphaned Colab session(s): {', '.join(stopped)}")
        except Exception as exc:  # pragma: no cover - defensive startup guard
            self._emit(f"[watch] startup idle reaper failed ({exc})")

        try:
            self.reconcile_recent_bulletins()
        except Exception as exc:  # pragma: no cover - defensive startup guard
            self._emit(f"[watch] startup reconcile failed ({exc})")

        count = self.pending_wav_count()
        with self._lock:
            recombine_count = len(self._pending_recombine_keys)
        if count > 0:
            self._emit(
                f"[watch] startup queue has {count} pending WAV(s) and {recombine_count} recombine target(s); "
                f"scheduling Colab drain after {self._drain_interval_minutes} minute(s)"
            )
            self.schedule_colab()
        elif recombine_count > 0:
            self._emit(
                f"[watch] {recombine_count} recombine target(s) remain queued; "
                "Colab will wait until pending WAV work exists"
            )
        self._schedule_reconcile()
        self._schedule_idle_reaper()

    def _schedule_run_log_retention(self) -> None:
        """Schedule the next weekly OCI run-log age sweep."""
        cfg = self._service._config_provider.get_config()  # noqa: SLF001
        interval = max(1, cfg.watcher_run_log_retention_days) * 24 * 60 * 60
        with self._lock:
            if self._stopped:
                return
            if self._run_log_retention_timer is not None:
                self._run_log_retention_timer.cancel()
            timer = threading.Timer(interval, self._run_periodic_run_log_retention)
            timer.daemon = True
            self._run_log_retention_timer = timer
            timer.start()

    def _run_periodic_run_log_retention(self) -> None:
        try:
            self._prune_oci_run_logs()
        except Exception as exc:  # pragma: no cover - defensive timer guard
            self._emit(f"[watch] OCI run-log retention failed ({exc})")
        finally:
            self._schedule_run_log_retention()

    def _prune_oci_run_logs(self) -> int:
        """Remove completed OCI run logs older than configured retention while preserving the active log."""
        cfg = self._service._config_provider.get_config()  # noqa: SLF001
        project_root = Path(getattr(self._service._config_provider, "_root", Path.cwd()))  # noqa: SLF001
        run_dir = project_root / "logs" / "oci_runs"
        if not run_dir.is_dir():
            return 0
        with self._run_log_lock:
            active_log = self._run_log
        cutoff = datetime.now().timestamp() - max(1, cfg.watcher_run_log_retention_days) * 24 * 60 * 60
        removed = 0
        for path in run_dir.glob("oci_run_*.jsonl"):
            if path == active_log:
                continue
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
                    removed += 1
            except OSError as exc:
                _LOG.warning("Could not prune old OCI run log %s: %s", path, exc)
        if removed:
            self._emit(f"[watch] pruned {removed} OCI run log(s) older than {cfg.watcher_run_log_retention_days} days")
        return removed

    def schedule_colab(self, *, delay_seconds: float | None = None) -> None:
        """Arm a relative Colab drain delay without resetting an existing timer."""
        with self._lock:
            if self._stopped:
                return
            if self._colab_running:
                self._colab_rerun_needed = True
                return
            if self._timer is not None and self._timer.is_alive():
                return
            delay_sec = (
                colab_drain_delay_seconds(self._drain_interval_minutes)
                if delay_seconds is None
                else max(0.0, float(delay_seconds))
            )
            timer = threading.Timer(delay_sec, self._drain_colab_queue)
            timer.daemon = True
            self._timer = timer
            timer.start()

    def _drain_colab_queue(self) -> None:
        with self._lock:
            if self._stopped or self._colab_running:
                return
            self._timer = None
            self._colab_running = True
            self._colab_rerun_needed = False
            recombine_keys = sorted(self._pending_recombine_keys)

        failed = False
        run_id: int | None = None
        run_log: Path | None = None
        run_emitters: list[tuple[object, Callable[[str], None]]] = []
        selected_recombine: list[tuple[str, str]] = []
        run_started_at = now_ist().isoformat()
        try:
            cfg = self._service._config_provider.get_config()  # noqa: SLF001
            wav_items = discover_pending_wavs(cfg.pending_wavs_dir)
            if not wav_items:
                if recombine_keys:
                    self._emit(
                        f"[watch] no pending WAVs; leaving {len(recombine_keys)} recombine target(s) queued "
                        "without checking or starting Colab"
                    )
                else:
                    self._emit("[watch] pending WAV queue is empty; staying idle")
                return
            today_token = now_ist().strftime("%d%m%y")
            today_wavs = [item for item in wav_items if extract_ddmmyy(item[1].name) == today_token]
            priority_wavs = today_wavs or wav_items
            priority_dates = {today_token} if today_wavs else None
            stations = {station for station, _path in priority_wavs}
            project_root = Path(getattr(self._service._config_provider, "_root", Path.cwd()))  # noqa: SLF001
            station = self._choose_next_station(stations, project_root)
            selected_recombine = [
                key for key in recombine_keys
                if key[0] == station and (priority_dates is None or key[1] in priority_dates)
            ]
            with self._lock:
                self._pending_recombine_keys.difference_update(selected_recombine)
            station_wavs = sum(1 for wav_station, _path in priority_wavs if wav_station == station)
            selected_wavs = min(station_wavs, self._service.colab_batch_limit())
            self._remember_station(station, project_root)

            run_id = self._run_id_allocator()
            run_log = project_root / "logs" / "oci_runs" / f"oci_run_{run_id}.jsonl"
            self._append_run_record(
                run_log,
                {"event": "started", "id": run_id, "started_at": run_started_at, "station": station,
                 "selected_wavs": selected_wavs},
            )
            with self._run_log_lock:
                self._run_log = run_log
            for target in (self._service, getattr(self._service, "_colab_runner", None)):
                original_emit = getattr(target, "_emit", None)
                if target is None or not callable(original_emit):
                    continue

                def _capture(message: str, emit: Callable[[str], None] = original_emit) -> None:
                    emit(message)
                    self._append_active_run_line(str(message))

                setattr(target, "_emit", _capture)
                run_emitters.append((target, original_emit))
            self._emit(f"[watch] starting OCI run #{run_id}")
            self._emit(
                f"[watch] starting Colab drain for {selected_wavs} pending WAV(s)"
                + (f" + {len(selected_recombine)} recombine target(s)" if selected_recombine else "")
                + f" (station={station}, station_pending={station_wavs}, queue_total={len(wav_items)}, "
                + (f"priority=today:{today_token}" if today_wavs else "priority=older pending WAVs")
                + ")"
            )
            run_result = self._service.run_sync(
                stages=["colab"],
                gpu=self._gpu,
                allow_t4_fallback=self._allow_t4_fallback,
                apply=self._apply,
                colab_include_past_wavs=priority_dates is None,
                date_mode="custom" if priority_dates is not None else "all",
                dates=sorted(priority_dates) if priority_dates is not None else None,
                stations=[station],
                recombine_day_keys=selected_recombine or None,
            )
            processed_keys = _processed_recombine_keys(run_result)
            with self._lock:
                self._pending_recombine_keys.update(key for key in selected_recombine if key not in processed_keys)
        except Exception as exc:
            failed = True
            if selected_recombine:
                with self._lock:
                    self._pending_recombine_keys.update(selected_recombine)
            self._emit(f"[watch] Colab drain failed ({exc}); queued for the next scheduled drain slot")
        finally:
            if run_id is not None and run_log is not None:
                for target, original_emit in run_emitters:
                    setattr(target, "_emit", original_emit)
                with self._run_log_lock:
                    self._run_log = None
                finished_at = now_ist().isoformat()
                self._append_run_record(run_log, {"event": "finished", "id": run_id, "finished_at": finished_at, "status": "failed" if failed else "succeeded"})
            with self._lock:
                self._colab_running = False
                rerun_needed = self._colab_rerun_needed and not self._stopped
                self._colab_rerun_needed = False
                pending_recombines = len(self._pending_recombine_keys)

            remaining = self.pending_wav_count()
            if (rerun_needed or remaining > 0) and not self._stopped:
                self._emit(
                    f"[watch] {remaining} WAV(s) / {pending_recombines} recombine(s) still pending; "
                    f"next drain is scheduled in {self._drain_interval_minutes} minute(s)"
                )
                self.schedule_colab()

    @staticmethod
    def _choose_next_station(stations: set[str], project_root: Path) -> str:
        """Select the next queued station in a durable round-robin order."""
        ordered = sorted(stations)
        cursor_path = project_root / "logs" / "oci_runs" / "last_station.txt"
        try:
            previous = cursor_path.read_text(encoding="utf-8").strip()
        except OSError:
            previous = ""
        if previous in ordered:
            return ordered[(ordered.index(previous) + 1) % len(ordered)]
        next_after_previous = [station for station in ordered if station > previous]
        return next_after_previous[0] if next_after_previous else ordered[0]

    @staticmethod
    def _remember_station(station: str, project_root: Path) -> None:
        """Persist the selected station so large queues rotate fairly across watcher restarts."""
        cursor_path = project_root / "logs" / "oci_runs" / "last_station.txt"
        cursor_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = cursor_path.with_suffix(".tmp")
        temporary.write_text(station, encoding="utf-8")
        temporary.replace(cursor_path)


    def _append_active_run_line(self, line: str) -> None:
        """Persist a pipeline or Colab output line to the active OCI run log."""
        with self._run_log_lock:
            if self._run_log is None:
                return
            self._append_run_record(
                self._run_log,
                {"event": "log", "at": now_ist().isoformat(), "line": line},
            )

    def _allocate_oci_run(self) -> int:
        """Allocate an OCI-local 1001–1999 ID and remove the oldest log when wrapping."""
        project_root = Path(getattr(self._service._config_provider, "_root", Path.cwd()))  # noqa: SLF001
        run_dir = project_root / "logs" / "oci_runs"
        run_dir.mkdir(parents=True, exist_ok=True)
        run_files = sorted(run_dir.glob("oci_run_*.jsonl"), key=lambda path: path.stat().st_mtime)
        while len(run_files) >= 999:
            run_files.pop(0).unlink(missing_ok=True)

        used_ids = self._used_oci_run_ids(run_files)
        next_id_path = run_dir / "next_run_id.txt"
        try:
            candidate = int(next_id_path.read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            candidate = 1
        if not 1 <= candidate <= 999:
            candidate = 1
        for offset in range(999):
            counter = ((candidate - 1 + offset) % 999) + 1
            run_id = 1000 + counter
            if run_id not in used_ids:
                next_id_path.write_text(str(1 if counter == 999 else counter + 1), encoding="utf-8")
                return run_id
        raise RuntimeError("All OCI run IDs are occupied by retained logs")

    @staticmethod
    def _used_oci_run_ids(run_files: list[Path]) -> set[int]:
        """Collect current short IDs and stable projections of legacy timestamp IDs."""
        used: set[int] = set()
        for path in sorted(run_files, key=lambda item: item.stat().st_mtime, reverse=True):
            try:
                raw_id = int(path.stem.removeprefix("oci_run_"))
            except ValueError:
                continue
            if 1001 <= raw_id <= 1999:
                used.add(raw_id)
            elif raw_id > 999_999 and raw_id % 100 == 2:
                candidate = 1000 + (raw_id // 100) % 999 + 1
                while candidate in used:
                    candidate = 1000 + (candidate - 1000) % 999 + 1
                used.add(candidate)
        return used

    @staticmethod
    def _append_run_record(path: Path, record: dict[str, object]) -> None:
        """Append one durable JSONL event for an OCI run."""
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")

    def stop(self) -> None:
        """Cancel all pending timers and stop any active Colab session owned by this watcher."""
        with self._lock:
            self._stopped = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            if self._reconcile_timer is not None:
                self._reconcile_timer.cancel()
                self._reconcile_timer = None
            if self._reaper_timer is not None:
                self._reaper_timer.cancel()
                self._reaper_timer = None
            if self._run_log_retention_timer is not None:
                self._run_log_retention_timer.cancel()
                self._run_log_retention_timer = None
        try:
            self._service.stop_active_colab_sessions(reason="watcher shutdown")
        except Exception as exc:  # pragma: no cover - defensive shutdown guard
            self._emit(f"[watch] failed to stop active Colab session on shutdown ({exc})")


def run_inotify_watcher(
    service: PipelineService,
    *,
    archive_dir: Path,
    apply: bool = True,
    gpu: str | None = None,
    allow_t4_fallback: bool | None = None,
    emit: Callable[[str], None] | None = None,
) -> None:
    """Run a blocking kernel `inotifywait` loop watching `archive_dir` for newly closed bulletin chunks."""
    binary = shutil.which("inotifywait")
    if not binary:
        raise ServiceUnavailableError(
            "inotifywait binary not found. Install inotify-tools (e.g. `sudo apt install inotify-tools`)."
        )
    if not archive_dir.is_dir():
        raise ServiceUnavailableError(f"Archive directory not found for watcher: {archive_dir}")

    log_emit = emit or (lambda msg: _LOG.info("%s", msg))
    pending_wavs_dir = service._config_provider.get_config().pending_wavs_dir  # noqa: SLF001
    pending_wavs_dir.mkdir(parents=True, exist_ok=True)
    watched_dirs = sorted({archive_dir.resolve(), pending_wavs_dir.resolve()})
    coordinator = BulletinEventCoordinator(
        service,
        apply=apply,
        gpu=gpu,
        allow_t4_fallback=allow_t4_fallback,
        emit=log_emit,
    )
    coordinator.trigger_startup_check()

    cmd = [
        binary,
        "-m",
        "-r",
        "-e",
        "close_write,moved_to",
        "--format",
        "%w%f",
        *(str(path) for path in watched_dirs),
    ]
    log_emit(
        "[watch] listening for close_write/moved_to events under "
        + ", ".join(str(path) for path in watched_dirs)
    )
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, bufsize=1)

    prev_sigterm = None
    if threading.current_thread() is threading.main_thread():
        def _handle_sigterm(_signum: int, _frame: object) -> None:
            log_emit("[watch] received SIGTERM; shutting down cleanly")
            proc.terminate()
            raise SystemExit(0)

        prev_sigterm = signal.signal(signal.SIGTERM, _handle_sigterm)

    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            file_str = raw_line.strip()
            if not file_str:
                continue
            coordinator.on_file_closed(Path(file_str))
    except (KeyboardInterrupt, SystemExit):
        log_emit("[watch] interrupted; shutting down cleanly")
    finally:
        if prev_sigterm is not None:
            signal.signal(signal.SIGTERM, prev_sigterm)
        coordinator.stop()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
