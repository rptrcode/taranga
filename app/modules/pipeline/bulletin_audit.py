"""Pure declarative bulletin completeness audit for `D-1 (includes_next_day)` + `D` schedules."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re

from .models import (
    BulletinWindow,
    PipelineConfig,
    SUPPORTED_AUDIO_SUFFIXES,
    overlaps_bulletin_windows,
    parse_chunk_duration_minutes,
    parse_chunk_time_minutes,
    parse_date_dir,
)

_RAW_TIME_RE = re.compile(r"(?:^|_)(\d{6})_([01]\d|2[0-3])([0-5]\d)(?:_|$)")
_COMBINED_SUFFIXES = (
    "_combined_kannada.txt",
    "_combined_clean_kannada.txt",
    "_combined_english.txt",
    "_combined_romanized.txt",
)


@dataclass(frozen=True)
class MissingRawBulletin:
    """A configured bulletin window whose raw Kannada transcript is missing on disk."""

    station_id: str
    recording_date: date
    window_label: str
    start_min: int
    audio_path: Path | None = None

    @property
    def ddmmyy(self) -> str:
        return self.recording_date.strftime("%d%m%y")

    @property
    def retry_key(self) -> str:
        return f"raw:{self.station_id}:{self.ddmmyy}:{self.start_min:04d}"


@dataclass(frozen=True)
class StaleCombinedDay:
    """A `(station_id, target_date)` whose combined transcript is missing or omits available raw bulletins."""

    station_id: str
    target_date: date
    missing_sources: tuple[str, ...]
    present_sources: tuple[str, ...]
    missing_combined_files: bool = False

    @property
    def ddmmyy(self) -> str:
        return self.target_date.strftime("%d%m%y")

    @property
    def retry_key(self) -> str:
        return f"combine:{self.station_id}:{self.ddmmyy}:{'|'.join(self.present_sources)}"


@dataclass(frozen=True)
class StationDayAudit:
    """Completeness snapshot for one `(station_id, target_date)`."""

    station_id: str
    target_date: date
    expected_count: int
    present_raw_count: int
    combined_sources: tuple[str, ...]
    missing_raw: tuple[MissingRawBulletin, ...]
    stale_combined: StaleCombinedDay | None

    @property
    def is_complete(self) -> bool:
        return not self.missing_raw and self.stale_combined is None


@dataclass(frozen=True)
class BulletinAuditReport:
    """Aggregate declarative completeness audit across one or more target dates."""

    checked_dates: tuple[date, ...]
    missing_raw: tuple[MissingRawBulletin, ...]
    stale_combined: tuple[StaleCombinedDay, ...]
    station_days: tuple[StationDayAudit, ...]

    @property
    def has_gaps(self) -> bool:
        return bool(self.missing_raw or self.stale_combined)

    def format_summary_lines(self) -> list[str]:
        """Return concise human-readable summary lines for pipeline logs."""
        lines: list[str] = []
        if not self.has_gaps:
            total_days = len(self.station_days)
            lines.append(
                f"bulletin-audit: OK ({total_days} station-day(s) verified across "
                f"{', '.join(d.strftime('%d%m%y') for d in self.checked_dates)})"
            )
            return lines
        for item in self.missing_raw:
            audio_note = f"audio={item.audio_path.name}" if item.audio_path else "no local audio"
            lines.append(
                f"bulletin-audit: MISSING raw {item.station_id} {item.ddmmyy} "
                f"window={item.window_label} ({audio_note})"
            )
        for stale in self.stale_combined:
            reason = (
                "missing combined outputs"
                if stale.missing_combined_files and not stale.missing_sources
                else f"missing sources={list(stale.missing_sources)}"
            )
            lines.append(f"bulletin-audit: STALE combined {stale.station_id} {stale.ddmmyy} ({reason})")
        return lines


def _format_window_label(win: BulletinWindow) -> str:
    sh, sm = divmod(win.start_min, 60)
    eh, em = divmod(win.end_min, 60)
    return f"{sh:02d}:{sm:02d}-{eh:02d}:{em:02d}"


def _list_raw_transcripts_for_date(station_dir: Path, rec_date: date) -> list[tuple[int, int, str]]:
    """Return `(bulletin_min, size_bytes, filename)` for non-empty raw Kannada transcripts on `rec_date`."""
    if not station_dir.is_dir():
        return []
    ddmm = rec_date.strftime("%d%m%y")
    found: list[tuple[int, int, str]] = []
    for path in sorted(station_dir.glob(f"*{ddmm}*_kannada.txt")):
        name = path.name
        if "_combined_" in name or path.stem.endswith("_clean_kannada"):
            continue
        m = _RAW_TIME_RE.search(name)
        if not m or m.group(1) != ddmm:
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if size <= 0:
            continue
        bmin = int(m.group(2)) * 60 + int(m.group(3))
        found.append((bmin, size, name))
    return found


def _match_raw_for_window(
    raws: list[tuple[int, int, str]],
    win: BulletinWindow,
    tolerance_min: int,
) -> str | None:
    """Select the canonical non-empty raw transcript closest to `win.start_min` within tolerance."""
    candidates = [
        (abs(bmin - win.start_min), -size, name)
        for bmin, size, name in raws
        if win.matches_bulletin_time(bmin, tolerance_min=tolerance_min)
    ]
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def _index_archive_audio(
    archive_dir: Path | None,
    *,
    allowed_dates: set[date],
    allowed_stations: set[str],
) -> dict[tuple[str, date], list[tuple[int, int, Path]]]:
    """Index `(chunk_start_min, chunk_dur_min, path)` by `(station_id, rec_date)` for the given dates."""
    indexed: dict[tuple[str, date], list[tuple[int, int, Path]]] = {}
    if archive_dir is None or not archive_dir.is_dir() or not allowed_dates:
        return indexed
    for path in sorted(archive_dir.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED_AUDIO_SUFFIXES:
            continue
        rel = path.relative_to(archive_dir)
        rec_date: date | None = None
        station_id = ""
        for idx, part in enumerate(rel.parts[:-1]):
            parsed = parse_date_dir(part)
            if parsed is not None:
                rec_date = parsed
                if idx + 1 < len(rel.parts) - 1:
                    station_id = rel.parts[idx + 1]
                break
        if rec_date is None or rec_date not in allowed_dates or station_id not in allowed_stations:
            continue
        cmin = parse_chunk_time_minutes(path.name)
        if cmin is None:
            continue
        cdur = parse_chunk_duration_minutes(path.name, default_min=15)
        indexed.setdefault((station_id, rec_date), []).append((cmin, cdur, path))
    return indexed


def _find_audio_for_window(
    chunks: list[tuple[int, int, Path]],
    win: BulletinWindow,
    default_chunk_dur: int,
) -> Path | None:
    """Return the audio chunk overlapping `win` (closest to `win.start_min`), or None."""
    matches: list[tuple[int, Path]] = []
    for cmin, cdur, path in chunks:
        eff_dur = max(cdur, default_chunk_dur)
        if overlaps_bulletin_windows(cmin, (win,), chunk_duration_min=eff_dur):
            matches.append((abs(cmin - win.start_min), path))
    if not matches:
        return None
    matches.sort(key=lambda item: (item[0], item[1].name))
    return matches[0][1]


def _load_combined_manifest(station_dir: Path) -> dict[str, list[str]]:
    manifest_path = station_dir / ".combined_manifest.json"
    if not manifest_path.is_file():
        return {}
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(raw, dict):
        return {}
    out: dict[str, list[str]] = {}
    for k, v in raw.items():
        if isinstance(k, str) and isinstance(v, list):
            out[k] = [str(item) for item in v if isinstance(item, str)]
    return out


def audit_bulletins(
    cfg: PipelineConfig,
    *,
    transcripts_dir: Path,
    target_dates: list[date],
    archive_dir: Path | None = None,
    stations: list[str] | None = None,
    now_local: datetime | None = None,
    grace_minutes: int | None = None,
) -> BulletinAuditReport:
    """Verify that every expected `D-1 (includes_next_day)` and `D` bulletin is transcribed and combined."""
    now = now_local or datetime.now()
    eff_grace = cfg.watcher_reconcile_grace_min if grace_minutes is None else max(0, int(grace_minutes))
    now_date = now.date()
    now_min = now.hour * 60 + now.minute

    ordered_dates = tuple(sorted(set(target_dates)))
    station_filter = set(stations) if stations else None
    station_ids = sorted(
        st
        for st, wins in cfg.bulletin_windows.items()
        if wins and (station_filter is None or st in station_filter)
    )
    if not ordered_dates or not station_ids:
        return BulletinAuditReport(
            checked_dates=ordered_dates,
            missing_raw=(),
            stale_combined=(),
            station_days=(),
        )

    relevant_rec_dates: set[date] = set()
    for d in ordered_dates:
        relevant_rec_dates.add(d)
        relevant_rec_dates.add(d - timedelta(days=1))

    audio_index = _index_archive_audio(
        archive_dir,
        allowed_dates=relevant_rec_dates,
        allowed_stations=set(station_ids),
    )

    raw_cache: dict[tuple[str, date], list[tuple[int, int, str]]] = {}
    manifest_cache: dict[str, dict[str, list[str]]] = {}
    seen_missing_raw: dict[tuple[str, date, int], MissingRawBulletin] = {}
    stale_combined_list: list[StaleCombinedDay] = []
    station_days: list[StationDayAudit] = []

    for station_id in station_ids:
        windows = cfg.windows_for_station(station_id)
        st_dir = Path(transcripts_dir) / station_id
        manifest = manifest_cache.setdefault(station_id, _load_combined_manifest(st_dir))

        for target_date in ordered_dates:
            expected_pairs: list[tuple[date, BulletinWindow]] = []
            prev_date = target_date - timedelta(days=1)
            for win in windows:
                if win.includes_next_day:
                    expected_pairs.append((prev_date, win))
            for win in windows:
                if target_date > now_date:
                    continue
                if target_date == now_date and now_min < (win.end_min + eff_grace):
                    continue
                expected_pairs.append((target_date, win))

            if not expected_pairs:
                continue

            present_raw_names: list[str] = []
            day_missing_raw: list[MissingRawBulletin] = []

            for rec_date, win in expected_pairs:
                if rec_date > now_date:
                    continue
                if rec_date == now_date and now_min < (win.end_min + eff_grace):
                    continue
                raws = raw_cache.setdefault(
                    (station_id, rec_date),
                    _list_raw_transcripts_for_date(st_dir, rec_date),
                )
                matched_name = _match_raw_for_window(raws, win, cfg.bulletin_tolerance_minutes)
                if matched_name is not None:
                    if matched_name not in present_raw_names:
                        present_raw_names.append(matched_name)
                else:
                    audio_path = _find_audio_for_window(
                        audio_index.get((station_id, rec_date), []),
                        win,
                        cfg.chunk_duration_min,
                    )
                    miss = MissingRawBulletin(
                        station_id=station_id,
                        recording_date=rec_date,
                        window_label=_format_window_label(win),
                        start_min=win.start_min,
                        audio_path=audio_path,
                    )
                    day_missing_raw.append(miss)
                    seen_missing_raw.setdefault((station_id, rec_date, win.start_min), miss)

            ddmm = target_date.strftime("%d%m%y")
            combined_key = f"{ddmm}_combined_kannada.txt"
            manifest_sources = tuple(sorted(set(manifest.get(combined_key, []))))
            all_combined_exist = all((st_dir / f"{ddmm}{suf}").is_file() for suf in _COMBINED_SUFFIXES)

            stale_day: StaleCombinedDay | None = None
            if present_raw_names:
                missing_in_manifest = tuple(sorted(name for name in present_raw_names if name not in manifest_sources))
                if missing_in_manifest or not all_combined_exist:
                    stale_day = StaleCombinedDay(
                        station_id=station_id,
                        target_date=target_date,
                        missing_sources=missing_in_manifest,
                        present_sources=tuple(sorted(present_raw_names)),
                        missing_combined_files=not all_combined_exist,
                    )
                    stale_combined_list.append(stale_day)

            station_days.append(
                StationDayAudit(
                    station_id=station_id,
                    target_date=target_date,
                    expected_count=len(expected_pairs),
                    present_raw_count=len(present_raw_names),
                    combined_sources=manifest_sources,
                    missing_raw=tuple(day_missing_raw),
                    stale_combined=stale_day,
                )
            )

    return BulletinAuditReport(
        checked_dates=ordered_dates,
        missing_raw=tuple(seen_missing_raw.values()),
        stale_combined=tuple(stale_combined_list),
        station_days=tuple(station_days),
    )
