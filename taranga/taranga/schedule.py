"""Load and validate schedule.json for FM archive organization."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .models import Conflict, ConflictSeverity, ProgramSlot, StationSchedule

TIME_RANGE_RE = re.compile(r"^(?P<start>\d{4}(?:\d{2})?):(?P<end>\d{4}(?:\d{2})?)$")


def parse_time_sec(value: str) -> float:
    """Parse 'HHMM' or 'HHMMSS' into seconds from midnight."""
    if len(value) not in (4, 6) or not value.isdigit():
        raise ValueError(f"Invalid time: {value!r} (expected HHMM or HHMMSS)")
    hour = int(value[0:2])
    minute = int(value[2:4])
    sec = int(value[4:6]) if len(value) == 6 else 0
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= sec <= 59):
        raise ValueError(f"Invalid time: {value!r}")
    return float(hour * 3600 + minute * 60 + sec)


parse_hhmm_sec = parse_time_sec


def parse_time_range(raw: str) -> tuple[float, float, bool]:
    """Parse 'HHMM:HHMM' or 'HHMMSS:HHMMSS' into (start_sec, end_sec, crosses_midnight)."""
    match = TIME_RANGE_RE.fullmatch(raw.strip())
    if not match:
        raise ValueError(
            f"Invalid time range format: {raw!r} (expected HHMM:HHMM or HHMMSS:HHMMSS)"
        )
    start_sec = parse_time_sec(match.group("start"))
    end_sec = parse_time_sec(match.group("end"))
    crosses_midnight = end_sec <= start_sec
    return start_sec, end_sec, crosses_midnight


def _intervals_overlap(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    return max(a_start, b_start) < min(a_end, b_end)


def load_schedules(
    schedule_path: Path,
) -> tuple[dict[str, StationSchedule], list[str], list[Conflict]]:
    """Parse schedule.json.

    Returns:
        - scheduled_stations: mapping of station name -> StationSchedule (only stations
          that define a non-empty `program_schedule`).
        - skipped_stations: list of station names without `program_schedule`.
        - conflicts: schedule-level conflicts detected during parsing.
    """
    data = json.loads(schedule_path.read_text(encoding="utf-8"))
    streams = data.get("streams", [])

    scheduled: dict[str, StationSchedule] = {}
    skipped: list[str] = []
    conflicts: list[Conflict] = []

    for entry in streams:
        name = str(entry.get("name", "")).strip()
        if not name:
            continue

        raw_programs = entry.get("program_schedule")
        if not raw_programs:
            skipped.append(name)
            continue

        pause_intervals: list[tuple[str, float, float]] = []
        for raw_pause in entry.get("pause_time", []):
            try:
                p_start, p_end, p_cross = parse_time_range(str(raw_pause))
                pause_intervals.append((str(raw_pause), p_start, p_end))
                if p_cross:
                    # Midnight-spanning pause splits into [p_start, 86400] and [0, p_end]
                    pass
            except ValueError as exc:
                conflicts.append(
                    Conflict(
                        code="INVALID_PAUSE_TIME",
                        severity=ConflictSeverity.WARNING,
                        station=name,
                        message=f"Invalid pause_time {raw_pause!r}: {exc}",
                    )
                )

        programs: list[ProgramSlot] = []
        for item in raw_programs:
            prog_name = str(item.get("program_name", "")).strip()
            raw_time = item.get("program_time")

            if isinstance(raw_time, str):
                raw_times: list[object] = [raw_time] if raw_time.strip() else []
            elif isinstance(raw_time, list):
                raw_times = raw_time
            else:
                raw_times = []

            if not prog_name or not raw_times:
                conflicts.append(
                    Conflict(
                        code="INVALID_PROGRAM_ENTRY",
                        severity=ConflictSeverity.ERROR,
                        station=name,
                        message=f"Program entry missing name or time: {item}",
                    )
                )
                continue

            for entry_time in raw_times:
                prog_time = entry_time.strip() if isinstance(entry_time, str) else ""
                if not prog_time:
                    conflicts.append(
                        Conflict(
                            code="INVALID_PROGRAM_ENTRY",
                            severity=ConflictSeverity.ERROR,
                            station=name,
                            program_name=prog_name,
                            message=f"Program '{prog_name}' has invalid or empty time: {item}",
                        )
                    )
                    continue

                start_sec, end_sec, crosses_midnight = parse_time_range(prog_time)
                if crosses_midnight:
                    conflicts.append(
                        Conflict(
                            code="MIDNIGHT_CROSSING_SCHEDULE",
                            severity=ConflictSeverity.ERROR,
                            station=name,
                            program_name=prog_name,
                            message=(
                                f"Program '{prog_name}' ({prog_time}) crosses midnight; "
                                "cross-day stitching requires explicit handling decision."
                            ),
                        )
                    )
                    continue

                slot = ProgramSlot(
                    program_name=prog_name,
                    raw_time=prog_time,
                    start_sec=start_sec,
                    end_sec=end_sec,
                )
                programs.append(slot)

                # Check overlap with station pause_time
                for raw_pause, p_start, p_end in pause_intervals:
                    if p_end <= p_start:
                        overlaps = _intervals_overlap(
                            start_sec, end_sec, p_start, 86400.0
                        ) or _intervals_overlap(start_sec, end_sec, 0.0, p_end)
                    else:
                        overlaps = _intervals_overlap(start_sec, end_sec, p_start, p_end)
                    if overlaps:
                        conflicts.append(
                            Conflict(
                                code="SCHEDULE_IN_PAUSE_TIME",
                                severity=ConflictSeverity.WARNING,
                                station=name,
                                program_name=prog_name,
                                message=(
                                    f"Program '{prog_name}' ({prog_time}) overlaps configured "
                                    f"pause_time '{raw_pause}'. Historical recordings may be missing or partial."
                                ),
                            )
                        )

        # Check pairwise overlaps between programs for the same station
        programs.sort(key=lambda p: (p.start_sec, p.end_sec))
        for i in range(len(programs)):
            for j in range(i + 1, len(programs)):
                a, b = programs[i], programs[j]
                if _intervals_overlap(a.start_sec, a.end_sec, b.start_sec, b.end_sec):
                    conflicts.append(
                        Conflict(
                            code="OVERLAPPING_PROGRAMS",
                            severity=ConflictSeverity.ERROR,
                            station=name,
                            program_name=f"{a.program_name} / {b.program_name}",
                            message=(
                                f"Programs '{a.program_name}' ({a.raw_time}) and "
                                f"'{b.program_name}' ({b.raw_time}) overlap."
                            ),
                        )
                    )

        scheduled[name] = StationSchedule(
            name=name,
            programs=tuple(programs),
            pause_intervals=tuple(pause_intervals),
        )

    return scheduled, skipped, conflicts
