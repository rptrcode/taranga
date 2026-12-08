"""Plan extractions, source splits/deletions, and conflict checks."""

from __future__ import annotations

from collections import defaultdict
from datetime import date
from pathlib import Path

from .models import (
    ActionKind,
    ClipSlice,
    Conflict,
    ConflictSeverity,
    OrganizePlan,
    PlannedExtraction,
    ProgramSlot,
    SourceChunk,
    SourceDisposition,
    SourceImpact,
    StationSchedule,
)


def format_sec_hms(sec: float) -> str:
    """Format seconds-since-midnight as HH:MM:SS."""
    total = int(round(sec))
    h = (total // 3600) % 24
    m = (total % 3600) // 60
    s = total % 60
    return f"{h:02d}:{m:02d}:{s:02d}"


def format_sec_hhmm(sec: float) -> str:
    """Format seconds-since-midnight as HHMM (rounded to nearest minute if needed)."""
    total_min = int(round(sec / 60.0))
    h = (total_min // 60) % 24
    m = total_min % 60
    return f"{h:02d}{m:02d}"


def build_output_path(
    output_root: Path,
    station: str,
    program: ProgramSlot,
    rec_date: date,
) -> Path:
    """Build target path: <output_root>/<station>/<program_name>/<program_name>_<DDMMYY>_<HHMM|HHMMSS>.mp3."""
    dmy = rec_date.strftime("%d%m%y")
    filename = f"{program.program_name}_{dmy}_{program.start_label}.mp3"
    return output_root / station / program.program_name / filename


def _subtract_intervals(
    total_start: float,
    total_end: float,
    used: list[tuple[float, float]],
) -> list[tuple[float, float]]:
    """Return sorted remaining [start, end] intervals after removing used intervals."""
    if not used:
        return [(total_start, total_end)]

    merged: list[tuple[float, float]] = []
    for s, e in sorted(used):
        if not merged or s > merged[-1][1]:
            merged.append((s, e))
        else:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))

    remaining: list[tuple[float, float]] = []
    cursor = total_start
    for u_s, u_e in merged:
        if u_s > cursor:
            remaining.append((cursor, u_s))
        cursor = max(cursor, u_e)
    if cursor < total_end:
        remaining.append((cursor, total_end))
    return remaining


def _adjust_minute_truncated_starts(
    chunks: list[SourceChunk],
    conflicts: list[Conflict],
    station: str,
    day_dir_name: str,
) -> list[SourceChunk]:
    """Adjust minute-precision chunk start times when the prior FFmpeg segment spilled <60s.

    Because ffmpeg `-strftime 1 %H%M_%d%m%y.mp3` truncates seconds, a 908.33s segment
    starting at 07:30:00 ends at 07:45:08.33 and the immediately following segment gets
    named `0745_DDMMYY.mp3` despite starting at 07:45:08.33 rather than 07:45:00.
    """
    minute_precision_formats = {
        "standard",
        "standard_suffixed",
        "hhmm_only",
        "legacy_station_ddmmyyyy",
    }
    adjusted: list[SourceChunk] = []
    for chunk in chunks:
        if adjusted:
            prev = adjusted[-1]
            spill = prev.end_sec - chunk.start_sec
            # Only treat as a late-cut continuation when `prev` ran long (>900s) and
            # `chunk` is correspondingly shorter so that `prev.end + chunk.dur` lands back
            # on the 15-minute boundary (within 3s). Otherwise `prev` likely had an HLS
            # pre-buffer before its nominal filename minute, so `chunk` stays on-clock.
            expected_realign = abs(chunk.duration_sec - (900.0 - spill)) <= 3.0
            if (
                chunk.filename_format in minute_precision_formats
                and 2.0 < spill < 60.0
                and prev.start_sec < chunk.start_sec
                and prev.duration_sec > 900.0 + 2.0
                and expected_realign
            ):
                conflicts.append(
                    Conflict(
                        code="CLOCK_BOUNDARY_ADJUSTED",
                        severity=ConflictSeverity.INFO,
                        station=station,
                        day_dir=day_dir_name,
                        paths=(prev.path, chunk.path),
                        message=(
                            f"Adjusted {chunk.path.name} start from "
                            f"{format_sec_hms(chunk.start_sec)} to "
                            f"{format_sec_hms(prev.end_sec)} (prior segment {prev.path.name} "
                            f"spilled {spill:.2f}s across minute boundary)"
                        ),
                    )
                )
                chunk = SourceChunk(
                    path=chunk.path,
                    day_dir_name=chunk.day_dir_name,
                    recording_date=chunk.recording_date,
                    station=chunk.station,
                    start_sec=prev.end_sec,
                    duration_sec=chunk.duration_sec,
                    filename_format=chunk.filename_format,
                    is_nested=chunk.is_nested,
                )
        adjusted.append(chunk)
    return adjusted


def create_plan(
    archive_root: Path,
    output_root: Path,
    schedule_path: Path,
    schedules: dict[str, StationSchedule],
    skipped_stations: list[str],
    chunks_by_day_station: dict[tuple[str, str], list[SourceChunk]],
    initial_conflicts: list[Conflict],
    *,
    boundary_tolerance_sec: float = 2.0,
    min_remainder_sec: float = 5.0,
    overwrite: bool = False,
) -> OrganizePlan:
    """Build a complete OrganizePlan without mutating any files."""
    plan = OrganizePlan(
        archive_root=archive_root,
        output_root=output_root,
        schedule_path=schedule_path,
        scheduled_stations=tuple(sorted(schedules.keys())),
        skipped_stations=tuple(skipped_stations),
        conflicts=list(initial_conflicts),
    )

    seen_output_paths: dict[Path, str] = {}

    for (day_dir_name, station), raw_chunks in sorted(chunks_by_day_station.items()):
        sched = schedules.get(station)
        if sched is None:
            continue

        chunks = _adjust_minute_truncated_starts(
            raw_chunks, plan.conflicts, station, day_dir_name
        )

        # Detect overlapping source chunks on the same day & station
        for i in range(len(chunks) - 1):
            curr = chunks[i]
            nxt = chunks[i + 1]
            overlap = curr.end_sec - nxt.start_sec
            if overlap > boundary_tolerance_sec:
                plan.conflicts.append(
                    Conflict(
                        code="SOURCE_OVERLAP",
                        severity=ConflictSeverity.WARNING,
                        station=station,
                        day_dir=day_dir_name,
                        paths=(curr.path, nxt.path),
                        message=(
                            f"Source files overlap by {overlap:.1f}s: "
                            f"{curr.path.name} ({format_sec_hms(curr.start_sec)}-"
                            f"{format_sec_hms(curr.end_sec)}) and "
                            f"{nxt.path.name} ({format_sec_hms(nxt.start_sec)}-"
                            f"{format_sec_hms(nxt.end_sec)})"
                        ),
                    )
                )

        # Map each program onto source chunks
        slices_by_source: dict[Path, list[ClipSlice]] = defaultdict(list)
        whole_move_sources: set[Path] = set()
        day_extractions: list[PlannedExtraction] = []

        # Determine date from directory or chunks
        rec_date = chunks[0].recording_date if chunks else None
        if rec_date is None:
            continue

        for program in sched.programs:
            out_path = build_output_path(output_root, station, program, rec_date)
            if out_path.exists() and not overwrite:
                plan.extractions.append(
                    PlannedExtraction(
                        station=station,
                        day_dir_name=day_dir_name,
                        recording_date=rec_date,
                        program=program,
                        kind=ActionKind.SKIP_EXISTING,
                        output_path=out_path,
                        slices=(),
                        coverage_sec=0.0,
                        expected_sec=program.duration_sec,
                        missing_intervals=(),
                    )
                )
                plan.conflicts.append(
                    Conflict(
                        code="OUTPUT_ALREADY_EXISTS",
                        severity=ConflictSeverity.INFO,
                        station=station,
                        day_dir=day_dir_name,
                        program_name=program.program_name,
                        paths=(out_path,),
                        message=f"Skipping existing output file: {out_path}",
                    )
                )
                continue

            slices: list[ClipSlice] = []
            missing_intervals: list[tuple[float, float]] = []
            cursor = program.start_sec

            for chunk in chunks:
                if chunk.end_sec <= cursor:
                    continue
                if chunk.start_sec >= program.end_sec:
                    break

                # Ignore tiny trailing overlap slivers from a prior chunk
                avail_end = min(chunk.end_sec, program.end_sec)
                if avail_end - cursor < boundary_tolerance_sec and chunk.start_sec < cursor:
                    continue

                if chunk.start_sec > cursor:
                    gap = chunk.start_sec - cursor
                    if gap > boundary_tolerance_sec:
                        missing_intervals.append((cursor, chunk.start_sec))
                    slice_t_start = chunk.start_sec
                else:
                    slice_t_start = cursor

                slice_t_end = min(chunk.end_sec, program.end_sec)
                if slice_t_end - slice_t_start <= 0.0:
                    continue

                offset_start = slice_t_start - chunk.start_sec
                offset_end = slice_t_end - chunk.start_sec
                slices.append(
                    ClipSlice(
                        source=chunk,
                        offset_start_sec=offset_start,
                        offset_end_sec=offset_end,
                        timeline_start_sec=slice_t_start,
                        timeline_end_sec=slice_t_end,
                    )
                )
                cursor = slice_t_end

            if program.end_sec - cursor > boundary_tolerance_sec:
                missing_intervals.append((cursor, program.end_sec))

            out_path = build_output_path(output_root, station, program, rec_date)
            coverage_sec = sum(s.duration_sec for s in slices)

            if not slices:
                plan.extractions.append(
                    PlannedExtraction(
                        station=station,
                        day_dir_name=day_dir_name,
                        recording_date=rec_date,
                        program=program,
                        kind=ActionKind.SKIP_MISSING,
                        output_path=out_path,
                        slices=(),
                        coverage_sec=0.0,
                        expected_sec=program.duration_sec,
                        missing_intervals=((program.start_sec, program.end_sec),),
                    )
                )
                plan.conflicts.append(
                    Conflict(
                        code="MISSING_AUDIO",
                        severity=ConflictSeverity.INFO,
                        station=station,
                        day_dir=day_dir_name,
                        program_name=program.program_name,
                        message=(
                            f"No source audio found for '{program.program_name}' "
                            f"({program.raw_time})"
                        ),
                    )
                )
                continue

            if out_path in seen_output_paths:
                plan.conflicts.append(
                    Conflict(
                        code="OUTPUT_PATH_COLLISION",
                        severity=ConflictSeverity.ERROR,
                        station=station,
                        day_dir=day_dir_name,
                        program_name=program.program_name,
                        paths=(out_path,),
                        message=(
                            f"Multiple extractions target the same output path {out_path} "
                            f"(previously claimed by {seen_output_paths[out_path]})"
                        ),
                    )
                )
            else:
                seen_output_paths[out_path] = f"{day_dir_name}/{station}/{program.program_name}"

            if out_path.exists():
                plan.conflicts.append(
                    Conflict(
                        code="OUTPUT_ALREADY_EXISTS",
                        severity=ConflictSeverity.WARNING,
                        station=station,
                        day_dir=day_dir_name,
                        program_name=program.program_name,
                        paths=(out_path,),
                        message=f"Target output file already exists: {out_path}",
                    )
                )

            if missing_intervals:
                gap_str = ", ".join(
                    f"{format_sec_hms(a)}-{format_sec_hms(b)}" for a, b in missing_intervals
                )
                plan.conflicts.append(
                    Conflict(
                        code="PARTIAL_COVERAGE",
                        severity=ConflictSeverity.WARNING,
                        station=station,
                        day_dir=day_dir_name,
                        program_name=program.program_name,
                        paths=tuple(s.source.path for s in slices),
                        message=(
                            f"Partial audio for '{program.program_name}' ({program.raw_time}): "
                            f"got {coverage_sec:.1f}s / {program.duration_sec:.0f}s; "
                            f"missing {gap_str}"
                        ),
                    )
                )

            if len(slices) == 1:
                only = slices[0]
                head_unused = only.offset_start_sec
                tail_unused = only.source.duration_sec - only.offset_end_sec
                if head_unused <= boundary_tolerance_sec and tail_unused <= boundary_tolerance_sec:
                    kind = ActionKind.MOVE_WHOLE
                else:
                    kind = ActionKind.SPLIT_EXTRACT
            else:
                kind = ActionKind.MERGE_MULTI

            extraction = PlannedExtraction(
                station=station,
                day_dir_name=day_dir_name,
                recording_date=rec_date,
                program=program,
                kind=kind,
                output_path=out_path,
                slices=tuple(slices),
                coverage_sec=coverage_sec,
                expected_sec=program.duration_sec,
                missing_intervals=tuple(missing_intervals),
            )
            day_extractions.append(extraction)
            for s in slices:
                slices_by_source[s.source.path].append(s)

        # If a source chunk is referenced by multiple programs (e.g. overlapping schedules),
        # MOVE_WHOLE is unsafe -> downgrade to SPLIT_EXTRACT.
        for idx, ext in enumerate(day_extractions):
            if ext.kind == ActionKind.MOVE_WHOLE:
                src_path = ext.slices[0].source.path
                if len(slices_by_source[src_path]) > 1:
                    day_extractions[idx] = PlannedExtraction(
                        station=ext.station,
                        day_dir_name=ext.day_dir_name,
                        recording_date=ext.recording_date,
                        program=ext.program,
                        kind=ActionKind.SPLIT_EXTRACT,
                        output_path=ext.output_path,
                        slices=ext.slices,
                        coverage_sec=ext.coverage_sec,
                        expected_sec=ext.expected_sec,
                        missing_intervals=ext.missing_intervals,
                    )
                else:
                    whole_move_sources.add(src_path)

        plan.extractions.extend(day_extractions)

        # Compute source file impacts (move / split / delete)
        chunk_by_path = {c.path: c for c in chunks}
        for src_path in sorted(slices_by_source.keys()):
            chunk = chunk_by_path[src_path]
            if src_path in whole_move_sources:
                plan.source_impacts.append(
                    SourceImpact(
                        source=chunk,
                        disposition=SourceDisposition.MOVE_TO_OUTPUT,
                        reason="Complete single file matches scheduled program",
                    )
                )
                continue

            used = [(s.offset_start_sec, s.offset_end_sec) for s in slices_by_source[src_path]]
            raw_remainders = _subtract_intervals(0.0, chunk.duration_sec, used)

            kept: list[tuple[float, float, Path]] = []
            dropped = 0.0
            for r_start, r_end in raw_remainders:
                rem_len = r_end - r_start
                if rem_len < min_remainder_sec:
                    dropped += rem_len
                    continue

                if r_start <= boundary_tolerance_sec:
                    rem_path = chunk.path
                else:
                    new_hhmm = format_sec_hhmm(chunk.start_sec + r_start)
                    dmy = chunk.recording_date.strftime("%d%m%y")
                    rem_path = chunk.path.parent / f"{new_hhmm}_{dmy}.mp3"
                    if rem_path != chunk.path and rem_path.exists():
                        plan.conflicts.append(
                            Conflict(
                                code="REMAINDER_NAME_COLLISION",
                                severity=ConflictSeverity.WARNING,
                                station=station,
                                day_dir=day_dir_name,
                                paths=(chunk.path, rem_path),
                                message=(
                                    f"Splitting {chunk.path.name} would name remainder "
                                    f"{rem_path.name}, which already exists."
                                ),
                            )
                        )
                kept.append((r_start, r_end, rem_path))

            if not kept:
                plan.source_impacts.append(
                    SourceImpact(
                        source=chunk,
                        disposition=SourceDisposition.DELETE_EXHAUSTED,
                        dropped_tail_sec=dropped,
                        reason=(
                            f"Remaining audio ({dropped:.2f}s) below "
                            f"min_remainder_sec ({min_remainder_sec:.1f}s)"
                            if dropped > 0
                            else "100% of source audio extracted into output(s)"
                        ),
                    )
                )
            else:
                plan.source_impacts.append(
                    SourceImpact(
                        source=chunk,
                        disposition=SourceDisposition.SPLIT_KEEP_REMAINDER,
                        kept_intervals=tuple(kept),
                        dropped_tail_sec=dropped,
                        reason="Unscheduled portion(s) preserved after cropping",
                    )
                )

    return plan
