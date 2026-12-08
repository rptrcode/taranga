"""Scan fm_archive directory for date folders, station audio chunks, and anomalies."""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from .audio import probe_duration_sec, require_ffmpeg_tools
from .models import Conflict, ConflictSeverity, SourceChunk

DATE_DIR_RE = re.compile(r"^(?P<dmy>\d{6})(?:_[A-Za-z]+)?$")
STANDARD_NAME_RE = re.compile(
    r"^(?P<hhmm>\d{4})_(?P<dmy>\d{6})(?:_(?P<suffix>\d+))?\.mp3$",
    re.IGNORECASE,
)
LEGACY_STATION_NAME_RE = re.compile(
    r"^(?P<station>.+?)_(?P<hhmm>\d{4})_(?P<dmy>\d{8})\.mp3$",
    re.IGNORECASE,
)
HMS_HYPHEN_RE = re.compile(
    r"^(?P<hh>\d{2})-(?P<mm>\d{2})-(?P<ss>\d{2})\.mp3$",
    re.IGNORECASE,
)
HHMM_ONLY_RE = re.compile(r"^(?P<hhmm>\d{4})\.mp3$", re.IGNORECASE)


def parse_date_dir(name: str) -> date | None:
    """Parse 'DDMMYY_Weekday' or 'DDMMYY' into a date, or None if not a date folder."""
    match = DATE_DIR_RE.fullmatch(name)
    if not match:
        return None
    try:
        return datetime.strptime(match.group("dmy"), "%d%m%y").date()
    except ValueError:
        return None


def parse_chunk_start(
    filename: str, fallback_date: date
) -> tuple[date, float, str] | None:
    """Parse recording (date, start_sec, format_label) from an MP3 filename."""
    m = STANDARD_NAME_RE.fullmatch(filename)
    if m:
        hhmm = m.group("hhmm")
        file_date = datetime.strptime(m.group("dmy"), "%d%m%y").date()
        hour, minute = int(hhmm[:2]), int(hhmm[2:])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            fmt = "standard_suffixed" if m.group("suffix") else "standard"
            return file_date, float(hour * 3600 + minute * 60), fmt

    m = LEGACY_STATION_NAME_RE.fullmatch(filename)
    if m:
        hhmm = m.group("hhmm")
        file_date = datetime.strptime(m.group("dmy"), "%d%m%Y").date()
        hour, minute = int(hhmm[:2]), int(hhmm[2:])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return file_date, float(hour * 3600 + minute * 60), "legacy_station_ddmmyyyy"

    m = HMS_HYPHEN_RE.fullmatch(filename)
    if m:
        hour, minute, sec = int(m.group("hh")), int(m.group("mm")), int(m.group("ss"))
        if 0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= sec <= 59:
            return fallback_date, float(hour * 3600 + minute * 60 + sec), "hms_hyphen"

    m = HHMM_ONLY_RE.fullmatch(filename)
    if m:
        hhmm = m.group("hhmm")
        hour, minute = int(hhmm[:2]), int(hhmm[2:])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return fallback_date, float(hour * 3600 + minute * 60), "hhmm_only"

    return None


def _duration_cache_path() -> Path:
    preferred = Path.home() / ".cache" / "taranga" / "duration_cache.json"
    try:
        preferred.parent.mkdir(parents=True, exist_ok=True)
        if os.access(preferred.parent, os.W_OK):
            return preferred
    except OSError:
        pass
    return Path(tempfile.gettempdir()) / "taranga-duration-cache.json"


def _load_duration_cache(cache_path: Path) -> dict[str, list[float]]:
    if not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except (OSError, json.JSONDecodeError):
        pass
    return {}


def _save_duration_cache(cache_path: Path, cache: dict[str, list[float]]) -> None:
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = cache_path.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(cache), encoding="utf-8")
        os.replace(tmp_path, cache_path)
    except OSError:
        pass


def scan_station_archive(
    archive_root: Path,
    scheduled_stations: set[str],
    output_root: Path,
    duration_prober: Callable[[Path], float] | None = None,
    target_dates: set[date] | None = None,
    progress_callback: Callable[[int, int, str, int], None] | None = None,
    progress_interval_sec: float | None = None,
    max_workers: int | None = None,
) -> tuple[dict[tuple[str, str], list[SourceChunk]], list[Conflict], list[str], list[Path]]:
    """Scan archive_root for MP3 chunks belonging to scheduled_stations.

    Args:
        archive_root: Root directory containing DDMMYY date folders.
        scheduled_stations: Station folder names to include.
        output_root: Output directory to exclude from scanning.
        duration_prober: Optional callable returning MP3 duration in seconds.
        target_dates: Optional filter limiting scan to specific recording dates.
        progress_callback: Optional callback invoked after each scanned date folder
            with ``(completed_days, total_days, day_dir_name, chunks_in_day)``.

    Returns:
        - chunks_by_day_station: {(day_dir_name, station): [SourceChunk, ...]}
        - conflicts: scanner-level conflicts (corrupt files, non-standard names, nested subdirs, etc.)
        - unscheduled_station_dirs: sorted list of station directory names found in archive
          that were skipped because they lack a program_schedule.
        - corrupt_files: list of Paths that could not be probed and should be deleted.
    """
    use_duration_cache = duration_prober is None
    if duration_prober is None:
        _, ffprobe_bin = require_ffmpeg_tools()

        def duration_prober(p: Path) -> float:
            return probe_duration_sec(p, ffprobe_bin=ffprobe_bin)

    cache_path = _duration_cache_path() if use_duration_cache else None
    duration_cache: dict[str, list[float]] = (
        _load_duration_cache(cache_path) if cache_path is not None else {}
    )
    cache_lock = threading.Lock()
    cache_dirty = False
    cache_hits = 0

    chunks_by_day_station: dict[tuple[str, str], list[SourceChunk]] = {}
    conflicts: list[Conflict] = []
    unscheduled_dirs_seen: set[str] = set()
    corrupt_files: list[Path] = []

    if not archive_root.is_dir():
        raise FileNotFoundError(f"Archive root does not exist: {archive_root}")

    output_resolved = output_root.resolve()

    # Pre-filter matching date directories so progress reporting knows the exact total.
    matching_day_dirs: list[tuple[Path, date]] = []
    for day_dir in sorted(archive_root.iterdir()):
        if not day_dir.is_dir():
            continue
        if day_dir.resolve() == output_resolved or day_dir.name == "organized":
            continue

        rec_date = parse_date_dir(day_dir.name)
        if rec_date is None:
            continue
        if target_dates is not None and rec_date not in target_dates:
            continue
        matching_day_dirs.append((day_dir, rec_date))

    total_days = len(matching_day_dirs)
    resolved_workers = (
        max(1, max_workers) if max_workers is not None else min(8, os.cpu_count() or 4)
    )
    scan_start_ts = time.monotonic()
    last_progress_ts = scan_start_ts
    total_probed = 0
    if progress_interval_sec is not None:
        st_label = ", ".join(sorted(scheduled_stations)) if scheduled_stations else "(none)"
        print(
            f"[scan] Scanning {total_days} day folder(s) in {archive_root} for {st_label} "
            f"(workers={resolved_workers})...",
            flush=True,
        )

    def _safe_probe(path: Path) -> tuple[float | None, ValueError | None]:
        nonlocal cache_dirty, cache_hits
        if use_duration_cache:
            try:
                st = path.stat()
                key = str(path.resolve())
                with cache_lock:
                    cached = duration_cache.get(key)
                    if (
                        isinstance(cached, list)
                        and len(cached) == 3
                        and cached[0] == st.st_size
                        and cached[1] == st.st_mtime_ns
                    ):
                        cache_hits += 1
                        return float(cached[2]), None
            except OSError:
                st = None
                key = ""
        else:
            st = None
            key = ""

        try:
            dur = duration_prober(path)
        except ValueError as exc:
            return None, exc

        if use_duration_cache and st is not None and key:
            with cache_lock:
                duration_cache[key] = [st.st_size, st.st_mtime_ns, dur]
                cache_dirty = True
        return dur, None

    with ThreadPoolExecutor(max_workers=resolved_workers) as executor:
        for day_idx, (day_dir, rec_date) in enumerate(matching_day_dirs, start=1):
            day_chunk_total = 0
            # Collect all valid candidate MP3s for this day first so ffprobe runs in parallel.
            station_candidates: list[
                tuple[Path, str, list[tuple[Path, bool, date, float, str]]]
            ] = []
            for station_dir in sorted(day_dir.iterdir()):
                if not station_dir.is_dir():
                    continue
                station = station_dir.name
                if station not in scheduled_stations:
                    unscheduled_dirs_seen.add(station)
                    continue

                candidates: list[tuple[Path, bool, date, float, str]] = []
                for mp3_path in sorted(station_dir.rglob("*.mp3")):
                    if not mp3_path.is_file():
                        continue
                    is_nested = mp3_path.parent != station_dir
                    parsed = parse_chunk_start(mp3_path.name, rec_date)
                    if parsed is None:
                        conflicts.append(
                            Conflict(
                                code="UNRECOGNIZED_FILENAME",
                                severity=ConflictSeverity.WARNING,
                                station=station,
                                day_dir=day_dir.name,
                                paths=(mp3_path,),
                                message=f"Skipping file with unrecognized filename format: {mp3_path}",
                            )
                        )
                        continue

                    file_date, start_sec, fmt_label = parsed
                    if file_date != rec_date:
                        conflicts.append(
                            Conflict(
                                code="DATE_MISMATCH",
                                severity=ConflictSeverity.WARNING,
                                station=station,
                                day_dir=day_dir.name,
                                paths=(mp3_path,),
                                message=(
                                    f"Filename date {file_date} differs from directory date "
                                    f"{rec_date}: {mp3_path}"
                                ),
                            )
                        )

                    if fmt_label != "standard":
                        conflicts.append(
                            Conflict(
                                code="NONSTANDARD_FILENAME",
                                severity=ConflictSeverity.INFO,
                                station=station,
                                day_dir=day_dir.name,
                                paths=(mp3_path,),
                                message=f"Non-standard filename ({fmt_label}): {mp3_path.name}",
                            )
                        )

                    if is_nested:
                        conflicts.append(
                            Conflict(
                                code="NESTED_SUBDIR_FILE",
                                severity=ConflictSeverity.INFO,
                                station=station,
                                day_dir=day_dir.name,
                                paths=(mp3_path,),
                                message=(
                                    f"File found in nested subdirectory "
                                    f"'{mp3_path.relative_to(station_dir)}'"
                                ),
                            )
                        )

                    candidates.append((mp3_path, is_nested, file_date, start_sec, fmt_label))
                station_candidates.append((station_dir, station, candidates))

            # Submit all ffprobe calls for this day concurrently, preserving deterministic order.
            futures_by_station = [
                (
                    station_dir,
                    station,
                    [
                        (item, executor.submit(_safe_probe, item[0]))
                        for item in candidates
                    ],
                )
                for station_dir, station, candidates in station_candidates
            ]

            for station_dir, station, item_futures in futures_by_station:
                day_chunks: list[SourceChunk] = []
                for (mp3_path, is_nested, file_date, start_sec, fmt_label), fut in item_futures:
                    dur_sec, err = fut.result()
                    total_probed += 1
                    if (
                        progress_interval_sec is not None
                        and (time.monotonic() - last_progress_ts) >= progress_interval_sec
                    ):
                        now_ts = time.monotonic()
                        elapsed = int(now_ts - scan_start_ts)
                        print(
                            f"[scan] Progress: {day_idx}/{total_days} day(s), "
                            f"{total_probed} MP3 file(s) probed "
                            f"(current: {day_dir.name}/{station}, elapsed: {elapsed}s)",
                            flush=True,
                        )
                        last_progress_ts = now_ts

                    if err is not None or dur_sec is None:
                        conflicts.append(
                            Conflict(
                                code="CORRUPT_OR_EMPTY_SOURCE",
                                severity=ConflictSeverity.WARNING,
                                station=station,
                                day_dir=day_dir.name,
                                paths=(mp3_path,),
                                message=(
                                    f"Unreadable/empty MP3 ({mp3_path.stat().st_size} bytes): "
                                    f"{mp3_path.relative_to(station_dir)} ({err})"
                                ),
                            )
                        )
                        corrupt_files.append(mp3_path)
                        continue

                    day_chunks.append(
                        SourceChunk(
                            path=mp3_path,
                            day_dir_name=day_dir.name,
                            recording_date=file_date,
                            station=station,
                            start_sec=start_sec,
                            duration_sec=dur_sec,
                            filename_format=fmt_label,
                            is_nested=is_nested,
                        )
                    )

                day_chunks.sort(key=lambda c: (c.start_sec, c.is_nested, c.path.name))
                chunks_by_day_station[(day_dir.name, station)] = day_chunks
                day_chunk_total += len(day_chunks)

            if progress_callback is not None:
                progress_callback(day_idx, total_days, day_dir.name, day_chunk_total)

    if cache_dirty and cache_path is not None:
        _save_duration_cache(cache_path, duration_cache)

    if progress_interval_sec is not None:
        elapsed = time.monotonic() - scan_start_ts
        cache_note = f" ({cache_hits} cached, {total_probed - cache_hits} probed)" if use_duration_cache else ""
        print(
            f"[scan] Finished scanning {total_days} day(s), {total_probed} MP3 file(s){cache_note} in {elapsed:.1f}s.",
            flush=True,
        )

    return chunks_by_day_station, conflicts, sorted(unscheduled_dirs_seen), corrupt_files
