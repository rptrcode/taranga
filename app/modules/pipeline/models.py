"""Domain models and pure date/time/bulletin-window helpers for the pipeline module."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
import re
from typing import Any

SUPPORTED_AUDIO_SUFFIXES: frozenset[str] = frozenset({".mp3", ".m4a", ".wav", ".ogg", ".aac"})
_DATE_DIR_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})(?:_[A-Za-z]+)?$")
_CHUNK_TIME_RE = re.compile(r"(?:^|[_-])(\d{2})(\d{2})(?:[_.-]|$)")
_CHUNK_DUR_RE = re.compile(r"_(\d{2,3})m(?:\.[A-Za-z0-9]+)?$", re.IGNORECASE)
_WINDOW_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)-([01]\d|2[0-3]):([0-5]\d)$")


@dataclass(frozen=True)
class BulletinWindow:
    """Inclusive local-time window (minutes since midnight) during which bulletins air."""

    start_min: int
    end_min: int
    includes_next_day: bool = False

    def overlaps(self, chunk_start_min: int, duration_min: int = 15) -> bool:
        """Return True if half-open `[chunk_start_min, chunk_start_min + duration_min)` intersects `[start_min, end_min)`."""
        chunk_end = chunk_start_min + max(1, duration_min)
        return chunk_start_min < self.end_min and chunk_end > self.start_min

    def slice_bounds(
        self,
        chunk_start_min: int,
        duration_min: int = 15,
        *,
        pre_margin_min: int = 1,
        post_margin_min: int = 2,
    ) -> tuple[int, int] | None:
        """Return `(start_sec, duration_sec)` within the chunk for this bulletin window, or None if no overlap."""
        if not self.overlaps(chunk_start_min, duration_min):
            return None
        chunk_dur_sec = max(1, duration_min) * 60
        rel_start_sec = max(0, (self.start_min - max(0, pre_margin_min) - chunk_start_min) * 60)
        rel_end_sec = min(chunk_dur_sec, (self.end_min + max(0, post_margin_min) - chunk_start_min) * 60)
        if rel_end_sec <= rel_start_sec:
            return None
        return (rel_start_sec, rel_end_sec - rel_start_sec)

    def matches_bulletin_time(self, bulletin_min: int, tolerance_min: int = 20) -> bool:
        """Return True if a transcript's broadcast time falls within `±tolerance_min` of this window."""
        tol = max(0, tolerance_min)
        return (self.start_min - tol) <= bulletin_min <= (self.end_min + tol)

    @classmethod
    def parse(cls, spec: str, *, includes_next_day: bool = False) -> BulletinWindow | None:
        m = _WINDOW_RE.fullmatch(spec.strip())
        if not m:
            return None
        start = int(m.group(1)) * 60 + int(m.group(2))
        end = int(m.group(3)) * 60 + int(m.group(4))
        return cls(start_min=start, end_min=end, includes_next_day=includes_next_day) if end > start else None

    @classmethod
    def from_spec(cls, raw: Any) -> BulletinWindow | None:
        """Parse either a `'HH:MM-HH:MM'` string or `{window, includes_next_day}` mapping."""
        if isinstance(raw, str):
            return cls.parse(raw)
        if isinstance(raw, dict):
            window_str = str(raw.get("window") or "").strip()
            return cls.parse(window_str, includes_next_day=bool(raw.get("includes_next_day", False)))
        return None


@dataclass(frozen=True)
class PipelineConfig:
    """Resolved live YAML configuration for `app/modules/pipeline/`."""

    ssh_host: str = "colorcode-vm"
    remote_archive_dir: str = "/data/hdd/code/scraper/fm_archive"
    remote_transcripts_dir: str = "/data/hdd/code/scraper/transcripts"
    remote_pending_wavs_dir: str = "/data/hdd/code/scraper/bulletin_wavs"
    ssh_connect_timeout_sec: int = 15
    ssh_ciphers: str = "aes128-gcm@openssh.com,chacha20-poly1305@openssh.com"
    parallel_streams: int = 4
    pending_wav_transfer_batch_size: int = 10
    today_min_age_min: int = 20
    bulletin_tolerance_minutes: int = 20
    chunk_duration_min: int = 15
    bulletin_windows: dict[str, tuple[BulletinWindow, ...]] = field(default_factory=dict)
    pending_wavs_dir: Path = Path("web/pending_wavs")
    wav_sample_rate: int = 16000
    wav_channels: int = 1
    trim_to_bulletin_window: bool = True
    trim_pre_margin_min: int = 1
    trim_post_margin_min: int = 2
    watcher_debounce_sec: int = 90
    watcher_retry_interval_sec: int = 1800
    watcher_reconcile_interval_sec: int = 3600
    watcher_reconcile_grace_min: int = 60
    watcher_reconcile_max_retries: int = 2
    watcher_run_log_retention_days: int = 7
    readonly_legacy_prefix: Path = Path("/home/sptr/code/scraper/kannada_translate_schedule")

    def windows_for_station(self, station_id: str) -> tuple[BulletinWindow, ...]:
        if station_id in self.bulletin_windows:
            return self.bulletin_windows[station_id]
        return self.bulletin_windows.get("default", ())


@dataclass(frozen=True)
class PulledAudioFile:
    """Represents one audio file copied from OCI (or planned in dry-run)."""

    station_id: str
    recording_date: date
    local_path: Path
    chunk_start_min: int | None
    overlaps_bulletin: bool


@dataclass
class PullResult:
    """Result summary for the `pull` stage."""

    apply: bool
    date_mode: str
    keep_remote: bool
    skip_existing: bool
    today_min_age_min: int
    pulled_files: list[PulledAudioFile] = field(default_factory=list)
    skipped_reasons: list[str] = field(default_factory=list)
    deleted_remote_dirs: list[str] = field(default_factory=list)

    @property
    def bulletin_overlapping_files(self) -> list[PulledAudioFile]:
        return [f for f in self.pulled_files if f.overlaps_bulletin]

    def to_dict(self) -> dict[str, Any]:
        return {
            "apply": self.apply,
            "date_mode": self.date_mode,
            "keep_remote": self.keep_remote,
            "skip_existing": self.skip_existing,
            "today_min_age_min": self.today_min_age_min,
            "pulled_count": len(self.pulled_files),
            "bulletin_overlap_count": len(self.bulletin_overlapping_files),
            "skipped_reasons": list(self.skipped_reasons),
            "deleted_remote_dirs": list(self.deleted_remote_dirs),
        }


@dataclass
class PrepResult:
    """Result summary for the `prep` stage."""

    apply: bool
    created_wavs: list[Path] = field(default_factory=list)
    skipped_existing: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "apply": self.apply,
            "created_wavs": [str(p) for p in self.created_wavs],
            "skipped_existing": self.skipped_existing,
        }


@dataclass
class ExtractResult:
    """Result summary for the `extract` stage."""

    apply: bool
    output_dir: Path
    stations_written: list[str] = field(default_factory=list)
    total_days: int = 0
    total_slots: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "apply": self.apply,
            "output_dir": str(self.output_dir),
            "stations_written": list(self.stations_written),
            "total_days": self.total_days,
            "total_slots": self.total_slots,
        }


@dataclass
class TranscriptPullResult:
    """Result summary for the `pull_transcripts` stage."""

    apply: bool
    pulled_files: list[Path] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "apply": self.apply,
            "pulled_count": len(self.pulled_files),
            "pulled_files": [str(p) for p in self.pulled_files],
        }


@dataclass
class SyncRunResult:
    """End-to-end summary returned by `PipelineService.run_sync`."""

    stages_requested: list[str]
    stages_executed: list[str]
    stages_skipped: dict[str, str] = field(default_factory=dict)
    pull: PullResult | None = None
    pull_transcripts: TranscriptPullResult | None = None
    prep: PrepResult | None = None
    colab: dict[str, Any] | None = None
    extract: ExtractResult | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "stages_requested": list(self.stages_requested),
            "stages_executed": list(self.stages_executed),
            "stages_skipped": dict(self.stages_skipped),
            "pull": self.pull.to_dict() if self.pull else None,
            "pull_transcripts": self.pull_transcripts.to_dict() if self.pull_transcripts else None,
            "prep": self.prep.to_dict() if self.prep else None,
            "colab": self.colab,
            "extract": self.extract.to_dict() if self.extract else None,
        }


def parse_date_dir(name: str) -> date | None:
    """Parse `DDMMYY` or `DDMMYY_Weekday` archive folder names into a `date`."""
    m = _DATE_DIR_RE.fullmatch(name.strip())
    if not m:
        return None
    day, month, year_2 = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(2000 + year_2, month, day)
    except ValueError:
        return None


def week_dir_name(rec_date: date) -> str:
    """Return `WeekNN` folder name matching the local `fm_archive/Week51/...` layout."""
    return f"Week{rec_date.isocalendar().week:02d}"


def day_dir_name(rec_date: date) -> str:
    """Return `DDMMYY_Weekday` folder name matching `201226_Sunday`."""
    return f"{rec_date.strftime('%d%m%y')}_{rec_date.strftime('%A')}"


def parse_chunk_time_minutes(filename: str) -> int | None:
    """Extract broadcast start time in minutes since midnight from an audio filename (e.g. `0600` -> 360)."""
    stem = Path(filename).stem
    # Strip leading DDMMYY if present so date digits are not mistaken for HHMM.
    stem = re.sub(r"^\d{6}[_-]?", "", stem)
    for m in _CHUNK_TIME_RE.finditer(stem):
        hh, mm = int(m.group(1)), int(m.group(2))
        if 0 <= hh <= 23 and 0 <= mm <= 59:
            return hh * 60 + mm
    return None


def parse_chunk_duration_minutes(filename: str, default_min: int = 15) -> int:
    """Extract combined chunk duration suffix (`_60m`, `_45m`, `_30m`) or fall back to `default_min`."""
    m = _CHUNK_DUR_RE.search(Path(filename).name)
    if m:
        val = int(m.group(1))
        if 1 <= val <= 240:
            return val
    return max(1, default_min)


def overlaps_bulletin_windows(
    chunk_start_min: int | None,
    windows: tuple[BulletinWindow, ...],
    *,
    chunk_duration_min: int = 30,
) -> bool:
    """Return True if a chunk's start time overlaps any configured bulletin window."""
    if chunk_start_min is None or not windows:
        return False
    return any(w.overlaps(chunk_start_min, chunk_duration_min) for w in windows)


def compute_bulletin_slice_bounds(
    chunk_start_min: int | None,
    windows: tuple[BulletinWindow, ...],
    *,
    chunk_duration_min: int = 15,
    pre_margin_min: int = 1,
    post_margin_min: int = 2,
) -> tuple[int, int] | None:
    """Compute merged `(start_sec, duration_sec)` covering all overlapping bulletin windows within a chunk."""
    if chunk_start_min is None or not windows:
        return None
    starts: list[int] = []
    ends: list[int] = []
    for w in windows:
        bounds = w.slice_bounds(
            chunk_start_min,
            chunk_duration_min,
            pre_margin_min=pre_margin_min,
            post_margin_min=post_margin_min,
        )
        if bounds is not None:
            starts.append(bounds[0])
            ends.append(bounds[0] + bounds[1])
    if not starts:
        return None
    s_min = min(starts)
    e_max = max(ends)
    return (s_min, e_max - s_min) if e_max > s_min else None
