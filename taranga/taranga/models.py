"""Data models for FM archive scheduling, planning, and conflict reporting."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from pathlib import Path


class ConflictSeverity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class ActionKind(str, Enum):
    MOVE_WHOLE = "move_whole"
    SPLIT_EXTRACT = "split_extract"
    MERGE_MULTI = "merge_multi"
    SKIP_MISSING = "skip_missing"
    SKIP_EXISTING = "skip_existing"


class SourceDisposition(str, Enum):
    MOVE_TO_OUTPUT = "move_to_output"
    SPLIT_KEEP_REMAINDER = "split_keep_remainder"
    DELETE_EXHAUSTED = "delete_exhausted"


@dataclass(frozen=True)
class ProgramSlot:
    """A single scheduled program for a station."""

    program_name: str
    raw_time: str
    start_sec: float
    end_sec: float

    @property
    def duration_sec(self) -> float:
        return self.end_sec - self.start_sec

    @property
    def start_hhmm(self) -> str:
        total_min = int(round(self.start_sec)) // 60
        return f"{total_min // 60:02d}{total_min % 60:02d}"

    @property
    def start_label(self) -> str:
        """Return HHMM when on an exact minute, or HHMMSS when seconds are non-zero."""
        total = int(round(self.start_sec))
        h = (total // 3600) % 24
        m = (total % 3600) // 60
        s = total % 60
        if s == 0:
            return f"{h:02d}{m:02d}"
        return f"{h:02d}{m:02d}{s:02d}"


@dataclass(frozen=True)
class StationSchedule:
    """Schedule configuration for one station from schedule.json."""

    name: str
    programs: tuple[ProgramSlot, ...]
    pause_intervals: tuple[tuple[str, float, float], ...] = ()


@dataclass(frozen=True)
class SourceChunk:
    """An individual recorded MP3 file mapped onto a day's timeline."""

    path: Path
    day_dir_name: str
    recording_date: date
    station: str
    start_sec: float
    duration_sec: float
    filename_format: str
    is_nested: bool = False

    @property
    def end_sec(self) -> float:
        return self.start_sec + self.duration_sec


@dataclass(frozen=True)
class ClipSlice:
    """A time slice extracted from a single SourceChunk."""

    source: SourceChunk
    offset_start_sec: float
    offset_end_sec: float
    timeline_start_sec: float
    timeline_end_sec: float

    @property
    def duration_sec(self) -> float:
        return self.offset_end_sec - self.offset_start_sec


@dataclass(frozen=True)
class SourceImpact:
    """Describes how an original source file will be modified after extraction."""

    source: SourceChunk
    disposition: SourceDisposition
    kept_intervals: tuple[tuple[float, float, Path], ...] = ()
    dropped_tail_sec: float = 0.0
    reason: str = ""


@dataclass(frozen=True)
class Conflict:
    """A detected conflict, anomaly, or ambiguity."""

    code: str
    severity: ConflictSeverity
    message: str
    station: str = ""
    day_dir: str = ""
    program_name: str = ""
    paths: tuple[Path, ...] = ()


@dataclass(frozen=True)
class PlannedExtraction:
    """Planned extraction of one scheduled program for one day."""

    station: str
    day_dir_name: str
    recording_date: date
    program: ProgramSlot
    kind: ActionKind
    output_path: Path
    slices: tuple[ClipSlice, ...] = ()
    coverage_sec: float = 0.0
    expected_sec: float = 0.0
    missing_intervals: tuple[tuple[float, float], ...] = ()


@dataclass
class OrganizePlan:
    """Complete plan and diagnostics for an archive run."""

    archive_root: Path
    output_root: Path
    schedule_path: Path
    scheduled_stations: tuple[str, ...]
    skipped_stations: tuple[str, ...]
    extractions: list[PlannedExtraction] = field(default_factory=list)
    source_impacts: list[SourceImpact] = field(default_factory=list)
    conflicts: list[Conflict] = field(default_factory=list)
    corrupt_files: list[Path] = field(default_factory=list)
