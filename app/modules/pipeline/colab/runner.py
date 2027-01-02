"""Concrete `colab` CLI runner implementing `ColabStageRunnerProtocol` (Step 13: oci_colab)."""

from __future__ import annotations

from datetime import date, datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable

from app.core.exceptions import ServiceUnavailableError
from app.core.process import resolve_executable
from app.core.timezone import now_ist

from .batcher import (
    build_colab_batches,
    discover_pending_wavs,
    extract_ddmmyy,
    pack_batch_bundle,
    pack_single_wav_bundle,
    unpack_batch_results,
)
from .lease import (
    ColabSessionLease,
    append_session_audit_log,
    clear_session_lease,
    extract_colab_endpoint,
    is_lease_protecting_session,
    parse_colab_sessions_endpoints,
    parse_colab_status_sessions,
    read_session_lease,
    touch_session_lease,
    write_session_lease,
)
from .models import ColabBatch, ColabRunSummary, OciColabConfig, YamlOciConfigProvider, parse_gpu_preferences
from .progress import ColabProgressTracker
from .remote_script import build_remote_batch_exec_code, resolve_allowed_wav_dates

_LOG = logging.getLogger(__name__)
_CommandRunner = Callable[..., subprocess.CompletedProcess[str]]
_ALREADY_STOPPED_HINTS = ("no active", "not found", "does not exist", "no session", "already stopped")


def _completed_wavs_from_transcripts(
    batch: ColabBatch,
    *,
    transcripts_dir: Path,
    complete_output_keys: set[tuple[str, str]],
) -> set[Path]:
    """Return WAVs named by a combined manifest whose clean and romanized outputs exist."""
    target_dates_by_source: dict[str, dict[str, set[str]]] = {}
    for station, _ddmmyy in batch.day_keys:
        manifest_path = Path(transcripts_dir) / station / ".combined_manifest.json"
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(manifest, dict):
            continue
        for combined_name, sources in manifest.items():
            if not isinstance(combined_name, str) or not combined_name.endswith("_combined_kannada.txt"):
                continue
            target_date = extract_ddmmyy(combined_name)
            if not isinstance(sources, list):
                continue
            station_sources = target_dates_by_source.setdefault(station, {})
            for source in sources:
                station_sources.setdefault(Path(str(source)).name, set()).add(target_date)

    completed: set[Path] = set()
    for station, wav_path in batch.wav_items:
        source_prefix = f"{wav_path.stem}_"
        source_dates = {
            target_date
            for name, dates in target_dates_by_source.get(station, {}).items()
            if name.startswith(source_prefix)
            for target_date in dates
        }
        if source_dates and all((station, target_date) in complete_output_keys for target_date in source_dates):
            completed.add(wav_path)
    return completed


def _terminate_process_group(proc: subprocess.Popen[Any], *, grace_sec: float = 3.0) -> None:
    """Terminate (and if needed SIGKILL) an entire `colab` subprocess group cleanly."""
    if proc.poll() is not None:
        return
    try:
        os.killpg(proc.pid, signal.SIGTERM)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.terminate()
        except OSError:
            return
    try:
        proc.wait(timeout=grace_sec)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        try:
            proc.kill()
        except OSError:
            pass
    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        pass


def resolve_colab_binary(preferred: str = "colab") -> str | None:
    """Resolve the `google-colab-cli` executable from explicit path, active venv, PATH, or ~/.local/bin."""
    return resolve_executable(preferred)


def resolve_hf_token() -> str | None:
    """Resolve optional HuggingFace token strictly from env or host-level `~/.cache/huggingface/token`."""
    for env_name in ("HF_TOKEN", "HUGGING_FACE_HUB_TOKEN"):
        val = (os.environ.get(env_name) or "").strip()
        if val:
            return val
    token_file = Path.home() / ".cache" / "huggingface" / "token"
    if token_file.is_file():
        token = token_file.read_text(encoding="utf-8", errors="ignore").strip()
        if token:
            return token
    return None


def _format_elapsed_short(seconds: float) -> str:
    """Format elapsed seconds compactly as `42s`, `3m12s`, or `1h05m`."""
    total = max(0, int(round(seconds)))
    if total < 60:
        return f"{total}s"
    mins, secs = divmod(total, 60)
    if mins < 60:
        return f"{mins}m{secs:02d}s"
    hours, rem_mins = divmod(mins, 60)
    return f"{hours}h{rem_mins:02d}m"


class ColabCliStageRunner:
    """Runs Whisper + LLM daily-merged transcription batches on Google Colab via `colab` CLI."""

    def __init__(
        self,
        *,
        oci_config_provider: YamlOciConfigProvider,
        station_config_path: Path,
        program_headings_path: Path,
        pipeline_config_path: Path | None = None,
        regular_programs_dir: Path | None = None,
        glossary_cache_path: Path | None = None,
        emit: Callable[[str], None] | None = None,
        cmd_runner: _CommandRunner | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
        progress_path: Path | None = None,
        lease_path: Path | None = None,
    ) -> None:
        self._oci_cfg_provider = oci_config_provider
        self._station_config_path = Path(station_config_path)
        self._program_headings_path = Path(program_headings_path)
        self._pipeline_config_path = Path(pipeline_config_path) if pipeline_config_path else None
        self._regular_programs_dir = Path(regular_programs_dir) if regular_programs_dir else None
        self._glossary_cache_path = Path(glossary_cache_path) if glossary_cache_path else None
        self._emit = emit or (lambda msg: _LOG.info("%s", msg))
        self._cmd_runner = cmd_runner
        self._sleep = sleep_fn
        default_root = getattr(oci_config_provider, "_root", None)
        self._progress_path = (
            Path(progress_path)
            if progress_path is not None
            else (Path(default_root) / "logs" / "colab_progress.txt" if default_root else None)
        )
        self._lease_path = (
            Path(lease_path)
            if lease_path is not None
            else (
                self._progress_path.with_name("colab_lease.json")
                if self._progress_path is not None
                else (Path(default_root) / "logs" / "colab_lease.json" if default_root else None)
            )
        )
        self._session_log_path = (
            self._progress_path.with_name("colab_sessions.log")
            if self._progress_path is not None
            else (
                self._lease_path.with_name("colab_sessions.log")
                if self._lease_path is not None
                else (Path(default_root) / "logs" / "colab_sessions.log" if default_root else None)
            )
        )
        self._tracker: ColabProgressTracker | None = None
        self._lifecycle_lock = threading.Lock()
        self._active_proc: subprocess.Popen[str] | None = None
        self._active_session: str | None = None
        self._active_endpoint: str | None = None
        self._active_colab_exe: str | None = None
        self._last_lease_touch: float = 0.0

    def batch_limit(self) -> int:
        """Return the live configured maximum WAV count for one station batch."""
        return max(1, self._oci_cfg_provider.get_config().max_batch_wavs)

    def _emit_line(self, message: str) -> None:
        self._emit(message)
        if self._tracker is not None:
            self._tracker.feed_line(message)

    def _touch_active_lease(self, *, force: bool = False) -> None:
        with self._lifecycle_lock:
            session_name = self._active_session
            now_mono = time.monotonic()
            if not session_name or (not force and (now_mono - self._last_lease_touch) < 30.0):
                return
            self._last_lease_touch = now_mono
        touch_session_lease(self._lease_path, session_name)

    def _invoke_cmd(
        self,
        cmd: list[str],
        *,
        label: str = "colab",
        input_text: str | None = None,
        stream: bool = False,
        heartbeat_interval_sec: float = 0.0,
        silence_timeout_sec: float = 0.0,
        timeout_sec: float = 0.0,
    ) -> subprocess.CompletedProcess[str]:
        if self._cmd_runner is not None:
            try:
                return self._cmd_runner(cmd, input_text=input_text)
            except TypeError:
                return self._cmd_runner(cmd)
        if not stream:
            try:
                return subprocess.run(
                    cmd,
                    input=input_text,
                    capture_output=True,
                    text=True,
                    check=False,
                    timeout=timeout_sec if timeout_sec > 0 else None,
                )
            except subprocess.TimeoutExpired as exc:
                return subprocess.CompletedProcess(
                    cmd,
                    124,
                    (exc.stdout or "") if isinstance(exc.stdout, str) else "",
                    f"{label} timed out after {int(timeout_sec)}s",
                )

        # Stream `colab` CLI output live in its own process group with heartbeat + silence/wall-clock watchdog.
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE if input_text is not None else None,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            start_new_session=True,
        )
        with self._lifecycle_lock:
            self._active_proc = proc

        stdin_thread: threading.Thread | None = None
        if input_text is not None and proc.stdin is not None:
            def _write_stdin() -> None:
                assert proc.stdin is not None
                try:
                    proc.stdin.write(input_text)
                    proc.stdin.flush()
                except OSError:
                    pass
                finally:
                    try:
                        proc.stdin.close()
                    except OSError:
                        pass

            stdin_thread = threading.Thread(target=_write_stdin, name="taranga-colab-stdin", daemon=True)
            stdin_thread.start()

        start_ts = time.monotonic()
        state_lock = threading.Lock()
        timing: dict[str, Any] = {"last_out": start_ts, "last_hb": start_ts, "timeout_reason": None}
        stop_hb = threading.Event()
        hb_thread: threading.Thread | None = None
        need_watchdog = heartbeat_interval_sec > 0 or silence_timeout_sec > 0 or timeout_sec > 0
        if need_watchdog:
            intervals = [x for x in (heartbeat_interval_sec, silence_timeout_sec, timeout_sec) if x > 0]
            min_interval = min(intervals)
            poll_step = min(5.0, max(0.02, min_interval / 4.0))

            def _heartbeat_loop() -> None:
                while not stop_hb.wait(poll_step):
                    now = time.monotonic()
                    reason: str | None = None
                    should_log = False
                    silent_for = 0.0
                    with state_lock:
                        silent_for = now - timing["last_out"]
                        elapsed = now - start_ts
                        if silence_timeout_sec > 0 and silent_for >= silence_timeout_sec:
                            reason = (
                                f"{label} produced no output for {_format_elapsed_short(silent_for)} "
                                f"(limit={_format_elapsed_short(silence_timeout_sec)}); killing hung colab process"
                            )
                            timing["timeout_reason"] = reason
                        elif timeout_sec > 0 and elapsed >= timeout_sec:
                            reason = (
                                f"{label} exceeded wall-clock limit {_format_elapsed_short(timeout_sec)}; "
                                "killing hung colab process"
                            )
                            timing["timeout_reason"] = reason
                        elif heartbeat_interval_sec > 0:
                            hb_interval = max(0.05, float(heartbeat_interval_sec))
                            if silent_for >= hb_interval and (now - timing["last_hb"]) >= hb_interval:
                                timing["last_hb"] = now
                                should_log = True
                    if reason is not None:
                        self._emit(f"[colab] ERROR: {reason}")
                        _terminate_process_group(proc)
                        return
                    if should_log:
                        now_str = now_ist().strftime("%H:%M:%S IST")
                        self._emit(
                            f"[{now_str}] [colab hb] {label} | "
                            f"step={_format_elapsed_short(now - start_ts)} | "
                            f"silent={_format_elapsed_short(silent_for)}"
                        )
                        self._touch_active_lease()

            hb_thread = threading.Thread(target=_heartbeat_loop, name="taranga-colab-hb", daemon=True)
            hb_thread.start()

        tail_lines: list[str] = []
        try:
            if proc.stdout is not None:
                for raw in proc.stdout:
                    with state_lock:
                        timing["last_out"] = time.monotonic()
                    self._touch_active_lease()
                    line = raw.rstrip("\r\n")
                    if line:
                        self._emit_line(line)
                        tail_lines.append(line)
                        if len(tail_lines) > 40:
                            tail_lines.pop(0)
            rc = proc.wait()
        finally:
            stop_hb.set()
            with self._lifecycle_lock:
                if self._active_proc is proc:
                    self._active_proc = None
            if hb_thread is not None:
                hb_thread.join(timeout=1.0)
            if stdin_thread is not None:
                stdin_thread.join(timeout=1.0)
            if proc.stdout is not None:
                try:
                    proc.stdout.close()
                except OSError:
                    pass
        timeout_reason = timing.get("timeout_reason")
        if timeout_reason:
            tail_lines.append(str(timeout_reason))
            rc = 124
        return subprocess.CompletedProcess(cmd, rc, "\n".join(tail_lines), "")

    def _run_checked(
        self,
        cmd: list[str],
        *,
        label: str,
        input_text: str | None = None,
        stream: bool = False,
        heartbeat_interval_sec: float = 0.0,
        silence_timeout_sec: float = 0.0,
        timeout_sec: float = 0.0,
        retries: int = 0,
        retry_wait_sec: int = 0,
    ) -> subprocess.CompletedProcess[str]:
        last_err: ServiceUnavailableError | None = None
        for attempt in range(max(0, retries) + 1):
            proc = self._invoke_cmd(
                cmd,
                label=label,
                input_text=input_text,
                stream=stream,
                heartbeat_interval_sec=heartbeat_interval_sec,
                silence_timeout_sec=silence_timeout_sec,
                timeout_sec=timeout_sec,
            )
            if proc.returncode == 0:
                return proc
            detail = (proc.stderr or proc.stdout or "").strip()
            last_err = ServiceUnavailableError(
                f"Colab command failed ({label}, exit {proc.returncode}): {detail[:400]}"
            )
            if attempt < retries:
                self._emit(
                    f"[colab] {label} failed (exit {proc.returncode}); "
                    f"retry {attempt + 1}/{retries} in {retry_wait_sec}s..."
                )
                if retry_wait_sec > 0:
                    self._sleep(retry_wait_sec)
        assert last_err is not None
        raise last_err

    def _stop_session(
        self,
        colab_exe: str,
        session_name: str,
        *,
        retries: int = 3,
        timeout_sec: float = 60.0,
        reason: str = "",
    ) -> bool:
        """Stop a Colab session with retries and clear its durable lease when confirmed stopped."""
        attempts = max(1, int(retries))
        last_detail = ""
        for attempt in range(1, attempts + 1):
            proc = self._invoke_cmd(
                [colab_exe, "stop", "-s", session_name],
                label=f"stop {session_name}",
                stream=False,
                timeout_sec=timeout_sec,
            )
            combined = f"{proc.stdout or ''}\n{proc.stderr or ''}".strip()
            lowered = combined.lower()
            stop_accepted = proc.returncode == 0 or any(hint in lowered for hint in _ALREADY_STOPPED_HINTS)
            if stop_accepted:
                status = self._invoke_cmd(
                    [colab_exe, "status"],
                    label=f"verify stop {session_name}",
                    stream=False,
                    timeout_sec=min(30.0, timeout_sec),
                )
                if status.returncode == 0:
                    active_names = {
                        item.session_name
                        for item in parse_colab_status_sessions(
                            status.stdout or "",
                            session_prefix=self._oci_cfg_provider.get_config().session_prefix,
                        )
                    }
                    if session_name not in active_names:
                        endpoint = self._active_endpoint if session_name == self._active_session else None
                        clear_session_lease(self._lease_path, session_name=session_name)
                        append_session_audit_log(
                            self._session_log_path,
                            event="stop",
                            session_name=session_name,
                            endpoint=endpoint,
                            detail=reason or None,
                        )
                        if session_name == self._active_session:
                            self._active_endpoint = None
                        suffix = f" ({reason})" if reason else ""
                        ep_suffix = f" endpoint={endpoint}" if endpoint else ""
                        self._emit(f"[colab] Stopped session '{session_name}'{ep_suffix}{suffix}.")
                        return True
                    last_detail = "session still appears in colab status after stop"
                else:
                    last_detail = f"stop verification failed: {(status.stderr or status.stdout or 'colab status failed')[:180]}"
            else:
                last_detail = combined[:240] or f"exit {proc.returncode}"
            if attempt < attempts:
                self._emit(
                    f"[colab] Stop session '{session_name}' failed ({last_detail}); "
                    f"retry {attempt}/{attempts - 1}..."
                )
                self._sleep(2.0)
        _LOG.warning("Failed to stop Colab session %s after %d attempt(s): %s", session_name, attempts, last_detail)
        self._emit(f"[colab] WARNING: Failed to stop session '{session_name}': {last_detail}")
        return False

    def stop_active_sessions(self, *, reason: str = "shutdown") -> list[str]:
        """Kill any running `colab` subprocess group and stop active/owned Colab sessions."""
        cfg = self._oci_cfg_provider.get_config()
        with self._lifecycle_lock:
            proc = self._active_proc
            active_session = self._active_session
            colab_exe = self._active_colab_exe or resolve_colab_binary(cfg.cli_binary)

        if proc is not None:
            _terminate_process_group(proc)

        targets: list[str] = []
        if active_session:
            targets.append(active_session)
        lease = read_session_lease(self._lease_path)
        if lease is not None and lease.owner_pid == os.getpid() and lease.session_name not in targets:
            targets.append(lease.session_name)

        stopped: list[str] = []
        if not colab_exe or not targets:
            return stopped
        for sess in targets:
            if self._stop_session(
                colab_exe,
                sess,
                retries=cfg.stop_retries,
                timeout_sec=cfg.stop_timeout_sec,
                reason=reason,
            ):
                stopped.append(sess)
        with self._lifecycle_lock:
            if self._active_session in stopped:
                self._active_session = None
        return stopped

    def cleanup_idle_sessions(self, *, force_all_idle: bool = False) -> list[str]:
        """Reap overdue, idle, or stale-lease sessions owned by the configured prefix."""
        cfg = self._oci_cfg_provider.get_config()
        lease = read_session_lease(self._lease_path)
        if lease is None:
            return []
        colab_exe = resolve_colab_binary(cfg.cli_binary)
        if not colab_exe:
            return []

        proc = self._invoke_cmd(
            [colab_exe, "status"],
            label="colab status",
            stream=False,
            timeout_sec=min(30.0, cfg.stop_timeout_sec),
        )
        if proc.returncode != 0:
            return []

        sessions = parse_colab_status_sessions(proc.stdout or "", session_prefix=cfg.session_prefix)
        if not sessions:
            # No remote Taranga sessions exist; clear any stale lease left behind by an earlier crash.
            lease = read_session_lease(self._lease_path)
            if lease is not None and (force_all_idle or lease.owner_pid != os.getpid()):
                clear_session_lease(self._lease_path, session_name=lease.session_name)
            return []

        now_ts = time.time()
        stopped: list[str] = []
        for sess in sessions:
            over_runtime = (
                cfg.max_session_runtime_sec > 0
                and sess.started_at_utc is not None
                and (now_ts - sess.started_at_utc) > cfg.max_session_runtime_sec
            )
            protected = False if force_all_idle else is_lease_protecting_session(
                lease,
                sess.session_name,
                now_ts=now_ts,
                idle_grace_sec=cfg.idle_reaper_grace_sec,
                max_runtime_sec=cfg.max_session_runtime_sec,
            )
            if over_runtime:
                reason = f"exceeded max runtime {_format_elapsed_short(cfg.max_session_runtime_sec)}"
            elif sess.status == "IDLE" and not protected:
                reason = "orphaned IDLE session"
            elif lease is not None and lease.session_name == sess.session_name and not protected:
                reason = "stale Colab lease"
            else:
                continue

            if self._stop_session(
                colab_exe,
                sess.session_name,
                retries=cfg.stop_retries,
                timeout_sec=cfg.stop_timeout_sec,
                reason=reason,
            ):
                stopped.append(sess.session_name)
        return stopped

    def _list_server_endpoints(self, colab_exe: str, *, timeout_sec: float = 30.0) -> set[str]:
        """Query `colab sessions` for active server-side VM endpoint IDs (best-effort)."""
        proc = self._invoke_cmd(
            [colab_exe, "sessions"],
            label="colab sessions",
            stream=False,
            timeout_sec=min(30.0, timeout_sec),
        )
        if proc.returncode != 0:
            return set()
        return parse_colab_sessions_endpoints(f"{proc.stdout or ''}\n{proc.stderr or ''}")

    def _provision_gpu(
        self,
        colab_exe: str,
        gpu_candidates: list[str],
        *,
        session_name: str,
        retries: int,
        retry_wait_sec: int,
        heartbeat_interval_sec: float,
        cmd_timeout_sec: float = 0.0,
        stop_timeout_sec: float = 60.0,
        stop_retries: int = 3,
    ) -> str:
        last_err: Exception | None = None
        for idx, cand in enumerate(gpu_candidates):
            self._emit(f"[colab] Provisioning {cand} runtime (session={session_name})...")
            for attempt in range(retries + 1):
                before_endpoints = self._list_server_endpoints(colab_exe, timeout_sec=stop_timeout_sec)
                append_session_audit_log(
                    self._session_log_path,
                    event="provision_start",
                    session_name=session_name,
                    gpu=cand,
                    detail=f"attempt={attempt + 1}/{retries + 1}",
                )
                try:
                    proc = self._run_checked(
                        [colab_exe, "new", "-s", session_name, "--gpu", cand],
                        label=f"provision {cand}",
                        stream=True,
                        heartbeat_interval_sec=heartbeat_interval_sec,
                        timeout_sec=cmd_timeout_sec,
                    )
                    endpoint = extract_colab_endpoint(f"{proc.stdout or ''}\n{proc.stderr or ''}")
                    if not endpoint:
                        after_endpoints = self._list_server_endpoints(colab_exe, timeout_sec=stop_timeout_sec)
                        new_endpoints = sorted(after_endpoints - before_endpoints)
                        if len(new_endpoints) == 1:
                            endpoint = new_endpoints[0]
                    with self._lifecycle_lock:
                        self._active_endpoint = endpoint
                    if endpoint and self._tracker is not None:
                        self._tracker.set_endpoint(endpoint)
                    if endpoint:
                        lease = read_session_lease(self._lease_path)
                        if lease is not None and lease.session_name == session_name:
                            write_session_lease(
                                self._lease_path,
                                ColabSessionLease(
                                    session_name=lease.session_name,
                                    owner_pid=lease.owner_pid,
                                    started_at=lease.started_at,
                                    last_activity_at=time.time(),
                                    max_runtime_sec=lease.max_runtime_sec,
                                    endpoint=endpoint,
                                ),
                            )
                    self._emit(
                        f"[colab] Session READY: session={session_name} "
                        f"endpoint={endpoint or '-'} gpu={cand} pid={os.getpid()}"
                    )
                    append_session_audit_log(
                        self._session_log_path,
                        event="provision_ready",
                        session_name=session_name,
                        endpoint=endpoint,
                        gpu=cand,
                    )
                    return cand
                except ServiceUnavailableError as exc:
                    last_err = exc
                    failed_ep = extract_colab_endpoint(str(exc))
                    append_session_audit_log(
                        self._session_log_path,
                        event="provision_failed",
                        session_name=session_name,
                        endpoint=failed_ep,
                        gpu=cand,
                        detail=str(exc)[:180],
                    )
                    # Defensive cleanup in case `colab new` allocated a VM before timing out/erroring.
                    self._stop_session(
                        colab_exe,
                        session_name,
                        retries=min(2, stop_retries),
                        timeout_sec=stop_timeout_sec,
                        reason="cleanup after failed provision",
                    )
                    after_endpoints = self._list_server_endpoints(colab_exe, timeout_sec=stop_timeout_sec)
                    leaked_endpoints = sorted(after_endpoints - before_endpoints)
                    for leaked_ep in leaked_endpoints:
                        self._emit(
                            f"[colab] Detected leaked untracked VM '{leaked_ep}' after failed provision; stopping..."
                        )
                        self._stop_session(
                            colab_exe,
                            leaked_ep,
                            retries=min(2, stop_retries),
                            timeout_sec=stop_timeout_sec,
                            reason="cleanup leaked untracked VM after failed provision",
                        )
                    if attempt < retries:
                        self._emit(
                            f"[colab] {cand} unavailable; retry {attempt + 1}/{retries} in {retry_wait_sec}s..."
                        )
                        if retry_wait_sec > 0:
                            self._sleep(retry_wait_sec)
            if idx + 1 < len(gpu_candidates):
                self._emit(f"[colab] Falling back from {cand} to {gpu_candidates[idx + 1]}...")
        assert last_err is not None
        raise last_err

    def _execute_batch(
        self,
        colab_exe: str,
        session_name: str,
        batch: ColabBatch,
        *,
        total_batches: int,
        transcripts_dir: Path,
        hf_token: str | None,
        keep_wav: bool,
        upload_retries: int,
        upload_retry_wait_sec: int,
        heartbeat_interval_sec: float,
        exec_silence_timeout_sec: float = 900.0,
        cmd_timeout_sec: float = 600.0,
    ) -> tuple[int, int]:
        with tempfile.TemporaryDirectory(prefix=f"taranga_colab_b{batch.index}_") as tmp_str:
            tmp = Path(tmp_str)
            meta_bundle_path = tmp / f"batch_{batch.index}_meta.tar.gz"
            results_path = tmp / f"results_{batch.index}.tar.gz"
            packed_meta = pack_batch_bundle(
                batch,
                meta_bundle_path,
                station_config_path=self._station_config_path,
                program_headings_path=self._program_headings_path,
                pipeline_config_path=self._pipeline_config_path,
                regular_programs_dir=self._regular_programs_dir,
                existing_transcripts_dir=transcripts_dir,
                glossary_cache_path=self._glossary_cache_path,
                include_wavs=False,
            )
            meta_kb = meta_bundle_path.stat().st_size / 1024.0
            self._emit(
                f"[colab] Batch {batch.index}/{total_batches}: uploading metadata ({packed_meta} files, "
                f"{meta_kb:.0f} KB) + {len(batch.wav_items)} WAV(s) individually "
                f"(stations={batch.stations}, dates={batch.dates})"
            )
            self._run_checked(
                [
                    colab_exe,
                    "upload",
                    "-s",
                    session_name,
                    str(meta_bundle_path),
                    f"/content/batch_{batch.index}_meta.tar.gz",
                ],
                label=f"upload batch {batch.index} meta",
                stream=True,
                heartbeat_interval_sec=heartbeat_interval_sec,
                timeout_sec=cmd_timeout_sec,
                retries=upload_retries,
                retry_wait_sec=upload_retry_wait_sec,
            )
            for wav_idx, (st_id, wav_path) in enumerate(batch.wav_items, start=1):
                wav_bundle = tmp / f"batch_{batch.index}_wav_{wav_idx}.tar.gz"
                pack_single_wav_bundle(st_id, wav_path, wav_bundle)
                wav_mb = wav_bundle.stat().st_size / (1024 * 1024)
                self._emit_line(
                    f"[colab] Batch {batch.index}/{total_batches}: uploading WAV {wav_idx}/{len(batch.wav_items)} "
                    f"({st_id}/{wav_path.name}, {wav_mb:.1f} MB)"
                )
                self._run_checked(
                    [
                        colab_exe,
                        "upload",
                        "-s",
                        session_name,
                        str(wav_bundle),
                        f"/content/batch_{batch.index}_wav_{wav_idx}.tar.gz",
                    ],
                    label=f"upload batch {batch.index} wav {wav_idx}",
                    stream=True,
                    heartbeat_interval_sec=heartbeat_interval_sec,
                    timeout_sec=cmd_timeout_sec,
                    retries=upload_retries,
                    retry_wait_sec=upload_retry_wait_sec,
                )
                wav_bundle.unlink(missing_ok=True)
            exec_cmd = [
                colab_exe,
                "exec",
                "-s",
                session_name,
                "--timeout",
                "0",
                "--env",
                "TARANGA_AUDIO_DIR=/content/work",
                "--env",
                "PYTHONUNBUFFERED=1",
                "--env",
                "TQDM_DISABLE=1",
                "--env",
                "HF_HUB_DISABLE_PROGRESS_BARS=1",
            ]
            if hf_token:
                exec_cmd.extend(["--env", f"HF_TOKEN={hf_token}"])
            exec_code = build_remote_batch_exec_code(
                batch.index,
                batch.dates,
                wav_bundle_count=len(batch.wav_items),
                file_group_size=1,
            )
            exec_error: Exception | None = None
            try:
                self._run_checked(
                    exec_cmd,
                    label=f"exec batch {batch.index}",
                    input_text=exec_code,
                    stream=True,
                    heartbeat_interval_sec=heartbeat_interval_sec,
                    silence_timeout_sec=exec_silence_timeout_sec,
                )
            except Exception as exc:
                exec_error = exc
            self._emit("[watch] saving and verifying Colab results")
            self._run_checked(
                [colab_exe, "download", "-s", session_name, f"/content/results_{batch.index}.tar.gz", str(results_path)],
                label=f"download batch {batch.index}",
                stream=True,
                heartbeat_interval_sec=heartbeat_interval_sec,
                timeout_sec=cmd_timeout_sec,
                retries=upload_retries,
                retry_wait_sec=upload_retry_wait_sec,
            )
            written = unpack_batch_results(results_path, transcripts_dir=transcripts_dir)

        output_types: dict[tuple[str, str], set[str]] = {}
        out_root = Path(transcripts_dir).resolve()
        for out_path in written:
            if out_path.suffix != ".txt":
                continue
            try:
                rel_parts = out_path.resolve().relative_to(out_root).parts
            except ValueError:
                continue
            if len(rel_parts) >= 2:
                output_kind = (
                    "clean" if out_path.name.endswith("_clean_kannada.txt")
                    else "romanized" if out_path.name.endswith("_romanized.txt")
                    else None
                )
                if output_kind:
                    output_types.setdefault((rel_parts[0], extract_ddmmyy(rel_parts[-1])), set()).add(output_kind)
        completed_keys = {key for key, kinds in output_types.items() if {"clean", "romanized"}.issubset(kinds)}
        completed_wavs = _completed_wavs_from_transcripts(
            batch,
            transcripts_dir=out_root,
            complete_output_keys=completed_keys,
        )

        cleaned = 0
        if not keep_wav:
            self._emit(f"[watch] removing completed WAVs ({len(completed_wavs)} eligible)")
            for wav_path in completed_wavs:
                if wav_path.is_file():
                    wav_path.unlink(missing_ok=True)
                    cleaned += 1
            self._emit(f"[watch] cleaned {cleaned} WAV(s)")

        if exec_error is not None:
            raise exec_error
        wav_source_dates = {(station, extract_ddmmyy(wav_path.name)) for station, wav_path in batch.wav_items}
        incomplete_recombine_keys = [
            key for key in batch.day_keys if key not in wav_source_dates and key not in completed_keys
        ]
        waiting_wavs = len(batch.wav_items) - len(completed_wavs)
        if waiting_wavs or incomplete_recombine_keys:
            raise ServiceUnavailableError(
                f"Colab batch {batch.index} did not produce complete cleaned and romanized transcripts "
                f"for {waiting_wavs} WAV(s) and recombine target(s) {incomplete_recombine_keys}; "
                "preserving incomplete work for retry."
            )
        self._emit(f"[watch] saved and verified {len(written)} transcript output(s)")
        return len(written), cleaned

    def run_colab(
        self,
        *,
        pending_wavs_dir: Path,
        transcripts_dir: Path,
        gpu: str | None,
        apply: bool,
        allow_t4_fallback: bool | None = None,
        batch_days: int | None = None,
        keep_wav: bool | None = None,
        stations: list[str] | None = None,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        local_today: date | None = None,
        recombine_day_keys: list[tuple[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Run (or dry-run preview) batched Colab GPU transcription for pending 16kHz WAVs."""
        cfg: OciColabConfig = self._oci_cfg_provider.get_config()
        eff_t4 = cfg.allow_t4_fallback if allow_t4_fallback is None else bool(allow_t4_fallback)
        requested_batch_days = max(1, int(batch_days or cfg.batch_days))
        eff_batch_days = min(requested_batch_days, cfg.batch_days)
        eff_keep_wav = cfg.keep_wav if keep_wav is None else bool(keep_wav)
        gpu_candidates = parse_gpu_preferences(gpu or cfg.default_gpu, allow_t4_fallback=eff_t4)

        all_wavs = discover_pending_wavs(pending_wavs_dir, stations_filter=stations)
        allowed_dates = resolve_allowed_wav_dates(
            all_wavs,
            date_mode=date_mode,
            dates=dates or [],
            last_days=last_days,
            today=local_today or date.today(),
        )
        wav_items = (
            [(st, wp) for st, wp in all_wavs if extract_ddmmyy(wp.name) in allowed_dates]
            if allowed_dates is not None
            else all_wavs
        )
        batches = build_colab_batches(
            wav_items,
            batch_days=eff_batch_days,
            max_batch_wavs=cfg.max_batch_wavs,
            recombine_day_keys=recombine_day_keys,
        )
        # Recombine-only groups wait until a batch with actual WAV work can carry them.
        batches = [batch for batch in batches if batch.wav_items][:1]

        summary = ColabRunSummary(
            status="no_pending_wavs" if not batches else ("dry_run" if not apply else "running"),
            apply=apply,
            gpu_candidates=gpu_candidates,
            pending_wavs=len(wav_items),
            batches_planned=len(batches),
            transcripts_dir=str(transcripts_dir),
            batch_details=[
                {
                    "batch": b.index,
                    "wav_count": len(b.wav_items),
                    "dates": b.dates,
                    "stations": b.stations,
                    "day_keys": [{"station": station, "date": ddmm} for station, ddmm in b.day_keys],
                }
                for b in batches
            ],
        )
        if not batches or not apply:
            return summary.to_dict()

        colab_exe = resolve_colab_binary(cfg.cli_binary)
        if not colab_exe:
            raise ServiceUnavailableError(
                f"Colab CLI '{cfg.cli_binary}' not found on PATH or in active venv. "
                "Install google-colab-cli and sign in before running `colab --apply`."
            )
        if not cfg.pipeline_script.is_file():
            raise ServiceUnavailableError(
                f"Colab worker script not found: {cfg.pipeline_script}. "
                "Check colab.pipeline_script in config/oci.yaml."
            )

        # Reap any orphaned IDLE `taranga-*` session left behind by an earlier crash before provisioning.
        self.cleanup_idle_sessions(force_all_idle=False)

        session_name = f"{cfg.session_prefix}-IST-{now_ist().strftime('%Y%m%d-%H%M%S')}"
        hf_token = resolve_hf_token()
        self._tracker = ColabProgressTracker(
            batches,
            session_name=session_name,
            gpu=",".join(gpu_candidates),
            progress_path=self._progress_path,
        )
        now_ts = time.time()
        with self._lifecycle_lock:
            self._active_session = session_name
            self._active_colab_exe = colab_exe
            self._last_lease_touch = time.monotonic()
        write_session_lease(
            self._lease_path,
            ColabSessionLease(
                session_name=session_name,
                owner_pid=os.getpid(),
                started_at=now_ts,
                last_activity_at=now_ts,
                max_runtime_sec=cfg.max_session_runtime_sec,
            ),
        )
        try:
            try:
                summary.selected_gpu = self._provision_gpu(
                    colab_exe,
                    gpu_candidates,
                    session_name=session_name,
                    retries=cfg.provision_retries,
                    retry_wait_sec=cfg.provision_retry_wait_sec,
                    heartbeat_interval_sec=cfg.heartbeat_interval_sec,
                    cmd_timeout_sec=cfg.cmd_timeout_sec,
                    stop_timeout_sec=cfg.stop_timeout_sec,
                    stop_retries=cfg.stop_retries,
                )
                self._touch_active_lease(force=True)
                self._tracker.set_gpu(summary.selected_gpu, status="Installing packages")

                if cfg.install_packages:
                    self._emit(f"[colab] Installing runtime packages: {', '.join(cfg.install_packages)}")
                    self._run_checked(
                        [colab_exe, "install", "-s", session_name, *cfg.install_packages],
                        label="install packages",
                        stream=True,
                        heartbeat_interval_sec=cfg.heartbeat_interval_sec,
                        timeout_sec=cfg.cmd_timeout_sec,
                    )
                self._touch_active_lease(force=True)
                self._tracker.set_run_status("Uploading worker")
                self._run_checked(
                    [colab_exe, "upload", "-s", session_name, str(cfg.pipeline_script), "/content/daily_merged_pipeline.py"],
                    label="upload worker script",
                    stream=True,
                    heartbeat_interval_sec=cfg.heartbeat_interval_sec,
                    timeout_sec=cfg.cmd_timeout_sec,
                )
                for batch in batches:
                    self._touch_active_lease(force=True)
                    self._tracker.start_batch(batch.index)
                    try:
                        written_cnt, cleaned_cnt = self._execute_batch(
                            colab_exe,
                            session_name,
                            batch,
                            total_batches=len(batches),
                            transcripts_dir=transcripts_dir,
                            hf_token=hf_token,
                            keep_wav=eff_keep_wav,
                            upload_retries=cfg.upload_retries,
                            upload_retry_wait_sec=cfg.upload_retry_wait_sec,
                            heartbeat_interval_sec=cfg.heartbeat_interval_sec,
                            exec_silence_timeout_sec=cfg.exec_silence_timeout_sec,
                            cmd_timeout_sec=cfg.cmd_timeout_sec,
                        )
                    except Exception:
                        self._tracker.finish_batch(batch.index, failed=True)
                        raise
                    self._tracker.finish_batch(batch.index)
                    summary.batches_completed += 1
                    summary.transcripts_written += written_cnt
                    summary.wavs_cleaned += cleaned_cnt
                summary.status = "completed"
                self._tracker.set_run_status("Completed")
            finally:
                try:
                    stopped = self._stop_session(
                        colab_exe,
                        session_name,
                        retries=cfg.stop_retries,
                        timeout_sec=cfg.stop_timeout_sec,
                        reason="run finished",
                    )
                    if not stopped and sys.exc_info()[0] is None:
                        raise ServiceUnavailableError(
                            f"Colab session '{session_name}' could not be confirmed stopped; "
                            "the watcher reaper will retry from the retained session lease."
                        )
                finally:
                    with self._lifecycle_lock:
                        if self._active_session == session_name:
                            self._active_session = None
                        self._active_colab_exe = None
        except Exception:
            self._tracker.set_run_status("Failed")
            raise
        finally:
            self._tracker = None

        return summary.to_dict()
