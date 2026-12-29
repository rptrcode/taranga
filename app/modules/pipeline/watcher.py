"""Event-driven `inotify` watcher for OCI bulletin WAV slicing and debounced Colab dispatch.

Watches `archive_dir` for `close_write` / `moved_to` kernel events:
1. Pre-filters in memory (~0.1 ms): ignores non-audio files, stations without `bulletin_windows`,
   and chunks that do not overlap a configured bulletin window (~95% of chunks ignored).
2. Immediately slices matching bulletin chunks into `pending_wavs_dir` (e.g. `/data/hdd/code/scraper/bulletin_wavs`)
   so `fm_archive/` can be moved off OCI without waiting for Colab.
3. Arms a wave debounce timer (`watcher.debounce_sec`) so sibling stations finishing in the same
   bulletin wave batch into one Colab run.
4. If Colab fails or leaves WAVs pending, retries after `watcher.retry_interval_sec` only while
   `pending_wavs_dir` is non-empty, then goes completely idle.
"""

from __future__ import annotations

from datetime import datetime
import logging
from pathlib import Path
import shutil
import signal
import subprocess
import threading
from typing import Callable

from app.core.exceptions import ServiceUnavailableError

from .service import PipelineService

_LOG = logging.getLogger(__name__)


class BulletinEventCoordinator:
    """Pure, testable event coordinator managing bulletin pre-filtering, prep, debounce, and Colab retry."""

    def __init__(
        self,
        service: PipelineService,
        *,
        apply: bool = True,
        gpu: str | None = None,
        allow_t4_fallback: bool | None = None,
        debounce_sec: float | None = None,
        retry_interval_sec: float | None = None,
        reconcile_interval_sec: float | None = None,
        reconcile_max_retries: int | None = None,
        idle_reaper_interval_sec: float = 300.0,
        emit: Callable[[str], None] | None = None,
    ) -> None:
        self._service = service
        self._apply = apply
        self._gpu = gpu
        self._allow_t4_fallback = allow_t4_fallback
        cfg = service._config_provider.get_config()  # noqa: SLF001
        self._debounce_sec = float(debounce_sec if debounce_sec is not None else cfg.watcher_debounce_sec)
        self._retry_interval_sec = float(
            retry_interval_sec if retry_interval_sec is not None else cfg.watcher_retry_interval_sec
        )
        self._reconcile_interval_sec = float(
            reconcile_interval_sec if reconcile_interval_sec is not None else cfg.watcher_reconcile_interval_sec
        )
        self._reconcile_max_retries = max(
            1,
            int(reconcile_max_retries if reconcile_max_retries is not None else cfg.watcher_reconcile_max_retries),
        )
        self._idle_reaper_interval_sec = max(0.0, float(idle_reaper_interval_sec))
        self._emit = emit or (lambda msg: _LOG.info("%s", msg))
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._reconcile_timer: threading.Timer | None = None
        self._reaper_timer: threading.Timer | None = None
        self._colab_running = False
        self._colab_rerun_needed = False
        self._stopped = False
        self._reconcile_attempts: dict[str, int] = {}
        self._pending_recombine_keys: set[tuple[str, str]] = set()

    def pending_wav_count(self) -> int:
        """Return the number of queued `.wav` files waiting in `pending_wavs_dir`."""
        cfg = self._service._config_provider.get_config()  # noqa: SLF001
        if not cfg.pending_wavs_dir.is_dir():
            return 0
        return sum(1 for _ in cfg.pending_wavs_dir.rglob("*.wav"))

    def on_file_closed(self, path: Path) -> bool:
        """Handle a single `close_write` / `moved_to` path event; return True if a bulletin WAV was queued."""
        matched = self._service.match_bulletin_audio_file(path)
        if matched is None:
            return False

        self._emit(f"[watch] bulletin chunk closed: {matched.station_id}/{path.name}")
        prep_res = self._service.run_prep(pulled_files=[matched], apply=self._apply)
        if prep_res.created_wavs:
            self._emit(
                f"[watch] queued {len(prep_res.created_wavs)} trimmed WAV(s); "
                f"debouncing Colab dispatch for {int(self._debounce_sec)}s"
            )
            self.schedule_colab(delay_sec=self._debounce_sec)
            return True
        if self.pending_wav_count() > 0:
            self.schedule_colab(delay_sec=self._debounce_sec)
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
        if total_queued > 0:
            self.schedule_colab(delay_sec=min(10.0, self._debounce_sec))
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
        if count > 0 or recombine_count > 0:
            self._emit(
                f"[watch] startup queue has {count} pending WAV(s) and {recombine_count} recombine target(s); "
                "scheduling Colab drain"
            )
            self.schedule_colab(delay_sec=min(10.0, self._debounce_sec))
        self._schedule_reconcile()
        self._schedule_idle_reaper()

    def schedule_colab(self, *, delay_sec: float) -> None:
        """Arm or reset the debounce/retry timer for draining `pending_wavs_dir`."""
        with self._lock:
            if self._stopped:
                return
            if self._colab_running:
                self._colab_rerun_needed = True
                return
            if self._timer is not None:
                self._timer.cancel()
            timer = threading.Timer(max(0.0, delay_sec), self._drain_colab_queue)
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
            self._pending_recombine_keys.clear()

        failed = False
        try:
            count = self.pending_wav_count()
            if count == 0 and not recombine_keys:
                self._emit("[watch] pending WAV queue is empty; staying idle")
                return
            self._emit(
                f"[watch] starting Colab drain for {count} pending WAV(s)"
                + (f" + {len(recombine_keys)} recombine target(s)" if recombine_keys else "")
            )
            self._service.run_sync(
                stages=["colab"],
                date_mode="all",
                gpu=self._gpu,
                allow_t4_fallback=self._allow_t4_fallback,
                apply=self._apply,
                colab_include_past_wavs=True,
                recombine_day_keys=recombine_keys or None,
            )
        except Exception as exc:
            failed = True
            if recombine_keys:
                with self._lock:
                    self._pending_recombine_keys.update(recombine_keys)
            self._emit(f"[watch] Colab drain failed ({exc}); will retry in {int(self._retry_interval_sec)}s")
        finally:
            rerun_now = False
            with self._lock:
                self._colab_running = False
                rerun_now = self._colab_rerun_needed and not self._stopped
                self._colab_rerun_needed = False
                pending_recombines = len(self._pending_recombine_keys)

            remaining = self.pending_wav_count()
            if rerun_now and (remaining > 0 or pending_recombines > 0):
                self.schedule_colab(delay_sec=self._debounce_sec)
            elif (failed or remaining > 0 or pending_recombines > 0) and not self._stopped:
                self._emit(
                    f"[watch] {remaining} WAV(s) / {pending_recombines} recombine(s) still pending; "
                    f"scheduling retry in {int(self._retry_interval_sec)}s"
                )
                self.schedule_colab(delay_sec=self._retry_interval_sec)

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
        str(archive_dir),
    ]
    log_emit(f"[watch] listening for close_write/moved_to events under {archive_dir}")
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
