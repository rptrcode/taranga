"""Live station/stage progress table tracker for Colab GPU runs (`logs/colab_progress.txt`).

Keeps the raw console/journalctl stream untouched for debugging while maintaining an
atomically-updated, human-readable ASCII table of every station batch's current stage,
throughput, and timing (`watch -n 2 cat logs/colab_progress.txt`).
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import threading
import time

from app.core.timezone import format_ist_timestamp, now_ist

from .models import ColabBatch

_UPLOAD_WAV_RE = re.compile(r"uploading WAV (\d+)/(\d+)", re.IGNORECASE)
_DONE_ASR_RE = re.compile(r"\[S1/4 ASR\]\s+(\d+)/(\d+)")
_STAGE2_START_RE = re.compile(r"\[stage2-en\]")
_DONE_EN_RE = re.compile(r"\[S2/4 EN\s*\]\s+(\d+)/(\d+)")
_STAGE3_START_RE = re.compile(r"\[stage3-refine-(?:dual|solo)\]")
_DONE_CLN_RE = re.compile(r"\[S3/4 CLN\]\s+(\d+)/(\d+)")
_HEARTBEAT_RE = re.compile(
    r"\[HEARTBT\s*\]\s+([^\s|]+(?:\s*\([^)]*\))?)\s*\|\s*([^|]+)\|\s*vram=([^\s|]+)",
    re.IGNORECASE,
)
_SUMMARY_RE = re.compile(
    r"FINAL SUMMARY\s*\|\s*ASR\([^)]*time=([\d.]+)s\)\s*\|\s*En\([^)]*time=([\d.]+)s\)\s*\|\s*Clean\([^)]*time=([\d.]+)s\)",
    re.IGNORECASE,
)


def _fmt_dur(seconds: float | None) -> str:
    if seconds is None or seconds < 0:
        return "-"
    total = int(round(seconds))
    if total < 60:
        return f"{total}s"
    mins, secs = divmod(total, 60)
    if mins < 60:
        return f"{mins}m{secs:02d}s"
    hrs, mins = divmod(mins, 60)
    return f"{hrs}h{mins:02d}m"


@dataclass
class _BatchRow:
    batch_index: int
    station: str
    total_wavs: int
    stage: str = "Queued"
    progress: str = "-"
    status: str = "Pending"
    started_at: float | None = None
    finished_at: float | None = None


class ColabProgressTracker:
    """Tracks per-station Colab progress and atomically writes an in-place table snapshot."""

    def __init__(
        self,
        batches: list[ColabBatch],
        *,
        session_name: str,
        gpu: str = "pending",
        progress_path: Path | None = None,
    ) -> None:
        self._session_name = session_name
        self._gpu = gpu
        self._endpoint: str | None = None
        self._run_status = "Provisioning"
        self._progress_path = progress_path
        self._lock = threading.Lock()
        self._active_batch_idx: int | None = None
        self._rows: dict[int, _BatchRow] = {
            b.index: _BatchRow(
                batch_index=b.index,
                station=",".join(b.stations) if b.stations else f"batch-{b.index}",
                total_wavs=len(b.wav_items),
            )
            for b in batches
        }
        self._flush()

    def set_gpu(self, gpu: str, *, status: str | None = None) -> None:
        with self._lock:
            self._gpu = gpu
            if status:
                self._run_status = status
            self._flush_locked()

    def set_endpoint(self, endpoint: str | None) -> None:
        with self._lock:
            self._endpoint = endpoint or None
            self._flush_locked()

    def set_run_status(self, status: str) -> None:
        with self._lock:
            self._run_status = status
            self._flush_locked()

    def start_batch(self, batch_index: int) -> None:
        with self._lock:
            self._active_batch_idx = batch_index
            row = self._rows.get(batch_index)
            if row is not None:
                row.started_at = time.monotonic()
                row.stage = "Upload"
                row.progress = f"0/{row.total_wavs} WAVs"
                row.status = "Running"
            self._run_status = f"Batch {batch_index}/{len(self._rows)}"
            self._flush_locked()

    def finish_batch(self, batch_index: int, *, failed: bool = False, note: str | None = None) -> None:
        with self._lock:
            row = self._rows.get(batch_index)
            if row is not None:
                row.finished_at = time.monotonic()
                row.status = "Failed" if failed else "OK"
                if not failed:
                    row.stage = "Done"
                if note:
                    row.progress = note
            if self._active_batch_idx == batch_index:
                self._active_batch_idx = None
            self._flush_locked()

    def feed_line(self, line: str) -> None:
        """Parse one streamed Colab/worker line and refresh the table when meaningful state changes."""
        with self._lock:
            if self._active_batch_idx is None:
                return
            row = self._rows.get(self._active_batch_idx)
            if row is None:
                return

            changed = False
            m_up = _UPLOAD_WAV_RE.search(line)
            if m_up:
                row.stage = "Upload"
                row.progress = f"{m_up.group(1)}/{m_up.group(2)} WAVs"
                changed = True
            elif _DONE_ASR_RE.search(line):
                m = _DONE_ASR_RE.search(line)
                assert m is not None
                row.stage = "Stage 1 ASR"
                row.progress = f"{m.group(1)}/{m.group(2)} WAVs"
                changed = True
            elif _STAGE2_START_RE.search(line):
                if row.stage != "Stage 2 EN":
                    row.stage = "Stage 2 EN"
                    row.progress = "translating..."
                    changed = True
            elif _DONE_EN_RE.search(line):
                m = _DONE_EN_RE.search(line)
                assert m is not None
                row.stage = "Stage 2 EN"
                row.progress = f"{m.group(1)}/{m.group(2)} days"
                changed = True
            elif _STAGE3_START_RE.search(line):
                if row.stage != "Stage 3 CLN":
                    row.stage = "Stage 3 CLN"
                    row.progress = "refining..."
                    changed = True
            elif _DONE_CLN_RE.search(line):
                m = _DONE_CLN_RE.search(line)
                assert m is not None
                row.stage = "Stage 3 CLN"
                row.progress = f"{m.group(1)}/{m.group(2)} days"
                changed = True
            elif _HEARTBEAT_RE.search(line):
                m = _HEARTBEAT_RE.search(line)
                assert m is not None
                batch_tag = m.group(1).strip()
                tok_info = m.group(2).strip()
                vram = m.group(3).strip()
                if "ASR" in batch_tag.upper():
                    row.stage = "Stage 1 ASR"
                row.progress = f"{batch_tag} · {tok_info} · {vram}"
                changed = True
            elif _SUMMARY_RE.search(line):
                m = _SUMMARY_RE.search(line)
                assert m is not None
                asr_s, en_s, cln_s = float(m.group(1)), float(m.group(2)), float(m.group(3))
                row.progress = f"ASR {_fmt_dur(asr_s)} · EN {_fmt_dur(en_s)} · CLN {_fmt_dur(cln_s)}"
                changed = True

            if changed:
                self._flush_locked()

    def render_table(self) -> str:
        with self._lock:
            return self._render_locked()

    def _render_locked(self) -> str:
        now_mono = time.monotonic()
        done_cnt = sum(1 for r in self._rows.values() if r.status == "OK")
        total_cnt = len(self._rows)
        now_str = format_ist_timestamp(now_ist())

        headers = ("Station", "WAVs", "Stage", "Progress", "Elapsed", "Status")
        table_rows: list[tuple[str, str, str, str, str, str]] = []
        for idx in sorted(self._rows):
            r = self._rows[idx]
            elapsed = (
                _fmt_dur((r.finished_at or now_mono) - r.started_at)
                if r.started_at is not None
                else "-"
            )
            table_rows.append((r.station, str(r.total_wavs), r.stage, r.progress, elapsed, r.status))

        widths = [
            max(len(headers[col]), *(len(row[col]) for row in table_rows)) if table_rows else len(headers[col])
            for col in range(len(headers))
        ]

        def _fmt_row(cols: tuple[str, ...]) -> str:
            return " | ".join(cols[i].ljust(widths[i]) for i in range(len(cols)))

        sep = "-+-".join("-" * w for w in widths)
        endpoint_part = f" | Endpoint: {self._endpoint}" if self._endpoint else ""
        lines = [
            f"Colab GPU: {self._gpu} | Session: {self._session_name}{endpoint_part} | Status: {self._run_status} | Batches: {done_cnt}/{total_cnt} | Updated: {now_str}",
            _fmt_row(headers),
            sep,
            *(_fmt_row(row) for row in table_rows),
        ]
        return "\n".join(lines) + "\n"

    def _flush(self) -> None:
        with self._lock:
            self._flush_locked()

    def _flush_locked(self) -> None:
        if self._progress_path is None:
            return
        try:
            self._progress_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._progress_path.with_suffix(".tmp")
            tmp.write_text(self._render_locked(), encoding="utf-8")
            os.replace(tmp, self._progress_path)
        except OSError:
            pass
