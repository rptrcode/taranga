"""Concrete I/O adapters for pipeline: YAML config, rsync/SSH pull, ffmpeg prep, and Colab hook."""

from __future__ import annotations

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from datetime import date
import fcntl
import logging
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import threading
from typing import Any, Callable, Iterator

from app.core.config import load_yaml_mapping
from app.core.exceptions import ServiceUnavailableError

from .models import BulletinWindow, PipelineConfig, SUPPORTED_AUDIO_SUFFIXES

_LOG = logging.getLogger(__name__)
_PULL_LOCK_FILENAME = "taranga-pull.lock"


class YamlPipelineConfigProvider:
    """Live mtime-cached loader for `config/pipeline.yaml`."""

    def __init__(self, config_path: Path, *, project_root: Path | None = None) -> None:
        self._path = Path(config_path)
        self._root = (project_root or self._path.resolve().parent.parent).resolve()
        self._cached_mtime: float | None = None
        self._cached: PipelineConfig | None = None

    def get_config(self) -> PipelineConfig:
        mtime = self._path.stat().st_mtime if self._path.is_file() else -1.0
        if self._cached is not None and self._cached_mtime == mtime:
            return self._cached

        raw = load_yaml_mapping(self._path)
        pull = raw.get("remote_pull") if isinstance(raw.get("remote_pull"), dict) else {}
        prep = raw.get("prep") if isinstance(raw.get("prep"), dict) else {}
        watcher = raw.get("watcher") if isinstance(raw.get("watcher"), dict) else {}
        extract = raw.get("extract") if isinstance(raw.get("extract"), dict) else {}
        b_defaults = raw.get("bulletin_defaults") if isinstance(raw.get("bulletin_defaults"), dict) else {}
        raw_windows = raw.get("bulletin_windows") if isinstance(raw.get("bulletin_windows"), dict) else {}

        windows_map: dict[str, tuple[BulletinWindow, ...]] = {}
        for station_id, specs in raw_windows.items():
            if not isinstance(specs, list):
                continue
            parsed = tuple(w for s in specs if (w := BulletinWindow.from_spec(s)) is not None)
            windows_map[str(station_id)] = parsed

        env_pending = os.environ.get("TARANGA_PENDING_WAVS_DIR", "").strip()
        pending_raw = env_pending or prep.get("pending_wavs_dir")
        pending_dir = self._resolve_rel(pending_raw, self._root / "web" / "pending_wavs")
        readonly_prefix = Path(
            str(extract.get("readonly_legacy_prefix") or "/home/sptr/code/scraper/kannada_translate_schedule")
        ).resolve()

        cfg = PipelineConfig(
            ssh_host=str(pull.get("ssh_host") or "colorcode-vm").strip() or "colorcode-vm",
            remote_archive_dir=str(pull.get("remote_archive_dir") or "/data/hdd/code/scraper/fm_archive").strip(),
            remote_transcripts_dir=str(
                pull.get("remote_transcripts_dir") or "/data/hdd/code/scraper/transcripts"
            ).strip(),
            remote_pending_wavs_dir=str(
                pull.get("remote_pending_wavs_dir") or "/data/hdd/code/scraper/bulletin_wavs"
            ).strip(),
            ssh_connect_timeout_sec=max(5, int(pull.get("ssh_connect_timeout_sec") or 15)),
            ssh_ciphers=str(pull.get("ssh_ciphers") or "aes128-gcm@openssh.com,chacha20-poly1305@openssh.com"),
            parallel_streams=max(1, int(pull.get("parallel_streams") or 4)),
            pending_wav_transfer_batch_size=max(1, int(pull.get("pending_wav_transfer_batch_size") or 10)),
            today_min_age_min=max(1, int(pull.get("today_min_age_min") or 20)),
            bulletin_tolerance_minutes=max(0, int(b_defaults.get("tolerance_minutes") or 20)),
            chunk_duration_min=max(1, int(b_defaults.get("chunk_duration_min") or 15)),
            bulletin_windows=windows_map,
            pending_wavs_dir=pending_dir,
            wav_sample_rate=max(8000, int(prep.get("wav_sample_rate") or 16000)),
            wav_channels=max(1, int(prep.get("wav_channels") or 1)),
            trim_to_bulletin_window=bool(prep.get("trim_to_bulletin_window", True)),
            trim_pre_margin_min=max(0, int(prep.get("trim_pre_margin_min", 1))),
            trim_post_margin_min=max(0, int(prep.get("trim_post_margin_min", 2))),
            watcher_debounce_sec=max(5, int(watcher.get("debounce_sec") or 90)),
            watcher_retry_interval_sec=max(60, int(watcher.get("retry_interval_sec") or 1800)),
            watcher_reconcile_interval_sec=max(60, int(watcher.get("reconcile_interval_sec") or 3600)),
            watcher_reconcile_grace_min=max(0, int(watcher.get("reconcile_grace_min", 60))),
            watcher_reconcile_max_retries=max(1, int(watcher.get("reconcile_max_retries") or 2)),
            watcher_run_log_retention_days=max(1, int(watcher.get("run_log_retention_days") or 7)),
            readonly_legacy_prefix=readonly_prefix,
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


class RsyncSshTransfer:
    """SSH + rsync archive transfer with non-blocking flock, parallel station streams, and live progress."""

    def __init__(
        self,
        *,
        lock_dir: Path | None = None,
        emit: Callable[[str], None] | None = None,
    ) -> None:
        self._lock_dir = lock_dir or Path(tempfile.gettempdir())
        self._emit_cb = emit
        self._emit_lock = threading.Lock()

    def _emit_line(self, message: str) -> None:
        if self._emit_cb is None:
            return
        with self._emit_lock:
            self._emit_cb(message)

    def _ssh_base(self, config: PipelineConfig) -> list[str]:
        return [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            f"ConnectTimeout={config.ssh_connect_timeout_sec}",
            "-c",
            config.ssh_ciphers,
        ]

    @contextmanager
    def _pull_lock(self, *, enabled: bool) -> Iterator[None]:
        if not enabled:
            yield
            return
        self._lock_dir.mkdir(parents=True, exist_ok=True)
        lock_file = (self._lock_dir / _PULL_LOCK_FILENAME).open("w", encoding="utf-8")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            finally:
                lock_file.close()

    def get_remote_today(self, config: PipelineConfig) -> date:
        cmd = [*self._ssh_base(config), config.ssh_host, "date +%Y-%m-%d"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=config.ssh_connect_timeout_sec + 5)
        return date.fromisoformat(proc.stdout.strip())

    def list_remote_date_dirs(self, config: PipelineConfig) -> list[str]:
        quoted = shlex.quote(config.remote_archive_dir)
        # Fail loudly when remote_archive_dir is missing instead of silently returning 0 files.
        remote_cmd = f"test -d {quoted} && ls -1 {quoted}"
        cmd = [*self._ssh_base(config), config.ssh_host, remote_cmd]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                check=False,
                timeout=config.ssh_connect_timeout_sec + 10,
            )
        except subprocess.TimeoutExpired as exc:
            raise ServiceUnavailableError(
                f"Timed out listing remote archive directory {config.ssh_host}:{config.remote_archive_dir}"
            ) from exc
        if proc.returncode != 0:
            err = (proc.stderr or "").strip()
            detail = f" ({err})" if err else ""
            raise ServiceUnavailableError(
                f"Remote archive directory not accessible on {config.ssh_host}: {config.remote_archive_dir}{detail}"
            )
        return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]

    def list_eligible_remote_files(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        min_age_minutes: int | None,
        stations: list[str],
    ) -> list[str]:
        target = shlex.quote(f"{config.remote_archive_dir.rstrip('/')}/{remote_day_dir}")
        # GNU find rounds -mmin down to whole minutes; +19 includes files aged at least 20 minutes.
        age_clause = f"-mmin +{max(1, int(min_age_minutes)) - 1}" if min_age_minutes is not None else ""
        remote_cmd = f"cd {target} && find . -type f {age_clause} -printf '%P\\n' 2>/dev/null || true"
        cmd = [*self._ssh_base(config), config.ssh_host, remote_cmd]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=True, timeout=config.ssh_connect_timeout_sec + 20)
        station_set = set(stations)
        eligible: list[str] = []
        for rel in sorted(ln.strip() for ln in proc.stdout.splitlines() if ln.strip()):
            suffix = Path(rel).suffix.lower()
            if suffix == ".wav" or suffix not in SUPPORTED_AUDIO_SUFFIXES:
                # Host pulls archive source recordings for playback but never copies OCI-owned WAV work files.
                continue
            if station_set:
                top = Path(rel).parts[0] if Path(rel).parts else ""
                if top not in station_set:
                    continue
            eligible.append(rel)
        return eligible

    def sync_day(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        local_day_dir: Path,
        rel_files: list[str] | None,
        apply: bool,
        keep_remote: bool,
        skip_existing: bool,
    ) -> list[Path]:
        if rel_files is not None and not rel_files:
            return []
        local_day_dir.mkdir(parents=True, exist_ok=True)
        groups = _group_rel_files_by_station(rel_files)
        max_workers = max(1, min(config.parallel_streams, len(groups)))

        transferred: list[Path] = []
        with self._pull_lock(enabled=apply):
            if max_workers == 1:
                for label, batch in groups:
                    transferred.extend(
                        self._run_rsync_batch(
                            config,
                            remote_day_dir=remote_day_dir,
                            local_day_dir=local_day_dir,
                            station_label=label,
                            rel_files=batch,
                            apply=apply,
                            keep_remote=keep_remote,
                            skip_existing=skip_existing,
                        )
                    )
            else:
                with ThreadPoolExecutor(max_workers=max_workers) as pool:
                    futures = {
                        pool.submit(
                            self._run_rsync_batch,
                            config,
                            remote_day_dir=remote_day_dir,
                            local_day_dir=local_day_dir,
                            station_label=label,
                            rel_files=batch,
                            apply=apply,
                            keep_remote=keep_remote,
                            skip_existing=skip_existing,
                        ): label
                        for label, batch in groups
                    }
                    for fut in as_completed(futures):
                        transferred.extend(fut.result())

        transferred.sort()
        return transferred

    def _run_rsync_batch(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        local_day_dir: Path,
        station_label: str,
        rel_files: list[str] | None,
        apply: bool,
        keep_remote: bool,
        skip_existing: bool,
    ) -> list[Path]:
        ssh_e = " ".join(shlex.quote(tok) for tok in self._ssh_base(config))
        remote_src = f"{config.ssh_host}:{config.remote_archive_dir.rstrip('/')}/{remote_day_dir}/"

        args = ["rsync", "-a", "--partial", "--itemize-changes", "-e", ssh_e]
        if not apply:
            args.append("--dry-run")
        if skip_existing:
            args.append("--ignore-existing")
        if apply and not keep_remote:
            args.append("--remove-source-files")

        total_expected = len(rel_files) if rel_files is not None else 0
        files_from_path: Path | None = None
        transferred: list[Path] = []
        tail_lines: list[str] = []

        if apply:
            self._emit_line(f"pull [{remote_day_dir}] {station_label}: starting ({total_expected} file(s))")

        try:
            if rel_files is not None:
                with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", suffix=".txt") as tf:
                    tf.write("\n".join(rel_files) + "\n")
                    files_from_path = Path(tf.name)
                args.extend(["--files-from", str(files_from_path)])
            args.extend([remote_src, f"{local_day_dir}/"])

            proc = subprocess.Popen(
                args,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.rstrip("\r\n")
                if not line:
                    continue
                tail_lines.append(line)
                if len(tail_lines) > 10:
                    tail_lines.pop(0)
                parts = line.split(None, 1)
                if len(parts) == 2 and parts[0].startswith((">f", "<f", "cf")):
                    rel_p = parts[1].strip()
                    if Path(rel_p).suffix.lower() in SUPPORTED_AUDIO_SUFFIXES:
                        transferred.append((local_day_dir / rel_p).resolve())
                        if apply:
                            count = len(transferred)
                            denom = f"/{total_expected}" if total_expected else ""
                            self._emit_line(f"pull [{remote_day_dir}] {station_label}: {count}{denom} {Path(rel_p).name}")
            rc = proc.wait()
            if rc != 0:
                tail = " | ".join(tail_lines[-3:])
                detail = f": {tail}" if tail else ""
                raise ServiceUnavailableError(
                    f"rsync failed for {remote_day_dir}/{station_label} (exit {rc}){detail}"
                )
        finally:
            if files_from_path and files_from_path.exists():
                files_from_path.unlink(missing_ok=True)

        mode_tag = "done" if apply else "dry-run"
        self._emit_line(f"pull [{remote_day_dir}] {station_label}: {mode_tag} ({len(transferred)} file(s))")
        return transferred

    def prune_empty_remote_day(self, config: PipelineConfig, *, remote_day_dir: str) -> bool:
        target = shlex.quote(f"{config.remote_archive_dir.rstrip('/')}/{remote_day_dir}")
        cmd = [*self._ssh_base(config), config.ssh_host, f"find {target} -depth -type d -empty -delete 2>/dev/null || true"]
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=config.ssh_connect_timeout_sec + 15)
        return proc.returncode == 0

    def sync_transcripts(
        self,
        config: PipelineConfig,
        *,
        local_transcripts_dir: Path,
        stations: list[str],
        apply: bool,
    ) -> list[Path]:
        """Pull `.txt` transcripts from OCI `remote_transcripts_dir` into `local_transcripts_dir` in one rsync pass."""
        local_transcripts_dir.mkdir(parents=True, exist_ok=True)
        ssh_e = " ".join(shlex.quote(tok) for tok in self._ssh_base(config))
        remote_base = config.remote_transcripts_dir.rstrip("/")
        remote_src = f"{config.ssh_host}:{remote_base}/"
        station_targets = sorted({st.strip() for st in stations if st and st.strip()})

        cmd = [
            "rsync",
            "-rltz",
            "--update",
            "--prune-empty-dirs",
            "--itemize-changes",
            "--out-format=%n",
        ]
        if station_targets:
            for st in station_targets:
                cmd.append(f"--include={st}/")
                cmd.append(f"--include={st}/*.txt")
                cmd.append(f"--include={st}/.combined_manifest.json")
        else:
            cmd.append("--include=*/")
            cmd.append("--include=*.txt")
            cmd.append("--include=.combined_manifest.json")
        cmd.extend(["--exclude=*", "-e", ssh_e])
        if not apply:
            cmd.append("--dry-run")
        cmd.extend([remote_src, f"{local_transcripts_dir}/"])

        transferred: list[Path] = []
        with self._pull_lock(enabled=apply):
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                err = (proc.stderr or "").strip()
                raise ServiceUnavailableError(
                    f"rsync transcripts failed from {remote_src} (exit {proc.returncode}): {err}"
                )
            for line in proc.stdout.splitlines():
                rel = line.strip()
                if not rel or rel.endswith("/") or not rel.endswith(".txt"):
                    continue
                transferred.append(local_transcripts_dir / rel)

        transferred.sort()
        mode_tag = "done" if apply else "dry-run"
        self._emit_line(f"pull_transcripts: {mode_tag} ({len(transferred)} file(s))")
        return transferred

    def sync_pending_wavs(
        self,
        config: PipelineConfig,
        *,
        local_pending_wavs_dir: Path,
        wav_paths: list[Path] | None = None,
        apply: bool,
    ) -> list[Path]:
        """Move completed local pending WAVs to the OCI-owned queue after a successful rsync."""
        local_root = Path(local_pending_wavs_dir).resolve()
        selected_paths = (
            sorted(path for path in wav_paths if path.is_file() and not path.is_symlink())
            if wav_paths is not None
            else sorted(path for path in local_root.rglob("*.wav") if path.is_file() and not path.is_symlink())
            if local_root.is_dir()
            else []
        )
        if not selected_paths:
            return []

        relative_paths = [path.resolve().relative_to(local_root).as_posix() for path in selected_paths]
        if not apply:
            return selected_paths

        remote_root = config.remote_pending_wavs_dir.rstrip("/")
        mkdir_cmd = f"mkdir -p -- {shlex.quote(remote_root)}"
        mkdir_proc = subprocess.run(
            [*self._ssh_base(config), config.ssh_host, mkdir_cmd],
            capture_output=True,
            text=True,
            check=False,
            timeout=config.ssh_connect_timeout_sec + 10,
        )
        if mkdir_proc.returncode != 0:
            detail = (mkdir_proc.stderr or "").strip()
            raise ServiceUnavailableError(
                f"Could not create OCI pending WAV queue {config.ssh_host}:{remote_root}"
                + (f": {detail}" if detail else "")
            )

        files_from_path: Path | None = None
        ssh_e = " ".join(shlex.quote(tok) for tok in self._ssh_base(config))
        remote_destination_path = shlex.quote(f"{remote_root}/")
        remote_dest = f"{config.ssh_host}:{remote_destination_path}"
        args = [
            "rsync",
            "-a",
            "--partial",
            "--delay-updates",
            "--remove-source-files",
            "--prune-empty-dirs",
            "-e",
            ssh_e,
        ]
        try:
            with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", suffix=".txt") as handle:
                handle.write("\n".join(relative_paths) + "\n")
                files_from_path = Path(handle.name)
            args.extend(["--files-from", str(files_from_path), f"{local_root}/", remote_dest])
            proc = subprocess.run(
                args,
                capture_output=True,
                text=True,
                check=False,
                timeout=max(300, config.ssh_connect_timeout_sec * 60),
            )
            if proc.returncode != 0:
                detail = (proc.stderr or proc.stdout or "").strip()
                raise ServiceUnavailableError(
                    f"Could not transfer pending WAVs to {config.ssh_host}:{remote_root}"
                    + (f": {detail[-1200:]}" if detail else "")
                )
            remaining = [path for path in selected_paths if path.exists()]
            if remaining:
                raise ServiceUnavailableError(
                    f"Rsync reported success but left {len(remaining)} pending WAV(s) on the host; "
                    "the files remain available for retry"
                )
        except subprocess.TimeoutExpired as exc:
            raise ServiceUnavailableError(
                f"Timed out transferring pending WAVs to {config.ssh_host}:{remote_root}"
            ) from exc
        finally:
            if files_from_path is not None:
                files_from_path.unlink(missing_ok=True)

        self._emit_line(f"pending WAVs: transferred {len(selected_paths)} file(s) to OCI")
        return selected_paths


def _group_rel_files_by_station(rel_files: list[str] | None) -> list[tuple[str, list[str] | None]]:
    """Partition relative file paths by top-level station directory for parallel rsync streams."""
    if rel_files is None:
        return [("all", None)]
    grouped: dict[str, list[str]] = defaultdict(list)
    for rel in rel_files:
        parts = Path(rel).parts
        station = parts[0] if len(parts) >= 2 else "root"
        grouped[station].append(rel)
    return [(station, grouped[station]) for station in sorted(grouped)]


class FfmpegAudioTranscoder:
    """Converts bulletin-overlapping audio files into 16kHz mono WAVs using `ffmpeg`."""

    def convert_to_wav(
        self,
        src: Path,
        dst: Path,
        *,
        sample_rate: int,
        channels: int,
        start_sec: int | None = None,
        duration_sec: int | None = None,
    ) -> bool:
        dst.parent.mkdir(parents=True, exist_ok=True)
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
        ]
        if start_sec is not None and start_sec > 0:
            cmd.extend(["-ss", str(start_sec)])
        cmd.extend(["-i", str(src)])
        if duration_sec is not None and duration_sec > 0:
            cmd.extend(["-t", str(duration_sec)])
        cmd.extend([
            "-ac",
            str(channels),
            "-ar",
            str(sample_rate),
            str(dst),
        ])
        proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if proc.returncode != 0:
            _LOG.warning("ffmpeg failed for %s: %s", src, proc.stderr.strip())
            return False
        return dst.is_file()


class NoOpColabStageRunner:
    """No-op Colab runner used in unit tests when Colab GPU execution is stubbed."""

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
        **_kwargs: Any,
    ) -> dict[str, Any]:
        _ = (allow_t4_fallback, batch_days, keep_wav, stations, _kwargs)
        wav_count = sum(1 for _ in pending_wavs_dir.rglob("*.wav")) if pending_wavs_dir.is_dir() else 0
        return {
            "status": "deferred_to_step_13",
            "pending_wavs": wav_count,
            "gpu": gpu or "T4",
            "apply": apply,
            "transcripts_dir": str(transcripts_dir),
            "note": "No-op Colab runner active (use ColabCliStageRunner for live Colab execution).",
        }
