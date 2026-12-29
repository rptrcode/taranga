"""Concrete I/O providers for sync_jobs: subprocess runner, Colab CLI, filesystem status & console logs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Callable

from app.core.config import load_yaml_mapping
from app.core.process import build_subprocess_env, resolve_executable

from .health import (
    SshOciStatusProvider,
    SystemdUserServiceRestarter,
    collect_station_health,
    detect_service_restart_pending,
    discover_archive_day_dirs,
)
from .interfaces import SyncConfigProviderProtocol
from .log_hygiene import redact_log_text
from .models import CONSOLE_LOG_FILENAME_RE, SyncJobsConfig, VALID_STAGES

_LOG = logging.getLogger(__name__)
_DATE_DIR_RE = re.compile(r"^\d{6}$")
_STAGE_LINE_RE = re.compile(
    r"\b(?:stage|running|starting)\s*[:=\[]?\s*(pull_transcripts|pull|prep|colab|extract)\b",
    re.IGNORECASE,
)
_SKIP_STAGE_RE = re.compile(
    r"\bskipping\s+(pull_transcripts|pull|prep|colab|extract)\b",
    re.IGNORECASE,
)
_SUBSTAGE_LINE_RE = re.compile(
    r"\bsubstage\s*:\s*([a-z0-9_]+\.[a-z0-9_]+)(?:\s*\|\s*(.+))?$",
    re.IGNORECASE,
)
_LIVE_DETAIL_RE = re.compile(
    r"^(?:pull\s+\[[^\]]+\]\s+.+|prep\s+\[\d+/\d+\]\s+.+|maintenance\s+(?:cleanup|combine|tagging)(?:\s+\[[^\]]+\]\s+[^:]+)?\s*:.+)$",
    re.IGNORECASE,
)
_COLAB_SUBSTAGE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\[colab\]\s+(?:Provisioning|Creating session|Installing packages|Batch \d+/\d+:\s+uploading)", re.IGNORECASE), "colab.provision"),
    (re.compile(r"---\s*Stage 1:|\[asr-group\]|\[done-asr\]", re.IGNORECASE), "colab.asr"),
    (re.compile(r"\[stage2-en\]|\[done-en\]", re.IGNORECASE), "colab.translate"),
    (re.compile(r"\[stage3-refine-dual\]|\[stage4-romanize-cpu\]|\[done-clean\]|\[done-rom\]", re.IGNORECASE), "colab.refine"),
    (re.compile(r"\[colab\]\s+Downloaded\b|BATCH_DONE\b", re.IGNORECASE), "colab.download"),
)
_CU_BALANCE_RE = re.compile(r"(?:balance|available|remaining)[^0-9]*([0-9]+(?:\.[0-9]+)?)\s*(?:cu|compute\s*units?)?", re.IGNORECASE)
_CU_RATE_RE = re.compile(r"(?:rate|burn)[^0-9]*([0-9]+(?:\.[0-9]+)?\s*(?:cu/h|cu/hr|/h|/hr)?)", re.IGNORECASE)
_ACTIVE_ASSIGN_RE = re.compile(r"(?:active\s*assignments?|assignments?)[^0-9]*([0-9]+)", re.IGNORECASE)


def build_sync_cli_command(base_cmd: tuple[str, ...], params: dict[str, Any]) -> list[str]:
    """Translate normalized sync job params into a CLI argument vector."""
    cmd = list(base_cmd)
    if cmd and cmd[0] in {"python", "python3"}:
        cmd[0] = sys.executable
    stages = [s for s in params.get("stages", []) if s in VALID_STAGES]
    if stages:
        cmd.extend(["--stages", ",".join(stages)])
    if params.get("apply"):
        cmd.append("--apply")

    date_mode = str(params.get("date_mode") or "all")
    cmd.extend(["--date-mode", date_mode])
    if date_mode == "last_days":
        cmd.extend(["--last-days", str(max(1, int(params.get("last_days") or 2)))])
    elif date_mode in {"custom", "today"}:
        dates = params.get("dates") or []
        for d in dates:
            cmd.extend(["--date", str(d)])

    for station in params.get("stations") or []:
        cmd.extend(["--station", str(station)])
    if params.get("gpu"):
        cmd.extend(["--gpu", str(params["gpu"])])
    if params.get("allow_t4_fallback"):
        cmd.append("--allow-t4-fallback")
    if params.get("batch_days") is not None:
        cmd.extend(["--batch-days", str(int(params["batch_days"]))])
    if params.get("force"):
        cmd.append("--force")
    if params.get("recheck_archive"):
        cmd.append("--recheck-archive")
    if params.get("keep_remote"):
        cmd.append("--keep-remote")
    if params.get("skip_existing"):
        cmd.append("--skip-existing")
    if params.get("include_today"):
        cmd.append("--include-today")
        min_age = params.get("today_min_age_min")
        if min_age is not None:
            cmd.extend(["--today-min-age", str(max(0, int(min_age)))])
    if params.get("colab_only_on_bulletin_overlap"):
        cmd.append("--colab-only-on-bulletin-overlap")
    if params.get("colab_include_past_wavs"):
        cmd.append("--colab-include-past-wavs")
    if params.get("keep_wav"):
        cmd.append("--keep-wav")
    if params.get("verbose"):
        cmd.append("-v")
    return cmd


class SubprocessSyncCommandRunner:
    """Spawns detached background sync processes and streams output to local `web/logs/job_<id>.log`."""

    def __init__(
        self,
        config_provider: SyncConfigProviderProtocol,
        *,
        command_builder: Callable[[dict[str, Any]], list[str]] | None = None,
    ) -> None:
        self._config_provider = config_provider
        self._command_builder = command_builder
        self._lock = threading.Lock()
        self._procs: dict[int, subprocess.Popen[bytes]] = {}
        self._cancelled: set[int] = set()
        self._subscribers: dict[int, set[tuple[Any, Any]]] = {}

    def subscribe_logs(self, job_id: int, loop: Any, queue: Any) -> None:
        """Register an (event_loop, asyncio.Queue) subscriber for live log chunks of job_id."""
        with self._lock:
            self._subscribers.setdefault(job_id, set()).add((loop, queue))

    def unsubscribe_logs(self, job_id: int, loop: Any, queue: Any) -> None:
        """Unregister a live log subscriber."""
        with self._lock:
            subs = self._subscribers.get(job_id)
            if subs:
                subs.discard((loop, queue))
                if not subs:
                    self._subscribers.pop(job_id, None)

    def _broadcast_log(self, job_id: int, payload: tuple[int, str] | None) -> None:
        with self._lock:
            subs = list(self._subscribers.get(job_id, ()))
        for loop, queue in subs:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, payload)
            except Exception:
                pass

    def launch(
        self,
        *,
        job_id: int,
        params: dict[str, Any],
        log_path: Path,
        on_update: Callable[[int, dict[str, Any]], None],
    ) -> int:
        cfg = self._config_provider.get_config()
        cmd = self._command_builder(params) if self._command_builder else build_sync_cli_command(cfg.runner_command, params)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        started_iso = _utc_now_iso()

        try:
            log_fh = log_path.open("wb")
            log_fh.write(f"$ {' '.join(cmd)}\n".encode("utf-8"))
            log_fh.flush()
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=build_subprocess_env(),
                start_new_session=True,
                close_fds=True,
            )
        except OSError as exc:
            msg = f"Failed to launch sync command ({cmd[0] if cmd else 'empty'}): {exc}"
            log_path.write_text(f"$ {' '.join(cmd)}\nERROR: {msg}\n", encoding="utf-8")
            on_update(
                job_id,
                {
                    "status": "failed",
                    "started_at": started_iso,
                    "finished_at": _utc_now_iso(),
                    "exit_code": 127,
                    "summary_text": msg,
                },
            )
            return 0

        with self._lock:
            self._procs[job_id] = proc

        stages = [s for s in params.get("stages", []) if s in VALID_STAGES]
        on_update(
            job_id,
            {
                "status": "running",
                "pid": proc.pid,
                "started_at": started_iso,
                "current_stage": stages[0] if stages else None,
                "completed_stages": [],
                "skipped_stages": [],
                "current_substage": None,
                "completed_substages": [],
                "substage_detail": None,
            },
        )

        watcher = threading.Thread(
            target=self._watch_process,
            args=(job_id, proc, log_fh, log_path, stages, on_update),
            daemon=True,
            name=f"sync-job-{job_id}",
        )
        watcher.start()
        return proc.pid

    def cancel(self, *, job_id: int, pid: int | None) -> bool:
        with self._lock:
            self._cancelled.add(job_id)
            proc = self._procs.get(job_id)
        target_pid = proc.pid if proc is not None else pid
        if not target_pid:
            return False
        try:
            os.killpg(target_pid, signal.SIGTERM)
            return True
        except ProcessLookupError:
            return False
        except OSError as exc:
            _LOG.warning("Failed to terminate process group %s for job #%s: %s", target_pid, job_id, exc)
            return False

    def _watch_process(
        self,
        job_id: int,
        proc: subprocess.Popen[bytes],
        log_fh: Any,
        log_path: Path,
        stages: list[str],
        on_update: Callable[[int, dict[str, Any]], None],
    ) -> None:
        progress: dict[str, Any] = {
            "current_stage": stages[0] if stages else None,
            "completed_stages": [],
            "skipped_stages": [],
            "current_substage": None,
            "completed_substages": [],
            "substage_detail": None,
        }
        scan_pos = 0
        try:
            if proc.stdout is not None:
                stdout_fd = proc.stdout.fileno()
                while True:
                    raw = os.read(stdout_fd, 4096)
                    if not raw:
                        break
                    log_fh.write(raw)
                    log_fh.flush()
                    new_offset = log_fh.tell()
                    text = raw.decode("utf-8", errors="replace")
                    self._broadcast_log(job_id, (new_offset, text))
                    scan_pos, changed = _scan_log_progress(log_path, scan_pos, stages, progress)
                    if changed:
                        on_update(job_id, dict(progress))
            exit_code = proc.wait()
        finally:
            try:
                log_fh.close()
            except OSError:
                pass
            with self._lock:
                self._procs.pop(job_id, None)
                was_cancelled = job_id in self._cancelled
                self._cancelled.discard(job_id)

        if was_cancelled:
            status = "cancelled"
        elif exit_code == 0:
            status = "succeeded"
            if progress["current_substage"] and progress["current_substage"] not in progress["completed_substages"]:
                progress["completed_substages"].append(progress["current_substage"])
            skipped_set = set(progress["skipped_stages"])
            progress["completed_stages"] = [s for s in stages if s not in skipped_set]
            progress["current_stage"] = None
            progress["current_substage"] = None
        else:
            status = "failed"

        summary = _extract_summary_tail(log_path)
        on_update(
            job_id,
            {
                "status": status,
                "exit_code": exit_code,
                **progress,
                "finished_at": _utc_now_iso(),
                "summary_text": summary,
            },
        )
        self._broadcast_log(job_id, None)
        with self._lock:
            self._subscribers.pop(job_id, None)


class ColabCliUsageProvider:
    """Runs the configured `colab usage` command and parses balance/burn-rate/assignments."""

    def __init__(self, config_provider: SyncConfigProviderProtocol) -> None:
        self._config_provider = config_provider

    def fetch_usage(self) -> dict[str, Any]:
        cfg = self._config_provider.get_config()
        cmd = list(cfg.colab_usage_command)
        if cmd:
            resolved = resolve_executable(cmd[0])
            if resolved:
                cmd[0] = resolved
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
                env=build_subprocess_env(),
            )
        except FileNotFoundError:
            return {"available": False, "error": f"`{cmd[0]}` CLI not installed"}
        except subprocess.TimeoutExpired:
            return {"available": False, "error": "Colab usage check timed out"}
        except OSError as exc:
            return {"available": False, "error": str(exc)}

        output = (proc.stdout or "") + ("\n" + proc.stderr if proc.stderr else "")
        if proc.returncode != 0:
            first_line = next((ln.strip() for ln in output.splitlines() if ln.strip()), "Run `colab usage` to sign in")
            return {"available": False, "error": first_line}

        return parse_colab_usage_output(output)


def parse_colab_usage_output(output: str) -> dict[str, Any]:
    """Parse JSON or plain-text output from `colab usage` into the legacy API payload."""
    stripped = output.strip()
    if stripped.startswith("{"):
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, dict) and "balance_cu" in parsed:
                return {"available": True, **parsed}
        except ValueError:
            pass

    bal_match = _CU_BALANCE_RE.search(output)
    rate_match = _CU_RATE_RE.search(output)
    assign_match = _ACTIVE_ASSIGN_RE.search(output)
    if not bal_match:
        return {"available": False, "error": stripped.splitlines()[0] if stripped else "No quota output"}

    balance_cu = round(float(bal_match.group(1)), 2)
    usage_rate_text = rate_match.group(1).strip() if rate_match else None
    active_assignments = int(assign_match.group(1)) if assign_match else 0
    est_hours: float | None = None
    if usage_rate_text:
        num_m = re.search(r"([0-9]+(?:\.[0-9]+)?)", usage_rate_text)
        if num_m and float(num_m.group(1)) > 0:
            est_hours = round(balance_cu / float(num_m.group(1)), 1)

    return {
        "available": True,
        "balance_cu": balance_cu,
        "usage_rate_text": usage_rate_text,
        "est_hours_remaining": est_hours,
        "active_assignments": active_assignments,
    }


class FileSystemSystemStatusProvider:
    """Collects local archive days, disk usage, pending WAVs, schedule cache, station health, and YAML metadata."""

    def __init__(
        self,
        *,
        web_dir: Path,
        archive_dir: Path,
        station_config_path: Path,
        transcripts_dir: Path | None = None,
        pipeline_config_path: Path | None = None,
        app_dir: Path | None = None,
    ) -> None:
        self._web_dir = Path(web_dir)
        self._archive_dir = Path(archive_dir)
        self._station_config_path = Path(station_config_path)
        self._transcripts_dir = Path(transcripts_dir) if transcripts_dir is not None else None
        self._pipeline_config_path = (
            Path(pipeline_config_path)
            if pipeline_config_path is not None
            else self._station_config_path.resolve().parent / "pipeline.yaml"
        )
        self._app_dir = Path(app_dir) if app_dir is not None else Path(__file__).resolve().parents[2]
        self._started_at = time.time()

    def collect_status(self, config: SyncJobsConfig) -> dict[str, Any]:
        day_dirs = discover_archive_day_dirs(self._archive_dir)
        archive_info = self._collect_archive_info(day_dirs)
        pending_wavs = self._collect_pending_wavs(config.pending_wavs_dir)
        extract_cache = self._collect_extract_cache()
        scheduled_stations = self._load_station_ids()
        station_health, health_alerts = collect_station_health(
            station_ids=scheduled_stations,
            archive_dir=self._archive_dir,
            transcripts_dir=self._transcripts_dir,
            web_dir=self._web_dir,
            pipeline_config_path=self._pipeline_config_path,
            day_dirs=day_dirs,
        )
        return {
            "archive": archive_info,
            "pending_wavs": pending_wavs,
            "extract_cache": extract_cache,
            "station_health": station_health,
            "health_alerts": health_alerts,
            "service_restart": detect_service_restart_pending(self._app_dir, self._started_at),
            "remote_pull": {"ssh_host": config.ssh_host},
            "colab": {
                "default_gpu": config.default_gpu,
                "supported_gpus": list(config.supported_gpus),
            },
            "scheduled_stations": scheduled_stations,
            "today_live_sync": config.today_live_sync,
        }

    def _collect_archive_info(self, day_dirs: list[tuple[Any, str, Path]] | None = None) -> dict[str, Any]:
        exists = self._archive_dir.is_dir()
        resolved_days = day_dirs if day_dirs is not None else discover_archive_day_dirs(self._archive_dir)
        latest_day = resolved_days[-1][1] if resolved_days else None

        disk_target = self._archive_dir if exists else self._archive_dir.parent
        disk_free_gb = disk_total_gb = disk_used_pct = None
        if disk_target.exists():
            try:
                usage = shutil.disk_usage(disk_target)
                disk_free_gb = round(usage.free / (1024**3), 1)
                disk_total_gb = round(usage.total / (1024**3), 1)
                disk_used_pct = round((usage.used / usage.total) * 100, 1) if usage.total else 0.0
            except OSError:
                pass

        return {
            "exists": exists,
            "path": str(self._archive_dir),
            "day_count": len(resolved_days),
            "latest_day": latest_day,
            "disk_free_gb": disk_free_gb,
            "disk_total_gb": disk_total_gb,
            "disk_used_pct": disk_used_pct,
        }

    @staticmethod
    def _collect_pending_wavs(pending_dir: Path) -> dict[str, Any]:
        if not pending_dir.is_dir():
            return {"total": 0, "by_station": []}
        counts: dict[str, int] = {}
        try:
            for wav in pending_dir.rglob("*.wav"):
                if wav.is_file():
                    rel_parts = wav.relative_to(pending_dir).parts
                    station = rel_parts[0] if len(rel_parts) > 1 else "general"
                    counts[station] = counts.get(station, 0) + 1
        except OSError:
            pass
        by_station = [{"station": st, "count": cnt} for st, cnt in sorted(counts.items())]
        return {"total": sum(counts.values()), "by_station": by_station}

    def _collect_extract_cache(self) -> dict[str, Any]:
        data_dir = self._web_dir / "data"
        stations: list[dict[str, Any]] = []
        if data_dir.is_dir():
            for json_file in sorted(data_dir.glob("*.json")):
                if json_file.name == "stations.json":
                    continue
                station_id = json_file.stem
                try:
                    payload = json.loads(json_file.read_text(encoding="utf-8"))
                    days = payload.get("days") if isinstance(payload, dict) else None
                    day_cnt = len(days) if isinstance(days, dict) else 0
                    stations.append({
                        "id": station_id,
                        "up_to_date": day_cnt > 0,
                        "breakdown": f"{day_cnt} days",
                        "cache_summary": "up to date" if day_cnt > 0 else "empty",
                    })
                except (OSError, ValueError):
                    stations.append({
                        "id": station_id,
                        "up_to_date": False,
                        "breakdown": "unreadable",
                        "cache_summary": "error",
                    })
        return {
            "all_up_to_date": bool(stations) and all(s["up_to_date"] for s in stations),
            "stations": stations,
        }

    def _load_station_ids(self) -> list[str]:
        raw = load_yaml_mapping(self._station_config_path)
        stations_map = raw.get("stations")
        if isinstance(stations_map, dict):
            return [str(k) for k in stations_map.keys()]
        return []


class FileSystemConsoleLogProvider:
    """Scans and resolves standalone terminal sync logs (`cli_*.log`) safely inside `logs_dir`."""

    def list_console_logs(self, logs_dir: Path, *, limit: int = 10) -> list[dict[str, Any]]:
        if not logs_dir.is_dir():
            return []
        candidates: list[tuple[float, Path]] = []
        try:
            for entry in logs_dir.iterdir():
                if entry.is_file() and CONSOLE_LOG_FILENAME_RE.fullmatch(entry.name):
                    candidates.append((entry.stat().st_mtime, entry))
        except OSError:
            return []
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        now = time.time()
        items: list[dict[str, Any]] = []
        for mtime, path in candidates[: max(1, min(limit, 50))]:
            age_sec = max(0.0, now - mtime)
            items.append({
                "log_name": path.name,
                "size_bytes": path.stat().st_size,
                "updated_at": datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(),
                "status": "running" if age_sec < 30.0 else "completed",
            })
        return items

    def resolve_console_log(self, logs_dir: Path, log_name: str) -> Path | None:
        if not CONSOLE_LOG_FILENAME_RE.fullmatch(log_name):
            return None
        root = logs_dir.resolve()
        target = (root / log_name).resolve()
        if target.parent != root or not target.is_file():
            return None
        return target


def _scan_log_progress(
    log_path: Path,
    scan_pos: int,
    stages: list[str],
    progress: dict[str, Any],
) -> tuple[int, bool]:
    """Scan newly appended log bytes for stage, skipped-stage, substage, and live detail updates."""
    changed = False
    try:
        with log_path.open("rb") as fh:
            fh.seek(scan_pos)
            chunk = fh.read(32768)
            if not chunk:
                return scan_pos, False
            scan_pos += len(chunk)
    except OSError:
        return scan_pos, False

    text = chunk.decode("utf-8", errors="replace")
    completed_stages: list[str] = progress["completed_stages"]
    skipped_stages: list[str] = progress["skipped_stages"]
    completed_substages: list[str] = progress["completed_substages"]

    def _enter_substage(sub_id: str, detail: str | None) -> None:
        nonlocal changed
        prev = progress.get("current_substage")
        if prev and prev != sub_id and prev not in completed_substages:
            completed_substages.append(prev)
            changed = True
        if prev != sub_id:
            progress["current_substage"] = sub_id
            changed = True
        if detail and detail != progress.get("substage_detail"):
            progress["substage_detail"] = detail[:160]
            changed = True

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        skip_m = _SKIP_STAGE_RE.search(line)
        if skip_m:
            skipped = skip_m.group(1).lower()
            if skipped in stages and skipped not in skipped_stages:
                skipped_stages.append(skipped)
                changed = True
            continue

        stage_m = _STAGE_LINE_RE.search(line)
        if stage_m:
            found = stage_m.group(1).lower()
            if found in stages and found != progress.get("current_stage"):
                prev_stage = progress.get("current_stage")
                if prev_stage and prev_stage not in completed_stages and prev_stage not in skipped_stages:
                    completed_stages.append(prev_stage)
                prev_sub = progress.get("current_substage")
                if prev_sub and prev_sub not in completed_substages:
                    completed_substages.append(prev_sub)
                progress["current_stage"] = found
                progress["current_substage"] = None
                progress["substage_detail"] = None
                changed = True
            continue

        sub_m = _SUBSTAGE_LINE_RE.search(line)
        if sub_m:
            sub_id = sub_m.group(1).lower()
            detail = sub_m.group(2).strip() if sub_m.group(2) else None
            _enter_substage(sub_id, detail)
            continue

        if progress.get("current_stage") == "colab":
            matched_colab = False
            for pat, sub_id in _COLAB_SUBSTAGE_PATTERNS:
                if pat.search(line):
                    _enter_substage(sub_id, line)
                    matched_colab = True
                    break
            if matched_colab:
                continue

        if _LIVE_DETAIL_RE.match(line) and line != progress.get("substage_detail"):
            progress["substage_detail"] = line[:160]
            changed = True

    return scan_pos, changed


def _extract_summary_tail(log_path: Path, max_lines: int = 8) -> str | None:
    try:
        lines = [ln for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    except OSError:
        return None
    if not lines:
        return None
    return redact_log_text("\n".join(lines[-max_lines:]))


def _sort_ddmmyy(items: list[str]) -> list[str]:
    def _key(val: str) -> tuple[int, int, int]:
        return (int(val[4:6]), int(val[2:4]), int(val[0:2]))
    return sorted(items, key=_key)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
