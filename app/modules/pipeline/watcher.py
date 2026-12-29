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

import logging
from pathlib import Path
import shutil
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
        self._emit = emit or (lambda msg: _LOG.info("%s", msg))
        self._lock = threading.Lock()
        self._timer: threading.Timer | None = None
        self._colab_running = False
        self._colab_rerun_needed = False
        self._stopped = False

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

    def trigger_startup_check(self) -> None:
        """If WAVs are already queued on startup (e.g. after reboot/outage), schedule an immediate drain."""
        count = self.pending_wav_count()
        if count > 0:
            self._emit(f"[watch] startup queue has {count} pending WAV(s); scheduling Colab drain")
            self.schedule_colab(delay_sec=min(10.0, self._debounce_sec))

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

        failed = False
        try:
            count = self.pending_wav_count()
            if count == 0:
                self._emit("[watch] pending WAV queue is empty; staying idle")
                return
            self._emit(f"[watch] starting Colab drain for {count} pending WAV(s)")
            self._service.run_sync(
                stages=["colab"],
                date_mode="all",
                gpu=self._gpu,
                allow_t4_fallback=self._allow_t4_fallback,
                apply=self._apply,
                colab_include_past_wavs=True,
            )
        except Exception as exc:
            failed = True
            self._emit(f"[watch] Colab drain failed ({exc}); will retry in {int(self._retry_interval_sec)}s")
        finally:
            rerun_now = False
            with self._lock:
                self._colab_running = False
                rerun_now = self._colab_rerun_needed and not self._stopped
                self._colab_rerun_needed = False

            remaining = self.pending_wav_count()
            if rerun_now and remaining > 0:
                self.schedule_colab(delay_sec=self._debounce_sec)
            elif (failed or remaining > 0) and not self._stopped:
                self._emit(
                    f"[watch] {remaining} WAV(s) still pending; scheduling retry in {int(self._retry_interval_sec)}s"
                )
                self.schedule_colab(delay_sec=self._retry_interval_sec)

    def stop(self) -> None:
        """Cancel any pending debounce/retry timer cleanly."""
        with self._lock:
            self._stopped = True
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None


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
    try:
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            file_str = raw_line.strip()
            if not file_str:
                continue
            coordinator.on_file_closed(Path(file_str))
    except KeyboardInterrupt:
        log_emit("[watch] interrupted; shutting down cleanly")
    finally:
        coordinator.stop()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
