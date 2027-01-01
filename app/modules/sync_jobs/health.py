"""Per-station Recording/Transcription/Schedule health computation and OCI watcher SSH probe."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import json
import logging
import math
from pathlib import Path
import re
import subprocess
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.timezone import format_ist_timestamp, now_ist

from .models import SyncJobsConfig

_LOG = logging.getLogger(__name__)
_IST = timezone(timedelta(hours=5, minutes=30))
_DAY_DIR_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})(?:_[A-Za-z]+)?$")
_AUDIO_SUFFIXES = frozenset({".m4a", ".mp3", ".ogg", ".wav", ".aac", ".opus"})
_CLEAN_TX_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})_combined_clean_kannada\.txt$")
_CORRUPT_MIN_BYTES = 100 * 1024  # 100 KB minimum for a valid 15-min broadcast chunk
_COLAB_BATCH_SUMMARY_RE = re.compile(
    r"Status:\s*Batch\s+(\d+)/(\d+)\s*\|\s*Batches:\s*(\d+)/(\d+)", re.IGNORECASE
)
_COLAB_HEARTBEAT_RE = re.compile(
    r"\[HEARTBT\s*\]\s*(\d+)/(\d+).*?\|\s*([\d,]+)/([\d,]+)\s*tok\s*\(([\d.]+)\s*tok/s",
    re.IGNORECASE,
)
_LEADING_ISO_TIMESTAMP_RE = re.compile(r"^(?P<timestamp>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?)")


def _format_oci_activity_line(line: str) -> str:
    """Render retained OCI activity timestamps in IST while preserving the log text."""
    match = _LEADING_ISO_TIMESTAMP_RE.match(line)
    if match is None:
        return line
    try:
        timestamp = format_ist_timestamp(match.group("timestamp"))
    except ValueError:
        return line
    return f"{timestamp}{line[match.end():]}"


def _parse_ddmmyy_date(name: str) -> date | None:
    m = _DAY_DIR_RE.fullmatch(name.strip())
    if not m:
        return None
    try:
        return date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1)))
    except ValueError:
        return None


def _parse_colab_elapsed_seconds(value: str) -> float | None:
    """Parse compact durations such as `14m16s` from the OCI progress table."""
    match = re.fullmatch(r"\s*(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:(\d+)s)?\s*", value, re.IGNORECASE)
    if not match or not any(match.groups()):
        return None
    hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return float(hours * 3600 + minutes * 60 + seconds)


def _parse_colab_live_eta(progress_text: str | None, activity: list[str]) -> dict[str, Any] | None:
    """Estimate OCI Colab time from finished-file durations and the active token rate."""
    if not progress_text:
        return None

    header = progress_text.splitlines()[0] if progress_text.splitlines() else ""
    header_match = _COLAB_BATCH_SUMMARY_RE.search(header)
    batch = int(header_match.group(1)) if header_match else None
    batch_total = int(header_match.group(2)) if header_match else None
    batches_done = int(header_match.group(3)) if header_match else None
    batches_total = int(header_match.group(4)) if header_match else None
    gpu_match = re.search(r"Colab GPU:\s*([^|]+)", header, re.IGNORECASE)

    completed_files = 0
    completed_seconds = 0.0
    active_rows: list[tuple[int, float, str, str]] = []
    pending_files = 0
    active_files = 0
    observed_files = 0
    for raw_line in progress_text.splitlines():
        columns = [part.strip() for part in raw_line.strip().strip("|").split("|")]
        if len(columns) < 6 or columns[0].lower() in {"station", "--------------+"}:
            continue
        station, raw_wavs, stage, _detail, elapsed_text, status = columns[:6]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", station):
            continue
        try:
            wavs = max(0, int(raw_wavs))
        except ValueError:
            continue
        if wavs <= 0:
            continue
        observed_files += wavs
        elapsed = _parse_colab_elapsed_seconds(elapsed_text)
        normalized_status = status.lower()
        if normalized_status in {"ok", "done", "complete", "completed"} and elapsed is not None:
            completed_files += wavs
            completed_seconds += elapsed
        elif normalized_status in {"running", "active"}:
            active_files += wavs
            active_rows.append((wavs, elapsed or 0.0, station, stage))
        elif normalized_status in {"pending", "queued"}:
            pending_files += wavs

    heartbeat: re.Match[str] | None = None
    for line in reversed(activity):
        heartbeat = _COLAB_HEARTBEAT_RE.search(line)
        if heartbeat:
            break
    tokens_done = tokens_total = None
    token_rate = None
    current_batch_eta: int | None = None
    if heartbeat:
        tokens_done = int(heartbeat.group(3).replace(",", ""))
        tokens_total = int(heartbeat.group(4).replace(",", ""))
        token_rate = float(heartbeat.group(5))
        if token_rate > 0 and tokens_total > tokens_done:
            current_batch_eta = math.ceil((tokens_total - tokens_done) / token_rate)

    avg_seconds_per_file = completed_seconds / completed_files if completed_files else None
    remaining_seconds: int | None = None
    if avg_seconds_per_file is not None:
        pending_eta = avg_seconds_per_file * pending_files
        active_eta = sum(max(0.0, avg_seconds_per_file * wavs - elapsed) for wavs, elapsed, _station, _stage in active_rows)
        if current_batch_eta is not None and active_rows:
            active_eta = max(active_eta, float(current_batch_eta))
        remaining_seconds = int(round(pending_eta + active_eta))

    current_station = active_rows[-1][2] if active_rows else None
    current_stage = active_rows[-1][3] if active_rows else None
    batch_percent = round(100 * batches_done / batches_total) if batches_done is not None and batches_total else None
    return {
        "gpu": gpu_match.group(1).strip() if gpu_match else None,
        "active_station": current_station,
        "stage": current_stage,
        "batch": batch,
        "batch_total": batch_total,
        "batches_done": batches_done,
        "batches_total": batches_total,
        "progress_pct": batch_percent,
        "completed_files": completed_files,
        "active_files": active_files,
        "pending_files": pending_files,
        "observed_files": observed_files,
        "sample_files": completed_files,
        "current_batch_tokens_done": tokens_done,
        "current_batch_tokens_total": tokens_total,
        "current_batch_tokens_per_second": token_rate,
        "current_batch_eta_seconds": current_batch_eta,
        "remaining_seconds": remaining_seconds,
    }


def discover_archive_day_dirs(archive_dir: Path) -> list[tuple[date, str, Path]]:
    """Discover all `(date, ddmmyy, path)` archive day directories across `WeekNN/DDMMYY_Weekday` and flat layouts."""
    if not archive_dir.is_dir():
        return []
    found: dict[date, tuple[str, Path]] = {}
    try:
        for entry in archive_dir.iterdir():
            if not entry.is_dir():
                continue
            parsed = _parse_ddmmyy_date(entry.name)
            if parsed is not None:
                found[parsed] = (parsed.strftime("%d%m%y"), entry)
                continue
            if entry.name.lower().startswith("week"):
                try:
                    for sub in entry.iterdir():
                        if not sub.is_dir():
                            continue
                        sub_date = _parse_ddmmyy_date(sub.name)
                        if sub_date is not None:
                            found[sub_date] = (sub_date.strftime("%d%m%y"), sub)
                except OSError:
                    continue
    except OSError:
        return []
    return [(d, found[d][0], found[d][1]) for d in sorted(found.keys())]


def _expected_today_chunks_ist(now_ist: datetime) -> int:
    """Expected 15-min chunks recorded today between 06:00 and 23:00 IST (allowing 20m pull lag)."""
    start = now_ist.replace(hour=6, minute=0, second=0, microsecond=0)
    end = now_ist.replace(hour=23, minute=0, second=0, microsecond=0)
    effective = min(now_ist - timedelta(minutes=20), end)
    if effective <= start:
        return 0
    return max(0, int((effective - start).total_seconds() // 900))


def collect_station_health(
    *,
    station_ids: list[str],
    archive_dir: Path,
    transcripts_dir: Path | None,
    web_dir: Path,
    pipeline_config_path: Path | None,
    day_dirs: list[tuple[date, str, Path]],
    now_utc: datetime | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Compute per-station Recording, Transcription, and Schedule health rows + actionable alerts."""
    now = now_utc or datetime.now(timezone.utc)
    now_ist = now.astimezone(_IST)
    today_ist = now_ist.date()
    in_broadcast_hours = 7 <= now_ist.hour <= 23
    expected_today = _expected_today_chunks_ist(now_ist)

    # Determine which stations have configured bulletin windows.
    bulletin_stations: set[str] = set()
    if pipeline_config_path is not None and pipeline_config_path.is_file():
        raw_pipe = load_yaml_mapping(pipeline_config_path)
        bw = raw_pipe.get("bulletin_windows")
        if isinstance(bw, dict):
            for st_id, specs in bw.items():
                if isinstance(specs, list) and len(specs) > 0:
                    bulletin_stations.add(str(st_id))

    # Index recent 7 archive day dirs for fast per-station scan.
    recent_days = day_dirs[-7:]
    today_entry = next(((d, ddmm, p) for d, ddmm, p in recent_days if d == today_ist), None)
    data_dir = web_dir / "data"

    rows: list[dict[str, Any]] = []
    alerts: list[dict[str, Any]] = []

    for st_id in station_ids:
        # 1. Recording health (scan recent days in reverse for latest chunk + today counts)
        last_mtime: float | None = None
        today_chunks = 0
        corrupt_today = 0
        recorded_recent_dates: list[date] = []

        for d, _ddmm, day_path in reversed(recent_days):
            st_dir = day_path / st_id
            if not st_dir.is_dir():
                continue
            try:
                audio_files = [
                    f for f in st_dir.iterdir() if f.is_file() and f.suffix.lower() in _AUDIO_SUFFIXES
                ]
            except OSError:
                audio_files = []
            if not audio_files:
                continue
            recorded_recent_dates.append(d)
            for af in audio_files:
                try:
                    st_stat = af.stat()
                except OSError:
                    continue
                if last_mtime is None or st_stat.st_mtime > last_mtime:
                    last_mtime = st_stat.st_mtime
                if today_entry is not None and d == today_ist:
                    today_chunks += 1
                    if st_stat.st_size < _CORRUPT_MIN_BYTES:
                        corrupt_today += 1

        last_chunk_at: str | None = None
        last_chunk_age_min: int | None = None
        if last_mtime is not None:
            last_dt = datetime.fromtimestamp(last_mtime, tz=timezone.utc)
            last_chunk_at = last_dt.isoformat()
            last_chunk_age_min = max(0, int((now - last_dt).total_seconds() // 60))

        if last_chunk_age_min is None:
            rec_status = "error"
        elif corrupt_today > 0 or (in_broadcast_hours and last_chunk_age_min > 360):
            rec_status = "error"
        elif in_broadcast_hours and last_chunk_age_min > 120:
            rec_status = "warn"
        else:
            rec_status = "ok"

        # 2. Transcription health
        has_bulletins = (st_id in bulletin_stations) if bulletin_stations else True
        latest_tx_date: str | None = None
        tx_dates: set[date] = set()
        if transcripts_dir is not None and (transcripts_dir / st_id).is_dir():
            try:
                for tf in (transcripts_dir / st_id).iterdir():
                    m = _CLEAN_TX_RE.fullmatch(tf.name)
                    if m and tf.is_file():
                        try:
                            tx_dates.add(date(2000 + int(m.group(3)), int(m.group(2)), int(m.group(1))))
                        except ValueError:
                            pass
            except OSError:
                pass
        if tx_dates:
            latest_tx_date = max(tx_dates).isoformat()

        untranscribed_days = 0
        if has_bulletins:
            # Exclude today before 08:00 IST from untranscribed backlog warnings.
            cutoff_date = today_ist if now_ist.hour >= 8 else (today_ist - timedelta(days=1))
            untranscribed_days = sum(1 for d in recorded_recent_dates if d <= cutoff_date and d not in tx_dates)
            tx_status = "ok" if untranscribed_days == 0 else ("warn" if untranscribed_days <= 2 else "error")
        else:
            tx_status = "na"

        # 3. Schedule health
        latest_sched_date: str | None = None
        latest_day_slots = 0
        playable_coverage_pct: int | None = None
        placeholder_slots = 0
        placeholder_details: list[tuple[str, int]] = []
        sched_file = data_dir / f"{st_id}.json"
        if sched_file.is_file():
            try:
                payload = json.loads(sched_file.read_text(encoding="utf-8"))
                days_map = payload.get("days") if isinstance(payload, dict) else None
                if isinstance(days_map, dict) and days_map:
                    sorted_dates = sorted(days_map.keys())
                    latest_sched_date = sorted_dates[-1]
                    day_obj = days_map[latest_sched_date]
                    slots = day_obj.get("slots", []) if isinstance(day_obj, dict) else (day_obj if isinstance(day_obj, list) else [])
                    if isinstance(slots, list):
                        latest_day_slots = len(slots)
                        playable = 0
                        for sl in slots:
                            if not isinstance(sl, dict):
                                continue
                            recs = sl.get("archive_files") or sl.get("audio_files") or sl.get("recordings") or []
                            if isinstance(recs, list) and len(recs) > 0:
                                playable += 1
                            prog = sl.get("program")
                            en_title = (
                                str(prog.get("en", "")) if isinstance(prog, dict) else str(sl.get("program_en") or prog or "")
                            )
                            if sl.get("unscheduled") or en_title.strip().startswith("Broadcast ("):
                                placeholder_slots += 1
                                slot_time = str(sl.get("time") or "").strip() or "time unknown"
                                archived_files = len(recs) if isinstance(recs, list) else 0
                                placeholder_details.append((slot_time, archived_files))
                        playable_coverage_pct = (
                            round((playable / latest_day_slots) * 100) if latest_day_slots > 0 else 0
                        )
            except (OSError, ValueError):
                pass

        if not has_bulletins:
            sched_status = "ok" if latest_day_slots >= 0 else "warn"
        elif latest_day_slots == 0 or placeholder_slots > 0:
            sched_status = "error" if latest_day_slots == 0 else "warn"
        else:
            sched_status = "ok"

        rows.append({
            "station_id": st_id,
            "has_bulletins": has_bulletins,
            "recording": {
                "last_chunk_at": last_chunk_at,
                "last_chunk_age_min": last_chunk_age_min,
                "today_chunks": today_chunks,
                "expected_today_chunks": expected_today,
                "corrupt_chunks_today": corrupt_today,
                "status": rec_status,
            },
            "transcription": {
                "latest_date": latest_tx_date,
                "untranscribed_days": untranscribed_days,
                "status": tx_status,
            },
            "schedule": {
                "latest_date": latest_sched_date,
                "latest_day_slots": latest_day_slots,
                "playable_coverage_pct": playable_coverage_pct,
                "placeholder_slots": placeholder_slots,
                "status": sched_status,
            },
        })

        if corrupt_today > 0:
            alerts.append({
                "level": "error",
                "severity": "major_error",
                "station_id": st_id,
                "category": "recording",
                "message": f"{st_id}: {corrupt_today} tiny/corrupt audio chunk(s) (<100 KB) today",
            })
        elif in_broadcast_hours and last_chunk_age_min is not None and last_chunk_age_min > 180:
            hrs = round(last_chunk_age_min / 60.0, 1)
            alerts.append({
                "level": "warn",
                "severity": "major_warning",
                "station_id": st_id,
                "category": "recording",
                "message": f"{st_id}: no new local audio chunk for {hrs}h",
            })
        if has_bulletins and untranscribed_days >= 3:
            alerts.append({
                "level": "warn",
                "severity": "major_warning",
                "station_id": st_id,
                "category": "transcription",
                "message": f"{st_id}: {untranscribed_days} recent recorded day(s) awaiting transcription",
            })
        if has_bulletins and placeholder_slots > 0:
            slot_word = "slot has" if placeholder_slots == 1 else "slots have"
            slot_details = ", ".join(
                f"{slot_time} ({file_count} archived file{'s' if file_count != 1 else ''})"
                if file_count
                else slot_time
                for slot_time, file_count in placeholder_details
            )
            alerts.append({
                "level": "warn",
                "severity": "minor_warning",
                "station_id": st_id,
                "category": "schedule",
                "message": (
                    f"{st_id}: {placeholder_slots} schedule {slot_word} no matching program entry "
                    f"on {latest_sched_date}: {slot_details}. If audio exists, it remains available "
                    "under the generic Recorded Broadcast label."
                ),
            })

    return rows, alerts


_STATIONS_YAML_PATH = Path(__file__).resolve().parents[3] / "config" / "stations.yaml"
_CAPTURE_STALLED_AGE_SEC = 120
_FFMPEG_ARCHIVE_RE = re.compile(r"(?:fm_archive/[^/\s]+/([^/\s]+)/|station=([A-Za-z0-9_-]+))")


def _load_capture_station_aliases() -> dict[str, str]:
    raw_stations = load_yaml_mapping(_STATIONS_YAML_PATH).get("stations")
    aliases: dict[str, str] = {}
    if isinstance(raw_stations, dict):
        for st_id, meta in raw_stations.items():
            if not isinstance(st_id, str) or not isinstance(meta, dict):
                continue
            raw_list = meta.get("archive_aliases")
            if isinstance(raw_list, list):
                for alias in raw_list:
                    clean = str(alias or "").strip()
                    if clean:
                        aliases[clean] = st_id
    return aliases


def _normalize_capture_station(raw: str) -> str:
    clean = raw.strip()
    return _load_capture_station_aliases().get(clean, clean)


class SshOciStatusProvider:
    """Probes OCI for watcher, live capture, disk, WAV queue, Colab, and safe runtime configuration."""

    def fetch_oci_status(self, config: SyncJobsConfig) -> dict[str, Any]:
        host = config.ssh_host or "colorcode-vm"
        remote_script = (
            "project_dir=$(systemctl show -p WorkingDirectory --value taranga-oci-watcher.service 2>/dev/null); "
            "pending_dir=$(\"$project_dir/.venv/bin/python\" -c 'import yaml,sys; "
            "from pathlib import Path; "
            "p=Path(sys.argv[1])/\"config/pipeline.yaml\"; "
            "d=yaml.safe_load(p.read_text(encoding=\"utf-8\")) or {}; "
            "print(d.get(\"remote_pull\", {}).get(\"remote_pending_wavs_dir\", \"\"))' \"$project_dir\"); "
            "echo '__NOW__'; date +%s; "
            "echo '__WATCHER__'; systemctl is-active taranga-oci-watcher.service 2>/dev/null || true; "
            "echo '__SHRAVANA__'; "
            "printf 'shravana=%s\\n' \"$(systemctl is-active shravana@opc.service 2>/dev/null || echo unknown)\"; "
            "printf 'chromium=%s\\n' \"$(systemctl is-active shravana-chromium@opc.service 2>/dev/null || echo unknown)\"; "
            "echo '__FFMPEG__'; "
            "for pid in $(pgrep -x ffmpeg 2>/dev/null); do "
            "cmd=$(tr '\\000' ' ' < /proc/$pid/cmdline 2>/dev/null) || continue; "
            "if [[ \"$cmd\" =~ fm_archive/[^/[:space:]]+/([^/[:space:]]+)/ ]]; then "
            "station=\"${BASH_REMATCH[1]}\"; elapsed=$(ps -p \"$pid\" -o etimes= 2>/dev/null | tr -d ' '); "
            "printf '%s %s ffmpeg station=%s\\n' \"$pid\" \"$elapsed\" \"$station\"; fi; done; "
            "echo '__CAPTURE_FILES__'; "
            "latest_day=$(ls -1d /data/hdd/code/scraper/fm_archive/[0-9][0-9][0-9][0-9][0-9][0-9] 2>/dev/null "
            "| awk -F/ '{b=$NF; printf \"%s%s%s %s\\n\", substr(b,5,2), substr(b,3,2), substr(b,1,2), $0}' "
            "| sort -rn | head -n 1 | cut -d' ' -f2-); "
            "if [ -n \"$latest_day\" ]; then "
            "  for stdir in \"$latest_day\"/*; do "
            "    [ -d \"$stdir\" ] || continue; "
            "    st=$(basename \"$stdir\"); "
            "    line=$(find \"$stdir\" -maxdepth 1 -type f -name '*.m4a' -printf '%T@|%s|%f\\n' 2>/dev/null | sort -rn | head -n 1); "
            "    if [ -n \"$line\" ]; then echo \"$st|$line\"; else echo \"$st|||\"; fi; "
            "  done; "
            "fi; "
            "echo '__DISK__'; df -BG --output=size,avail,pcent /data/hdd 2>/dev/null | tail -n 1 || true; "
            "echo '__WAVS__'; find \"$pending_dir\" -name '*.wav' 2>/dev/null "
            "| awk -F/ '{st=$(NF-1); c[st]++} END {for (s in c) print s \"=\" c[s]}' | sort; "
            "echo '__WAV_DATES__'; find \"$pending_dir\" -type f -name '*.wav' -printf '%f\\n' 2>/dev/null "
            "| awk 'substr($0,7,1)==\"_\" && substr($0,1,6) ~ /^[0-9][0-9][0-9][0-9][0-9][0-9]$/ {d=substr($0,1,6); c[d]++} END {for (d in c) print d \"=\" c[d]}' | sort; "
            "echo '__PROGRESS__'; cat \"$project_dir/logs/colab_progress.txt\" 2>/dev/null || true"
            "\n"
            "echo '__SESSION__'; "
            "python3 -c 'import json,os,sys; p=os.path.join(sys.argv[1], \"logs/colab_lease.json\"); "
            "d=json.load(open(p)) if os.path.isfile(p) else {}; "
            "print(json.dumps({k:d[k] for k in (\"session_name\",\"started_at\",\"last_activity_at\",\"max_runtime_sec\") if k in d}))' \"$project_dir\"; "
            "echo '__OCI_RUNS__'; python3 -c 'import json,pathlib,sys\n"
            "root=pathlib.Path(sys.argv[1])/\"logs/oci_runs\"\n"
            "files=sorted(root.glob(\"oci_run_*.jsonl\"), key=lambda p: p.stat().st_mtime, reverse=True)[:12] if root.is_dir() else []\n"
            "def select_events(events):\n"
            " head=[e for e in events if isinstance(e,dict) and (e.get(\"event\")==\"started\" or (e.get(\"event\")==\"log\" and \"starting Colab drain for \" in e.get(\"line\",\"\")))]\n"
            " return head + [e for e in events[-100:] if e not in head]\n"
            "rows=[select_events([json.loads(line) for line in p.read_text(encoding=\"utf-8\").splitlines() if line.strip()]) for p in files]\n"
            "print(json.dumps(rows))' \"$project_dir\"; "
            "echo '__QUEUE__'; find \"$pending_dir\" -type f -name '*.wav' -printf '%P\\n' 2>/dev/null | sort | head -n 30; "
            "echo '__CONFIG__'; TARANGA_PROJECT_DIR=\"$project_dir\" \"$project_dir/.venv/bin/python\" - <<'PY'\n"
            "import json, yaml\n"
            "import os\n"
            "from pathlib import Path\n"
            "root = Path(os.environ['TARANGA_PROJECT_DIR']) / 'config'\n"
            "def read(name):\n"
            "    with (root / name).open(encoding='utf-8') as fh: return yaml.safe_load(fh) or {}\n"
            "pipe, oci, sync = read('pipeline.yaml'), read('oci.yaml'), read('sync_jobs.yaml')\n"
            "watcher = pipe.get('watcher', {})\n"
            "colab = oci.get('colab', {})\n"
            "today = sync.get('today_live_sync', {})\n"
            "print(json.dumps({'watcher': {k: watcher.get(k) for k in ('debounce_sec','retry_interval_sec','reconcile_interval_sec','reconcile_grace_min')}, 'pending_wavs_dir': pipe.get('remote_pull', {}).get('remote_pending_wavs_dir'), 'colab': {k: colab.get(k) for k in ('default_gpu','max_batch_wavs','batch_days','max_session_runtime_sec')}, 'today_live_sync': {k: today.get(k) for k in ('cadence','interval_minutes','window_start_hhmm','window_end_hhmm','stages')}}))\n"
            "PY\n"
            "echo '__ACTIVITY__'; "
            "TZ=Asia/Kolkata journalctl -u taranga-oci-watcher.service --since '-3 hours' --no-pager -o short-iso 2>/dev/null "
            "| grep -E '\\[colab\\].*Batch [0-9]+/[0-9]+' | tail -n 1; "
            "TZ=Asia/Kolkata journalctl -u taranga-oci-watcher.service --since '-3 hours' --no-pager -o short-iso 2>/dev/null "
            "| grep -E '\\[watch\\]|\\[colab\\].*uploading WAV|\\[(INFO|DEBG)\\].*(Stage [1-4]|stage[1-4]-|done-|S[1-4]/|BATCH->|HEARTBT)' "
            "| tail -n 24"
        )
        ssh_config = Path.home() / ".ssh" / "config"
        cmd = ["ssh"]
        if ssh_config.is_file():
            cmd.extend(["-F", str(ssh_config)])
        cmd.extend([
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=10",
            host,
            remote_script,
        ])
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=15)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"available": False, "ssh_host": host, "error": f"OCI SSH probe failed: {exc}"}

        if proc.returncode != 0:
            err = (proc.stderr or "").strip() or f"exit {proc.returncode}"
            return {"available": False, "ssh_host": host, "error": f"OCI unreachable ({err[:160]})"}

        return _parse_oci_probe_output(host, proc.stdout)


def _parse_oci_probe_output(host: str, stdout: str) -> dict[str, Any]:
    sections: dict[str, list[str]] = {
        "NOW": [],
        "WATCHER": [],
        "SHRAVANA": [],
        "FFMPEG": [],
        "CAPTURE_FILES": [],
        "DISK": [],
        "WAVS": [],
        "WAV_DATES": [],
        "PROGRESS": [],
        "SESSION": [],
        "OCI_RUNS": [],
        "QUEUE": [],
        "CONFIG": [],
        "ACTIVITY": [],
    }
    cur: str | None = None
    for raw_line in stdout.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("__") and stripped.endswith("__"):
            key = stripped.strip("_")
            if key in sections:
                cur = key
                continue
        if cur is not None:
            sections[cur].append(raw_line)

    now_epoch: float = datetime.now(timezone.utc).timestamp()
    now_line = next((ln.strip() for ln in sections["NOW"] if ln.strip()), "")
    if now_line:
        try:
            now_epoch = float(now_line)
        except ValueError:
            pass

    watcher_state = next((ln.strip() for ln in sections["WATCHER"] if ln.strip()), "unknown")

    shravana_state = "unknown"
    chromium_state = "unknown"
    for ln in sections["SHRAVANA"]:
        if "=" in ln:
            k, v = ln.strip().split("=", 1)
            if k == "shravana":
                shravana_state = v.strip() or "unknown"
            elif k == "chromium":
                chromium_state = v.strip() or "unknown"

    active_workers: dict[str, dict[str, int]] = {}
    for ln in sections["FFMPEG"]:
        stripped = ln.strip()
        if not stripped:
            continue
        parts = stripped.split(None, 2)
        if len(parts) < 3:
            continue
        match = _FFMPEG_ARCHIVE_RE.search(parts[2])
        if not match:
            continue
        st_id = _normalize_capture_station(match.group(1) or match.group(2))
        try:
            pid = int(parts[0])
            uptime = max(0, int(parts[1]))
        except ValueError:
            continue
        prev = active_workers.get(st_id)
        if prev is None or uptime >= prev["uptime_seconds"]:
            active_workers[st_id] = {"pid": pid, "uptime_seconds": uptime}

    latest_files: dict[str, dict[str, Any]] = {}
    for ln in sections["CAPTURE_FILES"]:
        stripped = ln.strip()
        if "|" not in stripped:
            continue
        parts = stripped.split("|")
        if len(parts) < 4:
            continue
        st_id = _normalize_capture_station(parts[0])
        mtime_raw, size_raw, fname = parts[1].strip(), parts[2].strip(), parts[3].strip()
        age_sec: int | None = None
        size_bytes: int | None = None
        if mtime_raw:
            try:
                age_sec = max(0, int(round(now_epoch - float(mtime_raw))))
            except ValueError:
                pass
        if size_raw:
            try:
                size_bytes = max(0, int(size_raw))
            except ValueError:
                pass
        candidate = {
            "latest_file": fname or None,
            "latest_size_bytes": size_bytes,
            "age_seconds": age_sec,
        }
        prev_file = latest_files.get(st_id)
        if prev_file is None:
            latest_files[st_id] = candidate
        else:
            prev_age = prev_file.get("age_seconds")
            if age_sec is not None and (prev_age is None or age_sec < prev_age):
                latest_files[st_id] = candidate

    all_station_ids = sorted(set(active_workers.keys()) | set(latest_files.keys()))
    capture_stations: list[dict[str, Any]] = []
    capturing_count = 0
    stalled_count = 0
    offline_count = 0

    for st_id in all_station_ids:
        worker = active_workers.get(st_id)
        finfo = latest_files.get(st_id) or {}
        age_sec = finfo.get("age_seconds")
        if worker is None:
            status = "offline"
            offline_count += 1
        elif worker["uptime_seconds"] > _CAPTURE_STALLED_AGE_SEC and (
            age_sec is None or age_sec > _CAPTURE_STALLED_AGE_SEC
        ):
            status = "stalled"
            stalled_count += 1
        else:
            status = "capturing"
            capturing_count += 1

        capture_stations.append(
            {
                "station_id": st_id,
                "status": status,
                "pid": worker["pid"] if worker else None,
                "uptime_seconds": worker["uptime_seconds"] if worker else None,
                "latest_file": finfo.get("latest_file"),
                "latest_size_bytes": finfo.get("latest_size_bytes"),
                "age_seconds": age_sec,
            }
        )

    status_rank = {"offline": 0, "stalled": 1, "capturing": 2}
    capture_stations.sort(key=lambda item: (status_rank.get(item["status"], 3), item["station_id"]))

    disk_total_gb: float | None = None
    disk_free_gb: float | None = None
    disk_used_pct: float | None = None
    disk_line = next((ln.strip() for ln in sections["DISK"] if ln.strip()), "")
    parts = disk_line.split()
    if len(parts) >= 3:
        try:
            disk_total_gb = float(parts[0].rstrip("G"))
            disk_free_gb = float(parts[1].rstrip("G"))
            disk_used_pct = float(parts[2].rstrip("%"))
        except ValueError:
            pass

    by_station: list[dict[str, Any]] = []
    total_wavs = 0
    wavs_by_date: list[dict[str, Any]] = []
    for ln in sections["WAV_DATES"]:
        if "=" not in ln:
            continue
        day_key, count_str = ln.strip().split("=", 1)
        try:
            wav_count = int(count_str)
            day_value = datetime.strptime(day_key, "%d%m%y").date().isoformat()
        except ValueError:
            continue
        wavs_by_date.append({"date": day_value, "count": wav_count})

    for ln in sections["WAVS"]:
        if "=" in ln:
            st, cnt_str = ln.strip().split("=", 1)
            try:
                cnt = int(cnt_str)
            except ValueError:
                continue
            by_station.append({"station": st, "count": cnt})
            total_wavs += cnt

    progress_text = "\n".join(sections["PROGRESS"]).strip() or None
    colab_activity = [
        _format_oci_activity_line(line.strip())
        for line in sections["ACTIVITY"]
        if line.strip()
    ][-26:]
    oci_runs: list[dict[str, Any]] = []
    run_text = "\n".join(sections["OCI_RUNS"]).strip()
    if run_text:
        try:
            raw_runs = json.loads(run_text)
            used_run_ids: set[int] = set()
            for events in raw_runs if isinstance(raw_runs, list) else []:
                if not isinstance(events, list) or not events:
                    continue
                first = next((event for event in events if isinstance(event, dict) and event.get("event") == "started"), {})
                last = next((event for event in reversed(events) if isinstance(event, dict) and event.get("event") == "finished"), {})
                if first.get("id") is not None:
                    raw_id = int(first["id"])
                    run_id = raw_id if 1001 <= raw_id <= 1999 else 1000 + (raw_id // 100) % 999 + 1
                    while run_id in used_run_ids:
                        run_id = 1000 + (run_id - 1000) % 999 + 1
                    used_run_ids.add(run_id)
                    lines: list[str] = []
                    start_line = ""
                    for event in events:
                        if not isinstance(event, dict) or event.get("event") != "log":
                            continue
                        line = str(event.get("line") or "")
                        if "starting Colab drain for " in line:
                            start_line = line
                        if raw_id != run_id:
                            line = line.replace(f"#{raw_id}", f"#{run_id}")
                        timestamp_value = event.get("at") or first.get("started_at")
                        try:
                            timestamp = format_ist_timestamp(str(timestamp_value)) if timestamp_value else "time unavailable"
                        except ValueError:
                            timestamp = "time unavailable"
                        lines.append(f"[{timestamp}] {line}")
                    workload = re.search(r"starting Colab drain for (\d+) pending WAV\(s\)(?: \+ (\d+) recombine target\(s\))?", start_line)
                    oci_runs.append({
                        "id": run_id,
                        "started_at": first.get("started_at"),
                        "finished_at": last.get("finished_at"),
                        "status": last.get("status", "running"),
                        "pending_wavs": int(workload.group(1)) if workload else None,
                        "recombine_targets": int(workload.group(2) or 0) if workload else None,
                        "logs": lines,
                    })
        except (ValueError, TypeError):
            _LOG.warning("Ignoring invalid OCI run JSONL probe output")
    colab_live = _parse_colab_live_eta(progress_text, colab_activity)
    session: dict[str, Any] | None = None
    session_text = "\n".join(sections["SESSION"]).strip()
    if session_text:
        try:
            candidate = json.loads(session_text)
            if isinstance(candidate, dict) and candidate:
                session = candidate
        except ValueError:
            _LOG.warning("Ignoring malformed OCI Colab lease status")

    config: dict[str, Any] | None = None
    config_text = "\n".join(sections["CONFIG"]).strip()
    if config_text:
        try:
            candidate = json.loads(config_text)
            if isinstance(candidate, dict):
                config = candidate
        except ValueError:
            _LOG.warning("Ignoring malformed OCI pipeline configuration summary")

    return {
        "available": True,
        "ssh_host": host,
        "watcher_status": watcher_state,
        "watcher_active": watcher_state == "active",
        "capture": {
            "shravana_status": shravana_state,
            "shravana_active": shravana_state == "active",
            "chromium_status": chromium_state,
            "chromium_active": chromium_state == "active",
            "capturing_count": capturing_count,
            "stalled_count": stalled_count,
            "offline_count": offline_count,
            "total_stations": len(capture_stations),
            "stations": capture_stations,
        },
        "disk_total_gb": disk_total_gb,
        "disk_free_gb": disk_free_gb,
        "disk_used_pct": disk_used_pct,
        "pending_wavs": {"total": total_wavs, "by_station": by_station, "by_date": wavs_by_date},
        "pending_wav_sample": [line.strip() for line in sections["QUEUE"] if line.strip()][:30],
        "colab_progress": progress_text,
        "colab_live": colab_live,
        "colab_session": session,
        "pipeline_config": config,
        "colab_activity": colab_activity,
        "oci_runs": oci_runs,
        "checked_at": now_ist().isoformat(),
    }


def detect_service_restart_pending(
    app_dir: Path,
    process_started_at: float,
    *,
    grace_seconds: float = 1.0,
) -> dict[str, Any]:
    """Detect whether any Python backend source under `app_dir` is newer than the running process."""
    started_iso = datetime.fromtimestamp(process_started_at, tz=_IST).isoformat()
    cutoff = process_started_at + grace_seconds
    changed: list[tuple[float, str]] = []
    if app_dir.is_dir():
        try:
            for py_file in app_dir.rglob("*.py"):
                if "__pycache__" in py_file.parts:
                    continue
                try:
                    mtime = py_file.stat().st_mtime
                except OSError:
                    continue
                if mtime > cutoff:
                    try:
                        rel = str(py_file.relative_to(app_dir.parent))
                    except ValueError:
                        rel = str(py_file)
                    changed.append((mtime, rel))
        except OSError:
            pass

    changed.sort(key=lambda item: item[0], reverse=True)
    return {
        "pending": len(changed) > 0,
        "started_at": started_iso,
        "changed_count": len(changed),
        "changed_files": [rel for _, rel in changed[:5]],
    }


class SystemdUserServiceRestarter:
    """Restarts the local systemd user unit (`taranga.service`) cleanly after a 1-second delay."""

    def __init__(self, unit_name: str = "taranga.service") -> None:
        self._unit_name = unit_name

    def restart_service(self) -> dict[str, Any]:
        try:
            check = subprocess.run(
                ["systemctl", "--user", "is-active", self._unit_name],
                capture_output=True,
                text=True,
                check=False,
                timeout=5,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"restarting": False, "supported": False, "error": f"systemctl unavailable: {exc}"}

        if check.returncode != 0 or check.stdout.strip() != "active":
            return {
                "restarting": False,
                "supported": False,
                "error": f"{self._unit_name} is not active under systemd --user (restart manually).",
            }

        # Use systemd-run when available so the restart command escapes the service cgroup cleanly;
        # fall back to a detached shell delay.
        try:
            subprocess.Popen(
                [
                    "systemd-run",
                    "--user",
                    "--on-active=1s",
                    "--timer-property=AccuracySec=100ms",
                    "systemctl",
                    "--user",
                    "restart",
                    self._unit_name,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        except OSError:
            subprocess.Popen(
                ["bash", "-c", f"sleep 1 && systemctl --user restart {self._unit_name}"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )

        _LOG.info("Scheduled delayed restart for %s", self._unit_name)
        return {"restarting": True, "supported": True, "unit": self._unit_name}
