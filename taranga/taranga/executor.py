"""Report formatting and safe dry-run / apply execution for OrganizePlan."""

from __future__ import annotations

import os
import shutil
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .audio import (
    extract_and_merge_segments,
    extract_segment,
    require_ffmpeg_tools,
)
from .models import (
    ActionKind,
    ConflictSeverity,
    OrganizePlan,
    SourceDisposition,
)


def _rel(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root))
    except ValueError:
        return str(path)


def format_plan_report(
    plan: OrganizePlan,
    dry_run: bool = True,
    *,
    copy_only: bool = False,
) -> str:
    """Render a clear human-readable report of planned actions, impacts, and conflicts."""
    lines: list[str] = []
    if dry_run:
        mode_label = (
            "DRY RUN (copy-only, originals retained)"
            if copy_only
            else "DRY RUN (no files modified)"
        )
    else:
        mode_label = "APPLY (copy-only, originals retained)" if copy_only else "APPLY"
    lines.append(f"=== Taranga [{mode_label}] ===")
    lines.append(f"Schedule : {plan.schedule_path}")
    lines.append(f"Archive  : {plan.archive_root}")
    lines.append(f"Output   : {plan.output_root}")
    lines.append(
        f"Scheduled stations : {', '.join(plan.scheduled_stations) or '(none)'}"
    )
    lines.append(
        f"Skipped stations   : {', '.join(plan.skipped_stations) or '(none)'}"
    )
    lines.append("")

    action_counts = Counter(e.kind.value for e in plan.extractions)
    impact_counts = Counter(i.disposition.value for i in plan.source_impacts)
    conflict_counts = Counter(c.severity.value for c in plan.conflicts)

    lines.append("--- Summary ---")
    lines.append(
        "Planned extractions: "
        f"move_whole={action_counts[ActionKind.MOVE_WHOLE.value]}, "
        f"split_extract={action_counts[ActionKind.SPLIT_EXTRACT.value]}, "
        f"merge_multi={action_counts[ActionKind.MERGE_MULTI.value]}, "
        f"skip_missing={action_counts[ActionKind.SKIP_MISSING.value]}, "
        f"skip_existing={action_counts[ActionKind.SKIP_EXISTING.value]}"
    )
    if copy_only:
        lines.append(
            "Original files impacted: moved=0, split_kept=0, deleted=0 (copy-only mode)"
        )
    else:
        lines.append(
            "Original files impacted: "
            f"moved={impact_counts[SourceDisposition.MOVE_TO_OUTPUT.value]}, "
            f"split_kept={impact_counts[SourceDisposition.SPLIT_KEEP_REMAINDER.value]}, "
            f"deleted={impact_counts[SourceDisposition.DELETE_EXHAUSTED.value]}"
        )
    lines.append(
        "Conflicts/Notices: "
        f"error={conflict_counts[ConflictSeverity.ERROR.value]}, "
        f"warning={conflict_counts[ConflictSeverity.WARNING.value]}, "
        f"info={conflict_counts[ConflictSeverity.INFO.value]}"
    )
    lines.append("")

    lines.append("--- Planned Output Files ---")
    for ext in plan.extractions:
        out_rel = _rel(ext.output_path, plan.archive_root)
        if ext.kind == ActionKind.SKIP_MISSING:
            lines.append(
                f"[SKIP_MISSING] {ext.day_dir_name}/{ext.station} | "
                f"{ext.program.program_name} ({ext.program.raw_time}) -> no source audio"
            )
            continue
        if ext.kind == ActionKind.SKIP_EXISTING:
            lines.append(
                f"[SKIP_EXISTING] {out_rel} (already exists; pass --overwrite to replace)"
            )
            continue

        slice_desc = " + ".join(
            f"{_rel(s.source.path, plan.archive_root)}"
            f"[{s.offset_start_sec:.2f}s->{s.offset_end_sec:.2f}s]"
            for s in ext.slices
        )
        partial_note = (
            f" (PARTIAL: {ext.coverage_sec:.1f}s/{ext.expected_sec:.0f}s)"
            if ext.missing_intervals
            else f" ({ext.coverage_sec:.1f}s)"
        )
        action_tag = "COPY_WHOLE" if (copy_only and ext.kind == ActionKind.MOVE_WHOLE) else ext.kind.value.upper()
        lines.append(
            f"[{action_tag}] {out_rel}{partial_note}\n"
            f"    <- {slice_desc}"
        )
    lines.append("")

    lines.append("--- Impacted Original Files ---")
    if copy_only:
        lines.append("(none - copy-only mode; original files are retained untouched)")
    else:
        for imp in plan.source_impacts:
            src_rel = _rel(imp.source.path, plan.archive_root)
            if imp.disposition == SourceDisposition.MOVE_TO_OUTPUT:
                lines.append(f"[MOVE]   {src_rel} (moved & renamed to organized/)")
            elif imp.disposition == SourceDisposition.DELETE_EXHAUSTED:
                lines.append(f"[DELETE] {src_rel} ({imp.reason})")
            else:
                kept_desc = ", ".join(
                    f"{_rel(rem_p, plan.archive_root)} [{rs:.2f}s->{re_:.2f}s, {re_-rs:.2f}s]"
                    for rs, re_, rem_p in imp.kept_intervals
                )
                drop_note = (
                    f" (dropped {imp.dropped_tail_sec:.2f}s tail)"
                    if imp.dropped_tail_sec > 0
                    else ""
                )
                lines.append(f"[SPLIT]  {src_rel} -> {kept_desc}{drop_note}")
    lines.append("")

    lines.append("--- Conflicts & Anomalies ---")
    if not plan.conflicts:
        lines.append("(none)")
    else:
        for c in plan.conflicts:
            loc = "/".join(x for x in (c.day_dir, c.station, c.program_name) if x)
            prefix = f"[{c.severity.value.upper()}][{c.code}]"
            if loc:
                lines.append(f"{prefix} ({loc}) {c.message}")
            else:
                lines.append(f"{prefix} {c.message}")
    lines.append("")

    lines.append("--- Corrupt Files to Delete ---")
    if not plan.corrupt_files:
        lines.append("(none)")
    else:
        for cf in sorted(plan.corrupt_files):
            size = cf.stat().st_size if cf.exists() else -1
            lines.append(f"[DELETE_CORRUPT] {_rel(cf, plan.archive_root)} ({size} bytes)")

    return "\n".join(lines)


def plan_to_dict(plan: OrganizePlan) -> dict:
    """Serialize OrganizePlan to a JSON-compatible dictionary."""
    return {
        "schedule_path": str(plan.schedule_path),
        "archive_root": str(plan.archive_root),
        "output_root": str(plan.output_root),
        "scheduled_stations": list(plan.scheduled_stations),
        "skipped_stations": list(plan.skipped_stations),
        "extractions": [
            {
                "station": e.station,
                "day_dir": e.day_dir_name,
                "date": e.recording_date.isoformat(),
                "program_name": e.program.program_name,
                "program_time": e.program.raw_time,
                "kind": e.kind.value,
                "output_path": str(e.output_path),
                "coverage_sec": round(e.coverage_sec, 3),
                "expected_sec": round(e.expected_sec, 3),
                "missing_intervals": [
                    [round(a, 3), round(b, 3)] for a, b in e.missing_intervals
                ],
                "slices": [
                    {
                        "source": str(s.source.path),
                        "offset_start_sec": round(s.offset_start_sec, 3),
                        "offset_end_sec": round(s.offset_end_sec, 3),
                    }
                    for s in e.slices
                ],
            }
            for e in plan.extractions
        ],
        "source_impacts": [
            {
                "source": str(i.source.path),
                "disposition": i.disposition.value,
                "kept_intervals": [
                    {
                        "start_sec": round(a, 3),
                        "end_sec": round(b, 3),
                        "path": str(p),
                    }
                    for a, b, p in i.kept_intervals
                ],
                "dropped_tail_sec": round(i.dropped_tail_sec, 3),
                "reason": i.reason,
            }
            for i in plan.source_impacts
        ],
        "conflicts": [
            {
                "code": c.code,
                "severity": c.severity.value,
                "station": c.station,
                "day_dir": c.day_dir,
                "program_name": c.program_name,
                "message": c.message,
                "paths": [str(p) for p in c.paths],
            }
            for c in plan.conflicts
        ],
    }


def apply_plan(
    plan: OrganizePlan,
    *,
    bitrate: str = "192k",
    sample_rate: int = 44100,
    channels: int = 2,
    allow_warnings: bool = True,
    copy_only: bool = False,
    progress_interval_sec: float | None = 60.0,
    max_workers: int | None = None,
) -> None:
    """Execute the OrganizePlan on disk.

    When `copy_only=True`, extracts/copies scheduled windows into `output_root`
    without moving, splitting, renaming, or deleting any original source files.

    Raises RuntimeError if error-level conflicts exist.
    """
    errors = [c for c in plan.conflicts if c.severity == ConflictSeverity.ERROR]
    if errors:
        raise RuntimeError(
            f"Aborting apply: {len(errors)} error-level conflict(s) present. "
            "Resolve conflicts or review dry-run report first."
        )
    if not allow_warnings:
        warnings = [c for c in plan.conflicts if c.severity == ConflictSeverity.WARNING]
        if warnings:
            raise RuntimeError(
                f"Aborting apply: {len(warnings)} warning-level conflict(s) present."
            )

    ffmpeg_bin, _ = require_ffmpeg_tools()

    # Step 1: Extract all cropped/merged outputs (and copy whole matches in copy_only mode)
    # before altering any source files.
    active_extractions = [
        e
        for e in plan.extractions
        if (e.kind == ActionKind.MOVE_WHOLE and copy_only)
        or e.kind in (ActionKind.SPLIT_EXTRACT, ActionKind.MERGE_MULTI)
    ]
    total_ext = len(active_extractions)
    resolved_workers = (
        max(1, max_workers) if max_workers is not None else min(4, os.cpu_count() or 2)
    )
    apply_start_ts = time.monotonic()
    last_apply_ts = apply_start_ts
    if progress_interval_sec is not None and total_ext > 0:
        print(
            f"[apply] Extracting {total_ext} output file(s) (workers={resolved_workers})...",
            flush=True,
        )

    def _run_one_extraction(ext) -> Path:
        if ext.kind == ActionKind.MOVE_WHOLE and copy_only:
            src_path = ext.slices[0].source.path
            ext.output_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(src_path), str(ext.output_path))
        elif ext.kind in (ActionKind.SPLIT_EXTRACT, ActionKind.MERGE_MULTI):
            segs = [
                (s.source.path, s.offset_start_sec, s.offset_end_sec)
                for s in ext.slices
            ]
            extract_and_merge_segments(
                segs,
                ext.output_path,
                ffmpeg_bin=ffmpeg_bin,
                bitrate=bitrate,
                sample_rate=sample_rate,
                channels=channels,
            )
        return ext.output_path

    if total_ext > 0:
        with ThreadPoolExecutor(max_workers=resolved_workers) as executor:
            futures = [executor.submit(_run_one_extraction, ext) for ext in active_extractions]
            for done_idx, fut in enumerate(as_completed(futures), start=1):
                out_path = fut.result()
                if (
                    progress_interval_sec is not None
                    and (time.monotonic() - last_apply_ts) >= progress_interval_sec
                ):
                    now_ts = time.monotonic()
                    elapsed = int(now_ts - apply_start_ts)
                    print(
                        f"[apply] Progress: {done_idx}/{total_ext} file(s) extracted "
                        f"(last: {out_path.name}, elapsed: {elapsed}s)",
                        flush=True,
                    )
                    last_apply_ts = now_ts

    if progress_interval_sec is not None and total_ext > 0:
        elapsed = time.monotonic() - apply_start_ts
        print(
            f"[apply] Completed {total_ext} extraction(s) in {elapsed:.1f}s.",
            flush=True,
        )

    if copy_only:
        return

    # Step 2: Apply source impacts (splits, deletes, whole moves).
    move_map = {
        ext.slices[0].source.path: ext.output_path
        for ext in plan.extractions
        if ext.kind == ActionKind.MOVE_WHOLE
    }

    for imp in plan.source_impacts:
        src_path = imp.source.path
        if imp.disposition == SourceDisposition.MOVE_TO_OUTPUT:
            dst_path = move_map[src_path]
            dst_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src_path), str(dst_path))
        elif imp.disposition == SourceDisposition.DELETE_EXHAUSTED:
            src_path.unlink(missing_ok=True)
        elif imp.disposition == SourceDisposition.SPLIT_KEEP_REMAINDER:
            temp_dir = Path(tempfile.mkdtemp(prefix="fm_org_split_"))
            try:
                staged: list[tuple[Path, Path]] = []
                for idx, (r_start, r_end, target_path) in enumerate(imp.kept_intervals):
                    tmp_file = temp_dir / f"rem_{idx}.mp3"
                    extract_segment(
                        src_path,
                        tmp_file,
                        r_start,
                        r_end,
                        ffmpeg_bin=ffmpeg_bin,
                        bitrate=bitrate,
                        sample_rate=sample_rate,
                        channels=channels,
                    )
                    staged.append((tmp_file, target_path))

                # All remainders rendered cleanly; replace original
                src_path.unlink(missing_ok=True)
                for tmp_file, target_path in staged:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(tmp_file), str(target_path))
            finally:
                shutil.rmtree(temp_dir, ignore_errors=True)

    # Step 3: Delete corrupt/unreadable source files.
    for corrupt_path in plan.corrupt_files:
        corrupt_path.unlink(missing_ok=True)
