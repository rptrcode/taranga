"""Audio quality cleanup (#44), :00-aligned 1-hour combining (Option A), and ID3/MP4 tagging (#47)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
import json
import logging
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from typing import Any, Callable, Protocol
from zoneinfo import ZoneInfo

from app.core.config import load_yaml_mapping

_LOG = logging.getLogger(__name__)
_IST_TZ = ZoneInfo("Asia/Kolkata")
_DATE_DIR_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})(?:_[A-Za-z]+)?$")
_CHUNK_FILE_RE = re.compile(r"^(\d{2})(\d{2})_(\d{6})(?:_(\d{2,3})m)?(\.(?:mp3|m4a))$", re.IGNORECASE)
_MEAN_VOLUME_RE = re.compile(r"mean_volume:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*dB", re.IGNORECASE)
_TAGGABLE_SUFFIXES: frozenset[str] = frozenset({".mp3", ".m4a"})
_SAFE_FILENAME_RE = re.compile(r"[^\w\-. \u0C80-\u0CFF]+")


@dataclass(frozen=True)
class AudioMaintenanceConfig:
    """Resolved live YAML configuration from `config/audio_metadata.yaml`."""

    ffmpeg_binary: str = "ffmpeg"
    ffprobe_binary: str = "ffprobe"
    timeout_seconds: int = 60
    state_path: Path = Path("web/state/audio_maintenance_state.json")
    auto_run_after_extract: bool = True

    cleanup_enabled: bool = True
    bad_file_action: str = "delete"  # "delete" | "quarantine"
    quarantine_dir: Path = Path("web/quarantine")
    min_duration_seconds: float = 10.0
    check_silence: bool = False
    silence_sample_seconds: int = 30
    silence_db_threshold: float = -60.0
    cleanup_skip_today: bool = True

    combine_enabled: bool = True
    chunk_duration_minutes: int = 15
    combine_only_past_days: bool = True
    combine_min_duration_ratio: float = 0.75

    tagging_enabled: bool = True
    default_language: str = "kn"
    album_template: str = "{station} — {date}"
    genre: str = "Radio"
    comment_tag: str = "Taranga FM Archive"
    batch_default_limit: int = 50


def load_audio_maintenance_config(config_path: Path, *, base_dir: Path | None = None) -> AudioMaintenanceConfig:
    """Load `config/audio_metadata.yaml` with safe fallbacks."""
    raw = load_yaml_mapping(config_path)
    root = (base_dir or config_path.parent.parent).resolve()

    cleanup = raw.get("cleanup") if isinstance(raw.get("cleanup"), dict) else {}
    combine = raw.get("combine") if isinstance(raw.get("combine"), dict) else {}
    tagging = raw.get("tagging") if isinstance(raw.get("tagging"), dict) else {}

    q_raw = str(cleanup.get("quarantine_dir") or "./web/quarantine").strip()
    q_path = Path(q_raw)
    if not q_path.is_absolute():
        q_path = (root / q_path).resolve()

    s_raw = str(raw.get("state_path") or "./web/state/audio_maintenance_state.json").strip()
    s_path = Path(s_raw)
    if not s_path.is_absolute():
        s_path = (root / s_path).resolve()

    action = str(cleanup.get("bad_file_action") or "delete").strip().lower()
    if action not in ("delete", "quarantine"):
        action = "delete"

    lang = str(tagging.get("default_language") or "kn").strip().lower()
    if lang not in ("kn", "en", "both"):
        lang = "kn"

    return AudioMaintenanceConfig(
        ffmpeg_binary=str(raw.get("ffmpeg_binary") or "ffmpeg").strip() or "ffmpeg",
        ffprobe_binary=str(raw.get("ffprobe_binary") or "ffprobe").strip() or "ffprobe",
        timeout_seconds=max(5, int(raw.get("timeout_seconds") or 60)),
        state_path=s_path,
        auto_run_after_extract=bool(raw.get("auto_run_after_extract", True)),
        cleanup_enabled=bool(cleanup.get("enabled", True)),
        bad_file_action=action,
        quarantine_dir=q_path,
        min_duration_seconds=max(0.0, float(cleanup.get("min_duration_seconds", 10.0))),
        check_silence=bool(cleanup.get("check_silence", False)),
        silence_sample_seconds=max(0, int(cleanup.get("silence_sample_seconds", 30))),
        silence_db_threshold=float(cleanup.get("silence_db_threshold", -60.0)),
        cleanup_skip_today=bool(cleanup.get("skip_today", True)),
        combine_enabled=bool(combine.get("enabled", True)),
        chunk_duration_minutes=max(1, int(combine.get("chunk_duration_minutes") or 15)),
        combine_only_past_days=bool(combine.get("only_past_days", True)),
        combine_min_duration_ratio=max(0.1, min(1.0, float(combine.get("min_duration_ratio", 0.75)))),
        tagging_enabled=bool(tagging.get("enabled", True)),
        default_language=lang,
        album_template=str(tagging.get("album_template") or "{station} — {date}"),
        genre=str(tagging.get("genre") or "Radio"),
        comment_tag=str(tagging.get("comment_tag") or "Taranga FM Archive"),
        batch_default_limit=max(1, min(500, int(tagging.get("batch_default_limit") or 50))),
    )


@dataclass(frozen=True)
class AudioProbeResult:
    """Result of probing an audio file via ffprobe."""

    ok: bool
    duration_sec: float = 0.0
    tags: dict[str, str] | None = None
    error: str = ""


class AudioBackendProtocol(Protocol):
    """Abstract interface isolating ffmpeg/ffprobe subprocess calls for unit tests."""

    def probe(self, path: Path) -> AudioProbeResult: ...
    def detect_mean_volume_db(self, path: Path) -> float | None: ...
    def concat_lossless(self, sources: list[Path], target: Path) -> bool: ...
    def write_tags_lossless(self, source: Path, dest: Path, tags: dict[str, str]) -> bool: ...


class FfmpegAudioBackend:
    """Concrete lossless audio backend powered by host `ffmpeg` and `ffprobe`."""

    def __init__(self, cfg: AudioMaintenanceConfig) -> None:
        self._cfg = cfg

    def probe(self, path: Path) -> AudioProbeResult:
        if not path.is_file():
            return AudioProbeResult(ok=False, error="missing")
        if path.stat().st_size == 0:
            return AudioProbeResult(ok=False, error="zero_bytes")
        cmd = [
            self._cfg.ffprobe_binary,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._cfg.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return AudioProbeResult(ok=False, error=str(exc))

        if proc.returncode != 0:
            return AudioProbeResult(ok=False, error=(proc.stderr or "ffprobe_failed").strip()[:200])

        try:
            payload = json.loads(proc.stdout or "{}")
        except ValueError:
            return AudioProbeResult(ok=False, error="invalid_ffprobe_json")

        streams = payload.get("streams") or []
        has_audio = any(isinstance(s, dict) and s.get("codec_type") == "audio" for s in streams)
        if not has_audio:
            return AudioProbeResult(ok=False, error="no_audio_stream")

        fmt = payload.get("format") if isinstance(payload.get("format"), dict) else {}
        try:
            duration = float(fmt.get("duration") or 0.0)
        except (TypeError, ValueError):
            duration = 0.0
        raw_tags = fmt.get("tags") if isinstance(fmt.get("tags"), dict) else {}
        norm_tags = {str(k).lower(): str(v) for k, v in raw_tags.items() if v is not None}
        return AudioProbeResult(ok=duration > 0.0, duration_sec=duration, tags=norm_tags)

    def detect_mean_volume_db(self, path: Path) -> float | None:
        cmd = [
            self._cfg.ffmpeg_binary,
            "-v",
            "info",
            "-i",
            str(path),
        ]
        if self._cfg.silence_sample_seconds > 0:
            cmd.extend(["-t", str(self._cfg.silence_sample_seconds)])
        cmd.extend([
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ])
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._cfg.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return None
        match = _MEAN_VOLUME_RE.search(proc.stderr or "")
        if not match:
            return None
        try:
            return float(match.group(1))
        except ValueError:
            return None

    def concat_lossless(self, sources: list[Path], target: Path) -> bool:
        if len(sources) < 2:
            return False
        target.parent.mkdir(parents=True, exist_ok=True)
        suffix = target.suffix.lower()
        with tempfile.NamedTemporaryFile(mode="w", suffix=".txt", encoding="utf-8", delete=False) as list_fh:
            list_path = Path(list_fh.name)
            for src in sources:
                escaped = str(src.resolve()).replace("'", "'\\''")
                list_fh.write(f"file '{escaped}'\n")
        tmp_out = target.parent / f".{target.stem}.combine_tmp{suffix}"
        try:
            cmd = [
                self._cfg.ffmpeg_binary,
                "-y",
                "-v",
                "error",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_path),
                "-c",
                "copy",
            ]
            if suffix == ".m4a":
                cmd.extend(["-movflags", "+faststart"])
            cmd.append(str(tmp_out))
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._cfg.timeout_seconds * 2,
                check=False,
            )
            if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                return False
            os.replace(tmp_out, target)
            return True
        except (OSError, subprocess.TimeoutExpired):
            return False
        finally:
            list_path.unlink(missing_ok=True)
            tmp_out.unlink(missing_ok=True)

    def write_tags_lossless(self, source: Path, dest: Path, tags: dict[str, str]) -> bool:
        if not source.is_file():
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        suffix = dest.suffix.lower()
        in_place = source.resolve() == dest.resolve()
        tmp_out = dest.parent / f".{dest.stem}.tag_tmp{suffix}" if in_place else dest
        cmd = [
            self._cfg.ffmpeg_binary,
            "-y",
            "-v",
            "error",
            "-i",
            str(source),
            "-map",
            "0:a",
            "-c",
            "copy",
        ]
        for key, val in tags.items():
            if val:
                cmd.extend(["-metadata", f"{key}={val}"])
        if suffix == ".mp3":
            cmd.extend(["-id3v2_version", "3"])
        elif suffix == ".m4a":
            cmd.extend(["-movflags", "+faststart"])
        cmd.append(str(tmp_out))
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=self._cfg.timeout_seconds,
                check=False,
            )
            if proc.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
                if in_place:
                    tmp_out.unlink(missing_ok=True)
                return False
            if in_place:
                os.replace(tmp_out, dest)
            return True
        except (OSError, subprocess.TimeoutExpired):
            if in_place:
                tmp_out.unlink(missing_ok=True)
            return False


def _parse_archive_path_meta(archive_dir: Path, path: Path) -> tuple[str, str, int, str, int, str] | None:
    """Return `(station_id, iso_date, start_min, ddmmyy, duration_min, suffix)` or None."""
    try:
        rel = path.relative_to(archive_dir)
    except ValueError:
        return None
    parts = rel.parts
    iso_date = ""
    station_id = ""
    for idx, part in enumerate(parts[:-1]):
        m = _DATE_DIR_RE.fullmatch(part)
        if m:
            dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            try:
                iso_date = date(2000 + yy, mm, dd).isoformat()
            except ValueError:
                return None
            if idx + 1 < len(parts) - 1:
                station_id = parts[idx + 1]
            break
    if not iso_date or not station_id:
        return None

    fm = _CHUNK_FILE_RE.fullmatch(path.name)
    if not fm:
        return None
    hh, mm = int(fm.group(1)), int(fm.group(2))
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    ddmmyy = fm.group(3)
    dur_min = int(fm.group(4)) if fm.group(4) else 15
    suffix = fm.group(5).lower()
    return station_id, iso_date, hh * 60 + mm, ddmmyy, dur_min, suffix


def _load_verified_state(state_path: Path | None) -> dict[str, list[int]]:
    """Load persisted `{rel_path: [size, mtime_ns]}` map of already-verified archive files."""
    if state_path is None or not state_path.is_file():
        return {}
    try:
        raw = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    entries = raw.get("verified_files") if isinstance(raw, dict) else None
    if not isinstance(entries, dict):
        return {}
    result: dict[str, list[int]] = {}
    for rel, meta in entries.items():
        if isinstance(rel, str) and isinstance(meta, list) and len(meta) == 2:
            try:
                result[rel] = [int(meta[0]), int(meta[1])]
            except (TypeError, ValueError):
                continue
    return result


def _save_verified_state(state_path: Path | None, verified: dict[str, list[int]]) -> None:
    """Persist verified archive file fingerprints atomically."""
    if state_path is None:
        return
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".audio_maint_", suffix=".tmp", dir=str(state_path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"verified_files": verified}, fh, ensure_ascii=False, separators=(",", ":"))
            os.replace(tmp_name, state_path)
        except Exception:
            Path(tmp_name).unlink(missing_ok=True)
            raise
    except OSError as exc:
        _LOG.warning("Failed to save audio maintenance state %s: %s", state_path, exc)


def _iter_target_audio_files(
    archive_dir: Path,
    *,
    station_id: str | None = None,
    station_ids: set[str] | None = None,
    date_str: str | None = None,
    dates: set[str] | None = None,
) -> list[tuple[Path, str, str, int, str, int, str]]:
    if not archive_dir.is_dir():
        return []
    found: list[tuple[Path, str, str, int, str, int, str]] = []
    for path in archive_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() not in _TAGGABLE_SUFFIXES:
            continue
        parsed = _parse_archive_path_meta(archive_dir, path)
        if parsed is None:
            continue
        st_id, iso_day, start_min, ddmmyy, dur_min, suffix = parsed
        if station_id and st_id != station_id:
            continue
        if station_ids is not None and st_id not in station_ids:
            continue
        if date_str and iso_day != date_str:
            continue
        if dates is not None and iso_day not in dates:
            continue
        found.append((path, st_id, iso_day, start_min, ddmmyy, dur_min, suffix))
    found.sort(key=lambda item: (item[2], item[1], item[3], item[0].name))
    return found


def cleanup_bad_audio_files(
    archive_dir: Path,
    *,
    cfg: AudioMaintenanceConfig,
    backend: AudioBackendProtocol,
    station_id: str | None = None,
    station_ids: set[str] | None = None,
    date_str: str | None = None,
    dates: set[str] | None = None,
    dry_run: bool = True,
    today_ist: str | None = None,
    limit: int | None = None,
    force: bool = False,
    state_path: Path | None = None,
    emit: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Detect and delete/quarantine 0-byte, corrupt, truncated, or silent archive files."""
    today = today_ist or datetime.now(_IST_TZ).strftime("%Y-%m-%d")
    candidates = _iter_target_audio_files(
        archive_dir,
        station_id=station_id,
        station_ids=station_ids,
        date_str=date_str,
        dates=dates,
    )
    if limit is not None and limit > 0:
        candidates = candidates[:limit]

    verified = _load_verified_state(state_path)
    state_dirty = False
    scanned = 0
    skipped_cached = 0
    bad_files: list[dict[str, Any]] = []
    freed_bytes = 0
    total_candidates = len(candidates)
    last_group: tuple[str, str] | None = None

    for path, st_id, iso_day, _start_min, _ddmmyy, _dur_min, _suffix in candidates:
        if cfg.cleanup_skip_today and iso_day >= today:
            continue
        try:
            st = path.stat()
            size = st.st_size
            mtime_ns = st.st_mtime_ns
        except OSError:
            continue

        rel_str = path.relative_to(archive_dir).as_posix()
        cached_fp = verified.get(rel_str)
        if not force and cached_fp == [size, mtime_ns]:
            skipped_cached += 1
            continue
        if emit is not None:
            group = (iso_day, st_id)
            if group != last_group or (scanned > 0 and scanned % 50 == 0):
                last_group = group
                emit(
                    f"maintenance cleanup [{iso_day}] {st_id}: "
                    f"{scanned + skipped_cached}/{total_candidates} checked (bad={len(bad_files)})"
                )

        scanned += 1
        reason = ""
        if size == 0:
            reason = "zero_bytes"
        else:
            probe = backend.probe(path)
            if not probe.ok:
                reason = f"corrupt:{probe.error or 'unreadable'}"
            elif probe.duration_sec < cfg.min_duration_seconds:
                reason = f"truncated:{probe.duration_sec:.1f}s"
            elif cfg.check_silence:
                mean_db = backend.detect_mean_volume_db(path)
                if mean_db is not None and mean_db <= cfg.silence_db_threshold:
                    reason = f"silent:{mean_db:.1f}dB"

        if not reason:
            if not dry_run and state_path is not None:
                verified[rel_str] = [size, mtime_ns]
                state_dirty = True
            continue

        bad_files.append({"rel_path": rel_str, "station_id": st_id, "date": iso_day, "reason": reason, "size": size})
        freed_bytes += size

        if dry_run:
            continue
        if rel_str in verified:
            del verified[rel_str]
            state_dirty = True
        try:
            if cfg.bad_file_action == "quarantine":
                dest = cfg.quarantine_dir / rel_str
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(dest))
            else:
                path.unlink()
        except OSError as exc:
            _LOG.warning("Failed to %s bad audio file %s: %s", cfg.bad_file_action, path, exc)

    if state_dirty and not dry_run:
        _save_verified_state(state_path, verified)

    return {
        "scanned": scanned,
        "skipped_cached": skipped_cached,
        "action": cfg.bad_file_action,
        "bad_count": len(bad_files),
        "freed_bytes": freed_bytes,
        "files": bad_files,
    }


def find_contiguous_hour_runs(
    chunks: list[tuple[Path, int, str, int, str]],
    *,
    chunk_step_min: int = 15,
) -> list[list[tuple[Path, int, str, int, str]]]:
    """Partition a single hour's chunks into contiguous same-suffix runs of length >= 2."""
    # Filter to standard uncombined chunks (duration == chunk_step_min) and sort by start_min.
    eligible = [c for c in chunks if c[3] == chunk_step_min]
    eligible.sort(key=lambda c: c[1])
    if len(eligible) < 2:
        return []

    runs: list[list[tuple[Path, int, str, int, str]]] = []
    cur: list[tuple[Path, int, str, int, str]] = [eligible[0]]
    for item in eligible[1:]:
        prev = cur[-1]
        # Contiguous in time (exact step) AND same codec container (.m4a or .mp3)
        if item[1] == prev[1] + chunk_step_min and item[4] == prev[4]:
            cur.append(item)
        else:
            if len(cur) >= 2:
                runs.append(cur)
            cur = [item]
    if len(cur) >= 2:
        runs.append(cur)
    return runs


def combine_hourly_chunks(
    archive_dir: Path,
    *,
    cfg: AudioMaintenanceConfig,
    backend: AudioBackendProtocol,
    station_id: str | None = None,
    station_ids: set[str] | None = None,
    date_str: str | None = None,
    dates: set[str] | None = None,
    dry_run: bool = True,
    today_ist: str | None = None,
    limit: int | None = None,
    emit: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Combine contiguous 15-min chunks within each :00-aligned hour for completed past days."""
    today = today_ist or datetime.now(_IST_TZ).strftime("%Y-%m-%d")
    entries = _iter_target_audio_files(
        archive_dir,
        station_id=station_id,
        station_ids=station_ids,
        date_str=date_str,
        dates=dates,
    )

    # Group by (station_id, iso_day, hour, parent_dir)
    buckets: dict[tuple[str, str, int, Path], list[tuple[Path, int, str, int, str]]] = {}
    for path, st_id, iso_day, start_min, ddmmyy, dur_min, suffix in entries:
        if cfg.combine_only_past_days and iso_day >= today:
            continue
        hour = start_min // 60
        buckets.setdefault((st_id, iso_day, hour, path.parent), []).append(
            (path, start_min, ddmmyy, dur_min, suffix)
        )

    combined: list[dict[str, Any]] = []
    errors: list[str] = []
    sorted_buckets = sorted(buckets.items())
    total_buckets = len(sorted_buckets)
    last_group: tuple[str, str] | None = None

    for bucket_idx, ((st_id, iso_day, _hour, parent_dir), hour_chunks) in enumerate(sorted_buckets, start=1):
        runs = find_contiguous_hour_runs(hour_chunks, chunk_step_min=cfg.chunk_duration_minutes)
        if runs and emit is not None:
            group = (iso_day, st_id)
            if group != last_group or (len(combined) > 0 and len(combined) % 5 == 0):
                last_group = group
                emit(
                    f"maintenance combine [{iso_day}] {st_id}: "
                    f"{len(combined)} merged ({bucket_idx}/{total_buckets} hrs)"
                )
        for run in runs:
            if limit is not None and limit > 0 and len(combined) >= limit:
                break
            start_min = run[0][1]
            ddmmyy = run[0][2]
            suffix = run[0][4]
            total_min = len(run) * cfg.chunk_duration_minutes
            hhmm = f"{start_min // 60:02d}{start_min % 60:02d}"
            target = parent_dir / f"{hhmm}_{ddmmyy}_{total_min}m{suffix}"
            sources = [item[0] for item in run]

            record = {
                "station_id": st_id,
                "date": iso_day,
                "target": target.relative_to(archive_dir).as_posix(),
                "sources": [s.relative_to(archive_dir).as_posix() for s in sources],
                "duration_minutes": total_min,
            }

            if dry_run:
                combined.append(record)
                continue

            src_probes = [backend.probe(s) for s in sources]
            if not all(p.ok for p in src_probes):
                errors.append(f"Skipped {record['target']}: unreadable source chunk")
                continue
            expected_sec = sum(p.duration_sec for p in src_probes)

            if not backend.concat_lossless(sources, target):
                errors.append(f"ffmpeg concat failed for {record['target']}")
                continue

            merged_probe = backend.probe(target)
            if not merged_probe.ok or merged_probe.duration_sec < expected_sec * cfg.combine_min_duration_ratio:
                target.unlink(missing_ok=True)
                errors.append(f"Merged duration check failed for {record['target']}")
                continue

            for src in sources:
                if src.resolve() != target.resolve():
                    src.unlink(missing_ok=True)
            combined.append(record)

    return {
        "combined_count": len(combined),
        "sources_removed": sum(len(c["sources"]) for c in combined) if not dry_run else 0,
        "groups": combined,
        "errors": errors,
    }


def _pick_program_title(slot: dict[str, Any], lang: str) -> str:
    prog = slot.get("program")
    if isinstance(prog, dict):
        kn = str(prog.get("kn") or "").strip()
        en = str(prog.get("en") or "").strip()
        rom = str(prog.get("rom") or "").strip()
    else:
        kn = str(prog or slot.get("title") or "").strip()
        en = ""
        rom = ""
    if lang == "en":
        return en or rom or kn
    if lang == "both":
        if kn and en and kn != en:
            return f"{kn} ({en})"
        return kn or en or rom
    return kn or en or rom


def build_tags_for_file(
    *,
    station_label: str,
    iso_date: str,
    slot_time: str,
    program_titles: list[str],
    cfg: AudioMaintenanceConfig,
) -> dict[str, str]:
    """Build canonical ID3 / MP4 metadata tag dictionary for an archive file."""
    unique_titles: list[str] = []
    for t in program_titles:
        clean = t.strip()
        if clean and clean not in unique_titles:
            unique_titles.append(clean)
    if unique_titles:
        joined = " / ".join(unique_titles[:3])
        if len(unique_titles) > 3:
            joined += " …"
        title = f"{slot_time} {joined}".strip() if slot_time else joined
    else:
        title = f"{station_label} {slot_time}".strip()

    album = cfg.album_template.format(station=station_label, date=iso_date)
    return {
        "title": title,
        "artist": station_label,
        "album": album,
        "date": iso_date,
        "genre": cfg.genre,
        "comment": cfg.comment_tag,
    }


def _tags_match(existing: dict[str, str] | None, desired: dict[str, str]) -> bool:
    if not existing:
        return False
    for key in ("title", "artist", "album", "date", "comment"):
        if str(existing.get(key) or "").strip() != str(desired.get(key) or "").strip():
            return False
    return True


def sanitize_download_filename(title: str, station_id: str, iso_date: str, suffix: str) -> str:
    base = f"{station_id}_{iso_date}_{title}" if title else f"{station_id}_{iso_date}"
    cleaned = _SAFE_FILENAME_RE.sub("_", base).strip(" ._")
    cleaned = re.sub(r"_+", "_", cleaned)[:96] or "taranga_recording"
    return f"{cleaned}{suffix.lower()}"


def tag_archive_files(
    archive_dir: Path,
    *,
    schedules_loader: Callable[[str], dict[str, Any] | None],
    station_labels: dict[str, str],
    cfg: AudioMaintenanceConfig,
    backend: AudioBackendProtocol,
    station_id: str | None = None,
    station_ids: set[str] | None = None,
    date_str: str | None = None,
    dates: set[str] | None = None,
    dry_run: bool = True,
    force: bool = False,
    limit: int | None = None,
    emit: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Embed station/date/program ID3/MP4 tags into archive files, skipping already-matching files."""
    entries = _iter_target_audio_files(
        archive_dir,
        station_id=station_id,
        station_ids=station_ids,
        date_str=date_str,
        dates=dates,
    )
    max_items = cfg.batch_default_limit if limit is None else max(1, int(limit))

    # Build rel_path -> (slot_time, [titles]) lookup per station
    station_slot_map: dict[str, dict[str, tuple[str, list[str]]]] = {}

    def _get_station_map(st_id: str) -> dict[str, tuple[str, list[str]]]:
        if st_id in station_slot_map:
            return station_slot_map[st_id]
        mapping: dict[str, tuple[str, list[str]]] = {}
        payload = schedules_loader(st_id)
        days = payload.get("days") if isinstance(payload, dict) else None
        if isinstance(days, dict):
            day_items = days.items()
        elif isinstance(days, list):
            day_items = [(str(d.get("date") or ""), d) for d in days if isinstance(d, dict)]
        else:
            day_items = []
        for _iso, day_entry in day_items:
            slots = day_entry.get("slots", []) if isinstance(day_entry, dict) else (day_entry if isinstance(day_entry, list) else [])
            for slot in slots:
                if not isinstance(slot, dict):
                    continue
                s_time = str(slot.get("time") or "").strip()
                title = _pick_program_title(slot, cfg.default_language)
                for raw_f in slot.get("archive_files") or []:
                    rel = raw_f.get("rel_path") if isinstance(raw_f, dict) else str(raw_f)
                    if not rel:
                        continue
                    prev_time, prev_titles = mapping.get(rel, (s_time, []))
                    if title:
                        prev_titles.append(title)
                    mapping[rel] = (prev_time or s_time, prev_titles)
        station_slot_map[st_id] = mapping
        return mapping

    tagged: list[dict[str, Any]] = []
    skipped = 0
    errors: list[str] = []
    last_group: tuple[str, str] | None = None

    for path, st_id, iso_day, start_min, _ddmmyy, _dur_min, _suffix in entries:
        if len(tagged) >= max_items:
            break
        if emit is not None:
            group = (iso_day, st_id)
            if group != last_group or (len(tagged) > 0 and len(tagged) % 10 == 0):
                last_group = group
                emit(
                    f"maintenance tagging [{iso_day}] {st_id}: "
                    f"{len(tagged)}/{max_items} tagged (skipped={skipped})"
                )
        rel_str = path.relative_to(archive_dir).as_posix()
        st_label = station_labels.get(st_id, st_id)
        slot_time, titles = _get_station_map(st_id).get(rel_str, (f"{start_min // 60:02d}:{start_min % 60:02d}", []))
        desired = build_tags_for_file(
            station_label=st_label,
            iso_date=iso_day,
            slot_time=slot_time,
            program_titles=titles,
            cfg=cfg,
        )

        if not force:
            probe = backend.probe(path)
            if not probe.ok:
                skipped += 1
                continue
            if _tags_match(probe.tags, desired):
                skipped += 1
                continue

        if dry_run:
            tagged.append({"rel_path": rel_str, "tags": desired})
            continue

        if backend.write_tags_lossless(path, path, desired):
            tagged.append({"rel_path": rel_str, "tags": desired})
        else:
            errors.append(f"Failed to tag {rel_str}")

    return {
        "tagged_count": len(tagged),
        "skipped_count": skipped,
        "files": tagged,
        "errors": errors,
    }


def run_archive_maintenance(
    archive_dir: Path,
    *,
    cfg: AudioMaintenanceConfig,
    schedules_loader: Callable[[str], dict[str, Any] | None],
    station_labels: dict[str, str],
    backend: AudioBackendProtocol | None = None,
    reextract_callback: Callable[[], None] | None = None,
    station_id: str | None = None,
    station_ids: set[str] | None = None,
    date_str: str | None = None,
    dates: set[str] | None = None,
    do_cleanup: bool = True,
    do_combine: bool = True,
    do_tag: bool = True,
    dry_run: bool = True,
    force_cleanup: bool = False,
    force_tag: bool = False,
    limit: int | None = None,
    today_ist: str | None = None,
    state_path: Path | None = None,
    emit: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Run full archive maintenance: cleanup -> 1-hour combine -> re-extract -> ID3/MP4 tagging."""
    audio_backend = backend or FfmpegAudioBackend(cfg)
    effective_state = state_path if state_path is not None else cfg.state_path
    result: dict[str, Any] = {
        "dry_run": bool(dry_run),
        "station_id": station_id,
        "date": date_str,
        "cleanup": None,
        "combine": None,
        "reextracted": False,
        "tagging": None,
    }

    archive_changed = False
    if do_cleanup and cfg.cleanup_enabled:
        if emit is not None:
            emit("substage: extract.cleanup | Scanning local audio quality")
        cleanup_res = cleanup_bad_audio_files(
            archive_dir,
            cfg=cfg,
            backend=audio_backend,
            station_id=station_id,
            station_ids=station_ids,
            date_str=date_str,
            dates=dates,
            dry_run=dry_run,
            today_ist=today_ist,
            limit=limit,
            force=force_cleanup,
            state_path=effective_state,
            emit=emit,
        )
        result["cleanup"] = cleanup_res
        if emit is not None:
            emit(
                f"maintenance cleanup: scanned={cleanup_res['scanned']} "
                f"cached={cleanup_res['skipped_cached']} bad={cleanup_res['bad_count']}"
            )
        if not dry_run and cleanup_res["bad_count"] > 0:
            archive_changed = True

    if do_combine and cfg.combine_enabled:
        if emit is not None:
            emit("substage: extract.combine | Merging 15-min chunks into 1-hour files")
        combine_res = combine_hourly_chunks(
            archive_dir,
            cfg=cfg,
            backend=audio_backend,
            station_id=station_id,
            station_ids=station_ids,
            date_str=date_str,
            dates=dates,
            dry_run=dry_run,
            today_ist=today_ist,
            limit=limit,
            emit=emit,
        )
        result["combine"] = combine_res
        if emit is not None:
            emit(
                f"maintenance combine: merged={combine_res['combined_count']} "
                f"sources_removed={combine_res['sources_removed']}"
            )
        if not dry_run and combine_res["combined_count"] > 0:
            archive_changed = True
            # Prune removed source chunks from verified state and mark verified merged outputs.
            if effective_state is not None:
                verified = _load_verified_state(effective_state)
                dirty = False
                for group in combine_res.get("groups") or []:
                    for src_rel in group.get("sources") or []:
                        if src_rel in verified:
                            del verified[src_rel]
                            dirty = True
                    target_rel = str(group.get("target") or "")
                    if target_rel:
                        target_path = archive_dir / target_rel
                        try:
                            st = target_path.stat()
                            verified[target_rel] = [st.st_size, st.st_mtime_ns]
                            dirty = True
                        except OSError:
                            pass
                if dirty:
                    _save_verified_state(effective_state, verified)

    if archive_changed and reextract_callback is not None:
        reextract_callback()
        result["reextracted"] = True

    if do_tag and cfg.tagging_enabled:
        if emit is not None:
            emit("substage: extract.tag | Writing ID3/MP4 program metadata")
        tag_res = tag_archive_files(
            archive_dir,
            schedules_loader=schedules_loader,
            station_labels=station_labels,
            cfg=cfg,
            backend=audio_backend,
            station_id=station_id,
            station_ids=station_ids,
            date_str=date_str,
            dates=dates,
            dry_run=dry_run,
            force=force_tag,
            limit=limit,
            emit=emit,
        )
        result["tagging"] = tag_res
        if emit is not None:
            emit(
                f"maintenance tagging: tagged={tag_res['tagged_count']} "
                f"skipped={tag_res['skipped_count']}"
            )
        if not dry_run and effective_state is not None and tag_res["tagged_count"] > 0:
            verified = _load_verified_state(effective_state)
            dirty = False
            for item in tag_res.get("files") or []:
                rel = str(item.get("rel_path") or "")
                if rel and rel in verified:
                    try:
                        st = (archive_dir / rel).stat()
                        verified[rel] = [st.st_size, st.st_mtime_ns]
                        dirty = True
                    except OSError:
                        pass
            if dirty:
                _save_verified_state(effective_state, verified)

    return result
