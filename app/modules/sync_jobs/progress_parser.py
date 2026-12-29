"""Pure incremental log-telemetry parser for background sync job progress diagrams."""

from __future__ import annotations

import ast
from pathlib import Path
import re
from typing import Any

from .models import VALID_STAGES

_STAGE_LINE_RE = re.compile(
    r"\b(?:stage|running|starting)\s*[:=\[]?\s*(pull_transcripts|pull|prep|colab|extract)\b",
    re.IGNORECASE,
)
_SKIP_STAGE_RE = re.compile(
    r"\bskipping\s+(pull_transcripts|pull|prep|colab|extract)(?:\s*:\s*(.+))?$",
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
    (
        re.compile(
            r"\[colab\]\s+(?:Provisioning|Creating session|Session READY|Installing|Batch \d+/\d+:\s+uploading)",
            re.IGNORECASE,
        ),
        "colab.provision",
    ),
    (re.compile(r"---\s*Stage 1:|\[asr-group\]|\[done-asr\]|\[S1/4 ASR\]", re.IGNORECASE), "colab.asr"),
    (re.compile(r"\[stage2-en\]|\[done-en\]|\[S2/4 EN\s*\]", re.IGNORECASE), "colab.translate"),
    (
        re.compile(
            r"\[stage3-refine-dual\]|\[stage4-romanize-cpu\]|\[done-clean\]|\[done-rom\]|\[S[34]/4",
            re.IGNORECASE,
        ),
        "colab.refine",
    ),
    (re.compile(r"\[colab\]\s+Downloaded\b|BATCH_DONE\b", re.IGNORECASE), "colab.download"),
)

# Pull patterns
_PULL_DAY_SUMMARY_RE = re.compile(
    r"^pull\s+(\d{6}):\s+(\d+)\s+file\(s\)\s+across\s+(\d+)\s+station\(s\)",
    re.IGNORECASE,
)
_PULL_STATION_START_RE = re.compile(
    r"^pull\s+\[(\d{6})\]\s+([A-Za-z0-9_]+):\s+starting\s+\((\d+)\s+file\(s\)\)",
    re.IGNORECASE,
)
_PULL_STATION_FILE_RE = re.compile(
    r"^pull\s+\[(\d{6})\]\s+([A-Za-z0-9_]+):\s+(\d+)/(\d+)\s+(\S+)",
    re.IGNORECASE,
)
_PULL_STATION_DONE_RE = re.compile(
    r"^pull\s+\[(\d{6})\]\s+([A-Za-z0-9_]+):\s+done\s+\((\d+)\s+file\(s\)\)",
    re.IGNORECASE,
)
_PULL_COMPLETE_RE = re.compile(r"^pull\s+complete:\s+(\d+)\s+files?", re.IGNORECASE)
_PULL_PRUNE_RE = re.compile(r"Cleaning empty remote folder\s+(\S+)", re.IGNORECASE)

# Pull transcripts patterns
_PULL_TRANSCRIPTS_DONE_RE = re.compile(
    r"^pull_transcripts(?:\s+complete|:?\s*done)\s*[:(]?\s*(\d+)\s+(?:transcript\s+)?file\(s\)",
    re.IGNORECASE,
)

# Prep patterns
_PREP_TRANSCODE_SUB_RE = re.compile(r"Converting\s+(\d+)\s+file\(s\)", re.IGNORECASE)
_PREP_ITEM_RE = re.compile(r"^prep\s+\[(\d+)/(\d+)\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_PREP_COMPLETE_RE = re.compile(r"^prep\s+complete:\s+(\d+)\s+WAV\(s\)", re.IGNORECASE)

# Colab patterns
_COLAB_PROVISION_RE = re.compile(r"\[colab\]\s+Provisioning\s+(\S+)\s+runtime\s+\(session=([^)]+)\)", re.IGNORECASE)
_COLAB_BATCH_META_RE = re.compile(
    r"\[colab\]\s+Batch\s+(\d+)/(\d+):\s+uploading\s+metadata\s+\((\d+)\s+files?,\s+([^)]+)\)\s+\+\s+(\d+)\s+WAV\(s\)\s+individually\s+\(stations=(\[[^\]]*\]),\s*dates=(\[[^\]]*\])\)",
    re.IGNORECASE,
)
_COLAB_UPLOAD_WAV_RE = re.compile(
    r"\[colab\]\s+Batch\s+(\d+)/(\d+):\s+uploading\s+WAV\s+(\d+)/(\d+)\s+\(([^,)]+),\s*([^)]+)\)",
    re.IGNORECASE,
)
_COLAB_UPLOAD_RETRY_RE = re.compile(
    r"\[colab\]\s+upload\s+batch\s+(\d+)\s+wav\s+(\d+)\s+failed.*retry\s+(\d+)/(\d+)",
    re.IGNORECASE,
)
_COLAB_STAGE1_DISCOVERED_RE = re.compile(r"Stage\s+1\s+discovered\s+(\d+)\s+\.wav\s+file\(s\)", re.IGNORECASE)
_COLAB_VAD_RE = re.compile(r"\bVAD\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_ASR_GROUP_RE = re.compile(
    r"\[asr-group\]\s+\((\d+)/(\d+)\)\s+(\d+)\s+file\(s\)\s*\|\s*pooled_segments=(\d+)",
    re.IGNORECASE,
)
_COLAB_ASR_HEARTBEAT_RE = re.compile(
    r"\[HEARTBT\s*\]\s+ASR\s+segs=([^\s]+)\s+\([^)]*\)\s*\|\s*([^|]+)\|\s*vram=([^\s|]+)",
    re.IGNORECASE,
)
_COLAB_S1_DONE_RE = re.compile(r"\[S1/4\s+ASR\]\s+(\d+)/(\d+)", re.IGNORECASE)
_COLAB_DONE_ASR_RE = re.compile(r"\[done-asr\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_STAGE15_COMBINED_RE = re.compile(
    r"Stages?\s+2-4\s+discovered\s+(\d+)\s+daily\s+combined",
    re.IGNORECASE,
)
_COLAB_STAGE2_FILE_RE = re.compile(r"\[stage2-en\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_S2_DONE_RE = re.compile(r"\[S2/4\s+EN\s*\]\s+(\d+)/(\d+)", re.IGNORECASE)
_COLAB_DONE_EN_RE = re.compile(r"\[done-en\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_STAGE3_FILE_RE = re.compile(r"\[stage3-refine-dual\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_DONE_CLEAN_RE = re.compile(r"\[done-clean\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_DONE_ROM_RE = re.compile(r"\[done-rom\]\s+([A-Za-z0-9_]+)/(\S+)", re.IGNORECASE)
_COLAB_LLM_HEARTBEAT_RE = re.compile(
    r"\[HEARTBT\s*\]\s+(\d+/\d+)\s+\(bs=\d+\)\s*\|\s*([^|]+)\|\s*vram=([^\s|]+)",
    re.IGNORECASE,
)
_COLAB_LLM_BATCH_RE = re.compile(
    r"\[BATCH\s*\]\s+(\d+/\d+)\s+\([^,]+,\s*chunks=(\d+/\d+)\)",
    re.IGNORECASE,
)
_COLAB_DOWNLOADED_RE = re.compile(r"\[colab\]\s+Downloaded\s+'([^']+)'", re.IGNORECASE)

# Extract & maintenance patterns
_EXTRACT_COMPLETE_RE = re.compile(
    r"^extract\s+complete:\s+(\d+)\s+stations?,\s+(\d+)\s+days?,\s+(\d+)\s+slots?",
    re.IGNORECASE,
)
_MAINT_SKIPPED_RE = re.compile(r"^maintenance:\s+skipped\s+(.+)$", re.IGNORECASE)
_MAINT_PROGRESS_RE = re.compile(
    r"^maintenance\s+(cleanup|combine|tagging)\s+\[([^\]]+)\]\s+([A-Za-z0-9_]+):\s*(.+)$",
    re.IGNORECASE,
)
_MAINT_SUMMARY_RE = re.compile(
    r"^maintenance\s+(cleanup|combine|tagging)\s*:\s*(.+)$",
    re.IGNORECASE,
)

_MAX_STATIONS = 20
_MAX_DATES = 20
_COLAB_BATCH_SUBSTAGES = ("colab.asr", "colab.translate", "colab.refine", "colab.download")


def make_initial_progress(stages: list[str]) -> dict[str, Any]:
    """Create a fresh progress state dictionary for a sync job."""
    ordered = order_stages(stages)
    return {
        "current_stage": ordered[0] if ordered else None,
        "completed_stages": [],
        "skipped_stages": [],
        "current_substage": None,
        "completed_substages": [],
        "substage_detail": None,
        "stage_metrics": {},
    }


def order_stages(stages: list[str]) -> list[str]:
    """Return valid unique stages ordered in canonical pipeline execution order."""
    seen = {str(s).strip().lower() for s in stages}
    return [s for s in VALID_STAGES if s in seen]


def parse_job_log_progress(
    log_path: Path,
    stages: list[str],
    *,
    job_status: str | None = None,
) -> dict[str, Any]:
    """Parse an entire job log file into structured stage/substage progress and telemetry."""
    ordered = order_stages(stages)
    progress = make_initial_progress(ordered)
    if not log_path.is_file():
        return progress
    scan_pos = 0
    while True:
        new_pos, _changed = scan_log_progress(log_path, scan_pos, ordered, progress)
        if new_pos == scan_pos:
            break
        scan_pos = new_pos
    if job_status == "succeeded":
        if progress["current_substage"] and progress["current_substage"] not in progress["completed_substages"]:
            progress["completed_substages"].append(progress["current_substage"])
        skipped_set = set(progress["skipped_stages"])
        progress["completed_stages"] = [s for s in ordered if s not in skipped_set]
        progress["current_stage"] = None
        progress["current_substage"] = None
    return progress


def scan_log_progress(
    log_path: Path,
    scan_pos: int,
    stages: list[str],
    progress: dict[str, Any],
) -> tuple[int, bool]:
    """Scan newly appended log bytes for stage, substage, and structured dynamic telemetry."""
    changed = False
    try:
        with log_path.open("rb") as fh:
            fh.seek(scan_pos)
            chunk = fh.read(65536)
            if not chunk:
                return scan_pos, False
            scan_pos += len(chunk)
    except OSError:
        return scan_pos, False

    text = chunk.decode("utf-8", errors="replace")
    completed_stages: list[str] = progress.setdefault("completed_stages", [])
    skipped_stages: list[str] = progress.setdefault("skipped_stages", [])
    completed_substages: list[str] = progress.setdefault("completed_substages", [])
    stage_metrics: dict[str, dict[str, Any]] = progress.setdefault("stage_metrics", {})

    def _stage_entry(stage_id: str) -> dict[str, Any]:
        entry = stage_metrics.get(stage_id)
        if entry is None:
            entry = {
                "summary": None,
                "detail": None,
                "stations": [],
                "active_stations": [],
                "dates": [],
                "substages": {},
            }
            stage_metrics[stage_id] = entry
        return entry

    def _sub_entry(stage_id: str, sub_id: str) -> dict[str, Any]:
        entry = _stage_entry(stage_id)
        subs: dict[str, dict[str, Any]] = entry.setdefault("substages", {})
        sub = subs.get(sub_id)
        if sub is None:
            sub = {}
            subs[sub_id] = sub
        return sub

    def _set_field(target: dict[str, Any], key: str, value: Any) -> None:
        nonlocal changed
        if target.get(key) != value:
            target[key] = value
            changed = True

    def _add_unique(target: dict[str, Any], key: str, item: str, limit: int) -> None:
        nonlocal changed
        clean = item.strip()
        if not clean:
            return
        lst = target.setdefault(key, [])
        if clean not in lst and len(lst) < limit:
            lst.append(clean)
            changed = True

    def _enter_substage(sub_id: str, detail: str | None) -> None:
        nonlocal changed
        prev = progress.get("current_substage")
        if prev and prev != sub_id and prev not in completed_substages:
            completed_substages.append(prev)
            changed = True
        if prev != sub_id:
            progress["current_substage"] = sub_id
            changed = True
        if detail:
            trimmed = detail[:180]
            if trimmed != progress.get("substage_detail"):
                progress["substage_detail"] = trimmed
                changed = True
            stage_id = sub_id.split(".", 1)[0]
            sub = _sub_entry(stage_id, sub_id)
            _set_field(sub, "detail", trimmed)

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        skip_m = _SKIP_STAGE_RE.search(line)
        if skip_m:
            skipped = skip_m.group(1).lower()
            reason = (skip_m.group(2) or "").strip()
            if skipped in stages and skipped not in skipped_stages:
                skipped_stages.append(skipped)
                changed = True
            if skipped in stages:
                st = _stage_entry(skipped)
                _set_field(st, "summary", "Skipped")
                if reason:
                    _set_field(st, "status_note", reason[:140])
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
                _stage_entry(found)
                changed = True
            continue

        sub_m = _SUBSTAGE_LINE_RE.search(line)
        if sub_m:
            sub_id = sub_m.group(1).lower()
            detail = sub_m.group(2).strip() if sub_m.group(2) else None
            _enter_substage(sub_id, detail)
            if sub_id == "prep.transcode" and detail:
                pm = _PREP_TRANSCODE_SUB_RE.search(detail)
                if pm:
                    total = int(pm.group(1))
                    st = _stage_entry("prep")
                    _set_field(st, "files_total", total)
                    _set_field(st, "files_done", st.get("files_done", 0))
                    _set_field(_sub_entry("prep", "prep.scan"), "summary", f"{total} matched")
                    _set_field(_sub_entry("prep", "prep.transcode"), "total", total)
                    _set_field(_sub_entry("prep", "prep.transcode"), "summary", f"0/{total} WAVs")
                    _set_field(st, "summary", f"0/{total} WAVs")
            elif sub_id == "pull.prune" and detail:
                pr_m = _PULL_PRUNE_RE.search(detail)
                if pr_m:
                    sub = _sub_entry("pull", "pull.prune")
                    done = int(sub.get("done", 0)) + 1
                    _set_field(sub, "done", done)
                    _set_field(sub, "summary", f"{done} pruned")
            continue

        cur_stage = progress.get("current_stage")

        # --- Pull Audio telemetry ---
        if cur_stage == "pull" or line.lower().startswith("pull "):
            if _parse_pull_line(line, _stage_entry, _sub_entry, _set_field, _add_unique):
                if _LIVE_DETAIL_RE.match(line) and line[:180] != progress.get("substage_detail"):
                    progress["substage_detail"] = line[:180]
                    changed = True
                continue

        # --- Pull Transcripts telemetry ---
        pt_m = _PULL_TRANSCRIPTS_DONE_RE.search(line)
        if pt_m:
            count = int(pt_m.group(1))
            st = _stage_entry("pull_transcripts")
            _set_field(st, "files_done", count)
            _set_field(st, "summary", f"{count} file(s)")
            sub = _sub_entry("pull_transcripts", "pull_transcripts.rsync")
            _set_field(sub, "done", count)
            _set_field(sub, "summary", f"{count} .txt")
            _set_field(sub, "detail", f"Synced {count} transcript file(s) from OCI")
            continue

        # --- Prep WAVs telemetry ---
        if cur_stage == "prep" or line.lower().startswith("prep "):
            if _parse_prep_line(line, _stage_entry, _sub_entry, _set_field, _add_unique):
                if _LIVE_DETAIL_RE.match(line) and line[:180] != progress.get("substage_detail"):
                    progress["substage_detail"] = line[:180]
                    changed = True
                continue

        # --- Colab GPU telemetry ---
        if cur_stage == "colab":
            # Detect substage transitions first
            for pat, sub_id in _COLAB_SUBSTAGE_PATTERNS:
                if pat.search(line):
                    # Reset per-batch substages cleanly when a new batch begins uploading
                    if sub_id == "colab.provision" and _COLAB_BATCH_META_RE.search(line):
                        for batch_sub in ("colab.provision", *_COLAB_BATCH_SUBSTAGES):
                            if batch_sub in completed_substages:
                                completed_substages.remove(batch_sub)
                                changed = True
                        progress["current_substage"] = None
                    _enter_substage(sub_id, line)
                    break
            if _parse_colab_line(
                line,
                progress,
                _stage_entry,
                _sub_entry,
                _set_field,
                _add_unique,
            ):
                continue

        # --- Extract & Maintenance telemetry ---
        if cur_stage == "extract" or line.lower().startswith(("extract ", "maintenance")):
            if _parse_extract_line(line, _stage_entry, _sub_entry, _set_field, _add_unique):
                if _LIVE_DETAIL_RE.match(line) and line[:180] != progress.get("substage_detail"):
                    progress["substage_detail"] = line[:180]
                    changed = True
                continue

        if _LIVE_DETAIL_RE.match(line) and line[:180] != progress.get("substage_detail"):
            progress["substage_detail"] = line[:180]
            changed = True

    return scan_pos, changed


def _parse_pull_line(
    line: str,
    _stage_entry: Any,
    _sub_entry: Any,
    _set_field: Any,
    _add_unique: Any,
) -> bool:
    m = _PULL_DAY_SUMMARY_RE.match(line)
    if m:
        day, files_n, stns_n = m.group(1), int(m.group(2)), int(m.group(3))
        st = _stage_entry("pull")
        _add_unique(st, "dates", day, _MAX_DATES)
        total = int(st.get("files_total") or 0) + files_n
        _set_field(st, "files_total", total)
        _set_field(st, "stations_total", max(int(st.get("stations_total") or 0), stns_n))
        _set_field(st, "summary", f"{total} files · {stns_n} stns")
        _set_field(_sub_entry("pull", "pull.discover"), "summary", f"{total} files · {stns_n} stns")
        _set_field(_sub_entry("pull", "pull.transfer"), "total", total)
        return True

    m = _PULL_STATION_START_RE.match(line)
    if m:
        day, station, count = m.group(1), m.group(2), int(m.group(3))
        st = _stage_entry("pull")
        _add_unique(st, "dates", day, _MAX_DATES)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        _add_unique(st, "active_stations", station, _MAX_STATIONS)
        sub = _sub_entry("pull", "pull.transfer")
        _set_field(sub, "detail", f"[{day}] {station}: starting ({count} files)")
        return True

    m = _PULL_STATION_FILE_RE.match(line)
    if m:
        day, station, idx, total, fname = m.group(1), m.group(2), int(m.group(3)), int(m.group(4)), m.group(5)
        st = _stage_entry("pull")
        _add_unique(st, "dates", day, _MAX_DATES)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        _add_unique(st, "active_stations", station, _MAX_STATIONS)
        sub = _sub_entry("pull", "pull.transfer")
        _set_field(sub, "current_item", f"{station}/{fname} ({idx}/{total})")
        _set_field(sub, "detail", f"[{day}] {station}: {idx}/{total} {fname}")
        done_stns = int(st.get("stations_done") or 0)
        tot_stns = int(st.get("stations_total") or len(st.get("stations", [])))
        if tot_stns > 0:
            _set_field(sub, "summary", f"{done_stns}/{tot_stns} stns")
        return True

    m = _PULL_STATION_DONE_RE.match(line)
    if m:
        day, station, count = m.group(1), m.group(2), int(m.group(3))
        st = _stage_entry("pull")
        _add_unique(st, "dates", day, _MAX_DATES)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        active = [s for s in st.get("active_stations", []) if s != station]
        _set_field(st, "active_stations", active)
        done_files = int(st.get("files_done") or 0) + count
        done_stns = int(st.get("stations_done") or 0) + 1
        _set_field(st, "files_done", done_files)
        _set_field(st, "stations_done", done_stns)
        tot_stns = int(st.get("stations_total") or len(st.get("stations", [])))
        sub = _sub_entry("pull", "pull.transfer")
        _set_field(sub, "done", done_files)
        _set_field(sub, "summary", f"{done_files} files · {done_stns}/{tot_stns} stns" if tot_stns else f"{done_files} files")
        _set_field(st, "summary", f"{done_files} files · {done_stns}/{tot_stns} stns" if tot_stns else f"{done_files} files")
        return True

    m = _PULL_COMPLETE_RE.match(line)
    if m:
        count = int(m.group(1))
        st = _stage_entry("pull")
        _set_field(st, "files_done", count)
        _set_field(st, "active_stations", [])
        n_stns = len(st.get("stations", []))
        summary = f"{count} files · {n_stns} stns" if n_stns else f"{count} files"
        _set_field(st, "summary", summary)
        _set_field(st, "detail", line[:180])
        sub = _sub_entry("pull", "pull.transfer")
        _set_field(sub, "done", count)
        if not sub.get("summary"):
            _set_field(sub, "summary", f"{count} files")
        return True

    return False


def _parse_prep_line(
    line: str,
    _stage_entry: Any,
    _sub_entry: Any,
    _set_field: Any,
    _add_unique: Any,
) -> bool:
    m = _PREP_ITEM_RE.match(line)
    if m:
        done, total, station, wav_name = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)
        st = _stage_entry("prep")
        _add_unique(st, "stations", station, _MAX_STATIONS)
        _set_field(st, "active_stations", [station])
        _set_field(st, "files_done", done)
        _set_field(st, "files_total", total)
        stn_label = station.replace("AIR_", "").replace("FM_", "") if len(st.get("stations", [])) == 1 else f"{len(st['stations'])} stns"
        _set_field(st, "summary", f"{done}/{total} WAVs · {stn_label}")
        _set_field(st, "detail", f"Slicing {done}/{total}: {station}/{wav_name}")
        sub = _sub_entry("prep", "prep.transcode")
        _set_field(sub, "done", done)
        _set_field(sub, "total", total)
        _set_field(sub, "current_item", f"{station}/{wav_name}")
        _set_field(sub, "summary", f"{done}/{total} WAVs")
        _set_field(sub, "detail", f"[{done}/{total}] {station}/{wav_name}")
        return True

    m = _PREP_COMPLETE_RE.match(line)
    if m:
        count = int(m.group(1))
        st = _stage_entry("prep")
        _set_field(st, "files_done", count)
        _set_field(st, "active_stations", [])
        n_stns = len(st.get("stations", []))
        if n_stns == 1:
            stn_label = st["stations"][0].replace("AIR_", "").replace("FM_", "")
            summary = f"{count} WAVs · {stn_label}"
        elif n_stns > 1:
            summary = f"{count} WAVs · {n_stns} stns"
        else:
            summary = f"{count} WAVs"
        _set_field(st, "summary", summary)
        _set_field(st, "detail", line[:180])
        sub = _sub_entry("prep", "prep.transcode")
        _set_field(sub, "done", count)
        _set_field(sub, "summary", f"{count} WAVs")
        return True

    return False


def _parse_colab_line(
    line: str,
    progress: dict[str, Any],
    _stage_entry: Any,
    _sub_entry: Any,
    _set_field: Any,
    _add_unique: Any,
) -> bool:
    st = _stage_entry("colab")

    def _batch_prefix() -> str:
        b = st.get("batch")
        bt = st.get("batch_total")
        if b and bt and int(bt) > 1:
            return f"B{b}/{bt} · "
        return ""

    m = _COLAB_PROVISION_RE.search(line)
    if m:
        gpu, session = m.group(1), m.group(2)
        _set_field(st, "gpu", gpu)
        _set_field(st, "session", session)
        _set_field(st, "summary", f"{gpu} · Provisioning")
        sub = _sub_entry("colab", "colab.provision")
        _set_field(sub, "summary", f"Provisioning {gpu}")
        _set_field(sub, "detail", f"Provisioning {gpu} runtime ({session})")
        return True

    if "[colab] Session READY." in line:
        gpu = st.get("gpu") or "GPU"
        sub = _sub_entry("colab", "colab.provision")
        _set_field(sub, "summary", f"{gpu} ready")
        _set_field(sub, "detail", f"{gpu} runtime ready")
        _set_field(st, "summary", f"{gpu} · Ready")
        return True

    if "[colab] Installing runtime packages:" in line:
        sub = _sub_entry("colab", "colab.provision")
        _set_field(sub, "summary", "Installing pkgs")
        _set_field(sub, "detail", line[:180])
        _set_field(st, "summary", f"{st.get('gpu') or 'GPU'} · Installing pkgs")
        return True

    if "Installation Complete" in line:
        sub = _sub_entry("colab", "colab.provision")
        _set_field(sub, "summary", "Packages ready")
        _set_field(sub, "detail", line[:180])
        return True

    m = _COLAB_BATCH_META_RE.search(line)
    if m:
        b_idx, b_tot = int(m.group(1)), int(m.group(2))
        meta_files, meta_size, wav_total = int(m.group(3)), m.group(4).strip(), int(m.group(5))
        parsed_stations = _safe_str_list(m.group(6))
        parsed_dates = _safe_str_list(m.group(7))
        _set_field(st, "batch", b_idx)
        _set_field(st, "batch_total", b_tot)
        _set_field(st, "files_done", 0)
        _set_field(st, "files_total", wav_total)
        _set_field(st, "status_note", None)
        _set_field(st, "active_stations", parsed_stations[:_MAX_STATIONS])
        for s_id in parsed_stations:
            _add_unique(st, "stations", s_id, _MAX_STATIONS)
        for d_id in parsed_dates:
            _add_unique(st, "dates", d_id, _MAX_DATES)
        # Reset per-batch downstream substage metrics when starting a new batch
        for batch_sub in _COLAB_BATCH_SUBSTAGES:
            sub_map = st.get("substages", {})
            if batch_sub in sub_map:
                sub_map[batch_sub] = {}
        prov = _sub_entry("colab", "colab.provision")
        _set_field(prov, "done", 0)
        _set_field(prov, "total", wav_total)
        _set_field(prov, "meta_files", meta_files)
        _set_field(prov, "meta_size", meta_size)
        _set_field(prov, "stations", parsed_stations[:_MAX_STATIONS])
        _set_field(prov, "summary", f"0/{wav_total} WAVs")
        _set_field(
            prov,
            "detail",
            f"Batch {b_idx}/{b_tot}: {meta_files} meta ({meta_size}) + {wav_total} WAVs · {', '.join(parsed_stations)}",
        )
        _set_field(st, "summary", f"{_batch_prefix()}Upload 0/{wav_total} WAVs")
        return True

    m = _COLAB_UPLOAD_WAV_RE.search(line)
    if m:
        b_idx, b_tot = int(m.group(1)), int(m.group(2))
        done, total = int(m.group(3)), int(m.group(4))
        rel_wav, size_str = m.group(5).strip(), m.group(6).strip()
        station = rel_wav.split("/", 1)[0] if "/" in rel_wav else ""
        if station:
            _add_unique(st, "stations", station, _MAX_STATIONS)
            if station not in st.get("active_stations", []):
                _add_unique(st, "active_stations", station, _MAX_STATIONS)
        _set_field(st, "batch", b_idx)
        _set_field(st, "batch_total", b_tot)
        _set_field(st, "files_done", done)
        _set_field(st, "files_total", total)
        _set_field(st, "status_note", None)
        prov = _sub_entry("colab", "colab.provision")
        _set_field(prov, "done", done)
        _set_field(prov, "total", total)
        _set_field(prov, "current_item", f"{rel_wav} ({size_str})")
        _set_field(prov, "summary", f"{done}/{total} WAVs")
        _set_field(prov, "detail", f"Uploading WAV {done}/{total}: {rel_wav} ({size_str})")
        _set_field(st, "summary", f"{_batch_prefix()}Upload {done}/{total} WAVs")
        progress["substage_detail"] = prov["detail"][:180]
        return True

    m = _COLAB_UPLOAD_RETRY_RE.search(line)
    if m:
        wav_idx, retry_i, retry_max = m.group(2), m.group(3), m.group(4)
        note = f"Upload retry {retry_i}/{retry_max} (WAV {wav_idx})"
        _set_field(st, "status_note", note)
        prov = _sub_entry("colab", "colab.provision")
        _set_field(prov, "detail", note)
        return True

    m = _COLAB_STAGE1_DISCOVERED_RE.search(line)
    if m:
        total = int(m.group(1))
        asr = _sub_entry("colab", "colab.asr")
        _set_field(asr, "done", 0)
        _set_field(asr, "total", total)
        _set_field(asr, "summary", f"0/{total} WAVs")
        _set_field(asr, "detail", f"Stage 1 ASR: {total} WAV file(s) queued")
        _set_field(st, "summary", f"{_batch_prefix()}ASR 0/{total} WAVs")
        return True

    m = _COLAB_VAD_RE.search(line)
    if m:
        station, wav = m.group(1), m.group(2)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        asr = _sub_entry("colab", "colab.asr")
        _set_field(asr, "current_item", f"{station}/{wav}")
        _set_field(asr, "detail", f"VAD {station}/{wav}")
        return True

    m = _COLAB_ASR_GROUP_RE.search(line)
    if m:
        g_idx, g_tot, f_cnt, segs = m.group(1), m.group(2), m.group(3), m.group(4)
        asr = _sub_entry("colab", "colab.asr")
        detail = f"ASR group {g_idx}/{g_tot} ({f_cnt} files, {segs} segs)"
        _set_field(asr, "detail", detail)
        progress["substage_detail"] = detail
        return True

    m = _COLAB_ASR_HEARTBEAT_RE.search(line)
    if m:
        segs, tok_info, vram = m.group(1), m.group(2).strip(), m.group(3)
        asr = _sub_entry("colab", "colab.asr")
        detail = f"ASR segs {segs} · {tok_info} · VRAM {vram}"
        _set_field(asr, "detail", detail)
        progress["substage_detail"] = detail
        return True

    m = _COLAB_S1_DONE_RE.search(line)
    if m:
        done, total = int(m.group(1)), int(m.group(2))
        asr = _sub_entry("colab", "colab.asr")
        _set_field(asr, "done", done)
        _set_field(asr, "total", total)
        _set_field(asr, "summary", f"{done}/{total} WAVs")
        _set_field(st, "summary", f"{_batch_prefix()}ASR {done}/{total} WAVs")
        return True

    m = _COLAB_DONE_ASR_RE.search(line)
    if m:
        station, wav = m.group(1), m.group(2)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        asr = _sub_entry("colab", "colab.asr")
        _set_field(asr, "current_item", f"{station}/{wav}")
        return True

    m = _COLAB_STAGE15_COMBINED_RE.search(line)
    if m:
        total = int(m.group(1))
        tr = _sub_entry("colab", "colab.translate")
        _set_field(tr, "total", total)
        _set_field(tr, "done", int(tr.get("done") or 0))
        _set_field(tr, "summary", f"{tr['done']}/{total} days")
        rf = _sub_entry("colab", "colab.refine")
        _set_field(rf, "total", total)
        _set_field(rf, "done", int(rf.get("done") or 0))
        return True

    m = _COLAB_STAGE2_FILE_RE.search(line)
    if m:
        station, fname = m.group(1), m.group(2)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        tr = _sub_entry("colab", "colab.translate")
        _set_field(tr, "current_item", f"{station}/{fname}")
        _set_field(tr, "detail", f"Translating {station}/{fname}")
        return True

    m = _COLAB_S2_DONE_RE.search(line)
    if m:
        done, total = int(m.group(1)), int(m.group(2))
        tr = _sub_entry("colab", "colab.translate")
        _set_field(tr, "done", done)
        _set_field(tr, "total", total)
        _set_field(tr, "summary", f"{done}/{total} days")
        _set_field(st, "summary", f"{_batch_prefix()}English {done}/{total}")
        return True

    m = _COLAB_DONE_EN_RE.search(line)
    if m:
        station, fname = m.group(1), m.group(2)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        tr = _sub_entry("colab", "colab.translate")
        _set_field(tr, "current_item", f"{station}/{fname}")
        return True

    m = _COLAB_STAGE3_FILE_RE.search(line)
    if m:
        station, fname = m.group(1), m.group(2)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        rf = _sub_entry("colab", "colab.refine")
        _set_field(rf, "current_item", f"{station}/{fname}")
        _set_field(rf, "detail", f"Refining {station}/{fname}")
        if rf.get("total"):
            _set_field(rf, "summary", f"{int(rf.get('done') or 0)}/{rf['total']} days")
            _set_field(st, "summary", f"{_batch_prefix()}Refine {int(rf.get('done') or 0)}/{rf['total']}")
        return True

    m = _COLAB_DONE_CLEAN_RE.search(line) or _COLAB_DONE_ROM_RE.search(line)
    if m:
        station, fname = m.group(1), m.group(2)
        _add_unique(st, "stations", station, _MAX_STATIONS)
        rf = _sub_entry("colab", "colab.refine")
        if _COLAB_DONE_CLEAN_RE.search(line):
            done = int(rf.get("done") or 0) + 1
            _set_field(rf, "done", done)
            tot = rf.get("total")
            _set_field(rf, "summary", f"{done}/{tot} days" if tot else f"{done} days")
            _set_field(st, "summary", f"{_batch_prefix()}Refine {done}/{tot}" if tot else f"{_batch_prefix()}Refine {done}")
        _set_field(rf, "current_item", f"{station}/{fname}")
        return True

    m = _COLAB_LLM_HEARTBEAT_RE.search(line)
    if m:
        batch_frac, tok_info, vram = m.group(1), m.group(2).strip(), m.group(3)
        cur_sub = progress.get("current_substage")
        if cur_sub in {"colab.translate", "colab.refine"}:
            sub = _sub_entry("colab", cur_sub)
            detail = f"LLM batch {batch_frac} · {tok_info} · VRAM {vram}"
            _set_field(sub, "detail", detail)
            progress["substage_detail"] = detail
        return True

    m = _COLAB_LLM_BATCH_RE.search(line)
    if m:
        batch_frac, chunks = m.group(1), m.group(2)
        cur_sub = progress.get("current_substage")
        if cur_sub in {"colab.translate", "colab.refine"}:
            sub = _sub_entry("colab", cur_sub)
            detail = f"LLM batch {batch_frac} · chunks {chunks}"
            _set_field(sub, "detail", detail)
            progress["substage_detail"] = detail
        return True

    m = _COLAB_DOWNLOADED_RE.search(line)
    if m:
        remote_path = m.group(1)
        dl = _sub_entry("colab", "colab.download")
        done = int(dl.get("done") or 0) + 1
        b_tot = st.get("batch_total")
        _set_field(dl, "done", done)
        if b_tot:
            _set_field(dl, "total", b_tot)
        _set_field(dl, "current_item", Path(remote_path).name)
        _set_field(dl, "summary", f"{done}/{b_tot} batches" if b_tot and int(b_tot) > 1 else "Downloaded")
        _set_field(dl, "detail", f"Downloaded {Path(remote_path).name}")
        _set_field(st, "summary", f"Downloaded {done}/{b_tot}" if b_tot and int(b_tot) > 1 else "Downloaded")
        return True

    return False


def _parse_extract_line(
    line: str,
    _stage_entry: Any,
    _sub_entry: Any,
    _set_field: Any,
    _add_unique: Any,
) -> bool:
    m = _EXTRACT_COMPLETE_RE.match(line)
    if m:
        stns, days, slots = int(m.group(1)), int(m.group(2)), int(m.group(3))
        st = _stage_entry("extract")
        slot_str = f"{slots / 1000:.1f}k" if slots >= 1000 else str(slots)
        summary = f"{stns} stns · {slot_str} slots"
        _set_field(st, "summary", summary)
        _set_field(st, "detail", f"{stns} stations, {days} days, {slots} slots")
        parse_sub = _sub_entry("extract", "extract.parse")
        _set_field(parse_sub, "summary", f"{stns} stns · {days}d")
        _set_field(parse_sub, "detail", f"Built {stns} station JSONs ({days} days, {slots} slots)")
        return True

    m = _MAINT_SKIPPED_RE.match(line)
    if m:
        reason = m.group(1).strip()
        st = _stage_entry("extract")
        _set_field(st, "status_note", f"Maintenance skipped ({reason})"[:140])
        return True

    m = _MAINT_PROGRESS_RE.match(line)
    if m:
        kind, day, station, rest = m.group(1).lower(), m.group(2), m.group(3), m.group(4).strip()
        sub_id = f"extract.{'tag' if kind == 'tagging' else kind}"
        st = _stage_entry("extract")
        _add_unique(st, "stations", station, _MAX_STATIONS)
        _add_unique(st, "dates", day, _MAX_DATES)
        _set_field(st, "active_stations", [station])
        sub = _sub_entry("extract", sub_id)
        _set_field(sub, "current_item", f"[{day}] {station}")
        _set_field(sub, "detail", f"[{day}] {station}: {rest}"[:180])
        return True

    m = _MAINT_SUMMARY_RE.match(line)
    if m:
        kind, rest = m.group(1).lower(), m.group(2).strip()
        sub_id = f"extract.{'tag' if kind == 'tagging' else kind}"
        sub = _sub_entry("extract", sub_id)
        _set_field(sub, "summary", rest[:40])
        _set_field(sub, "detail", rest[:180])
        return True

    return False


def _safe_str_list(raw: str) -> list[str]:
    try:
        parsed = ast.literal_eval(raw)
        if isinstance(parsed, (list, tuple)):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except (SyntaxError, ValueError):
        pass
    return []
