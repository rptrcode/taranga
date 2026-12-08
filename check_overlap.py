#!/usr/bin/env python3
"""Read-only check for simultaneous broadcast overlaps between two stations.

Default scope: AIR_Mysuru vs AIR_Dharwad between 09:00 and 11:00.
Does NOT modify, move, or delete any MP3 files.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import numpy as np

# Reuse filename/date parsing from taranga without requiring editable install.
_TARANGA_DIR = Path(__file__).resolve().parent / "taranga"
if str(_TARANGA_DIR) not in sys.path:
    sys.path.insert(0, str(_TARANGA_DIR))

from taranga.audio import probe_duration_sec  # noqa: E402
from taranga.scanner import parse_chunk_start, parse_date_dir  # noqa: E402

DEFAULT_ARCHIVE_DIR = Path("/home/sptr/code/scraper/fm_archive")
SAMPLE_RATE = 8000
FRAME_SAMPLES = 800  # 100 ms -> 10 Hz feature rate


@dataclass(frozen=True)
class AudioChunk:
    path: Path
    day_dir: str
    rec_date: date
    station: str
    start_sec: float
    duration_sec: float

    @property
    def end_sec(self) -> float:
        return self.start_sec + self.duration_sec


def fmt_hms(sec: float) -> str:
    total = int(round(sec))
    return f"{(total // 3600) % 24:02d}:{(total % 3600) // 60:02d}:{total % 60:02d}"


def collect_station_chunks(
    archive_dir: Path,
    station: str,
    window_start_sec: float,
    window_end_sec: float,
    target_date: date | None = None,
) -> dict[date, list[AudioChunk]]:
    """Scan archive_dir for MP3s of `station` overlapping [window_start_sec, window_end_sec]."""
    by_date: dict[date, list[AudioChunk]] = {}
    for day_dir in sorted(archive_dir.iterdir()):
        if not day_dir.is_dir() or day_dir.name in ("organized", "_shared"):
            continue
        rec_date = parse_date_dir(day_dir.name)
        if rec_date is None:
            continue
        if target_date is not None and rec_date != target_date:
            continue

        station_dir = day_dir / station
        if not station_dir.is_dir():
            continue

        for mp3_path in sorted(station_dir.rglob("*.mp3")):
            parsed = parse_chunk_start(mp3_path.name, fallback_date=rec_date)
            if parsed is None:
                continue
            file_date, start_sec, _ = parsed
            try:
                dur = probe_duration_sec(mp3_path)
            except Exception as exc:
                print(f"[WARN] Could not probe {mp3_path}: {exc}", file=sys.stderr)
                continue
            if dur <= 0:
                continue

            chunk = AudioChunk(
                path=mp3_path,
                day_dir=day_dir.name,
                rec_date=file_date,
                station=station,
                start_sec=start_sec,
                duration_sec=dur,
            )
            if max(chunk.start_sec, window_start_sec) < min(chunk.end_sec, window_end_sec):
                by_date.setdefault(rec_date, []).append(chunk)

    for chunks in by_date.values():
        chunks.sort(key=lambda c: c.start_sec)
    return by_date


def decode_pcm_mono(path: Path, offset_sec: float, duration_sec: float) -> np.ndarray:
    """Decode an MP3 slice to 8 kHz mono float32 PCM in memory via ffmpeg."""
    cmd = [
        "ffmpeg",
        "-v",
        "error",
        "-ss",
        f"{max(0.0, offset_sec):.3f}",
        "-t",
        f"{duration_sec:.3f}",
        "-i",
        str(path),
        "-ac",
        "1",
        "-ar",
        str(SAMPLE_RATE),
        "-f",
        "s16le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, check=True)
    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32)
    return samples / 32768.0


def extract_band_features(pcm: np.ndarray) -> np.ndarray:
    """Compute a 10 Hz, 4-band log-energy spectrogram (shape: [n_frames, 4])."""
    n_frames = len(pcm) // FRAME_SAMPLES
    if n_frames < 20:
        return np.empty((0, 4), dtype=np.float32)

    frames = pcm[: n_frames * FRAME_SAMPLES].reshape(n_frames, FRAME_SAMPLES)
    frames = frames * np.hanning(FRAME_SAMPLES).astype(np.float32)
    spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2  # 401 bins, 0..4000 Hz (10 Hz/bin)

    # 4 frequency bands: [50-400 Hz, 400-1200 Hz, 1200-2500 Hz, 2500-3800 Hz]
    bands = np.stack(
        [
            spec[:, 5:40].mean(axis=1),
            spec[:, 40:120].mean(axis=1),
            spec[:, 120:250].mean(axis=1),
            spec[:, 250:380].mean(axis=1),
        ],
        axis=1,
    )
    return np.log1p(bands * 1e6).astype(np.float32)


def _pearson_band_mean(a: np.ndarray, b: np.ndarray) -> float:
    """Mean Pearson correlation across frequency bands for two aligned [N, 4] arrays."""
    a_c = a - a.mean(axis=0, keepdims=True)
    b_c = b - b.mean(axis=0, keepdims=True)
    denom = np.sqrt((a_c ** 2).sum(axis=0) * (b_c ** 2).sum(axis=0))
    valid = denom > 1e-6
    if not np.any(valid):
        return 0.0
    corr = (a_c[:, valid] * b_c[:, valid]).sum(axis=0) / denom[valid]
    return float(corr.mean())


def compare_features(
    feat_a: np.ndarray,
    feat_b: np.ndarray,
    max_lag_sec: float = 45.0,
) -> tuple[float, float, float]:
    """Return (best_similarity, best_lag_sec, matched_window_ratio).

    Positive lag means B is delayed relative to A (B[t + lag] aligns with A[t]).
    """
    n_a, n_b = len(feat_a), len(feat_b)
    if n_a < 50 or n_b < 50:
        return 0.0, 0.0, 0.0

    max_lag = int(round(max_lag_sec * (SAMPLE_RATE / FRAME_SAMPLES)))
    min_overlap = max(50, int(0.4 * min(n_a, n_b)))

    best_score = -1.0
    best_lag = 0

    for lag in range(-max_lag, max_lag + 1):
        a_start = max(0, -lag)
        b_start = max(0, lag)
        length = min(n_a - a_start, n_b - b_start)
        if length < min_overlap:
            continue
        corr = _pearson_band_mean(
            feat_a[a_start : a_start + length],
            feat_b[b_start : b_start + length],
        )
        if corr > best_score:
            best_score = corr
            best_lag = lag

    if best_score < 0:
        return 0.0, 0.0, 0.0

    # Check 10-second windows (100 frames) at best_lag to detect partial vs full relays.
    a_start = max(0, -best_lag)
    b_start = max(0, best_lag)
    length = min(n_a - a_start, n_b - b_start)
    a_al = feat_a[a_start : a_start + length]
    b_al = feat_b[b_start : b_start + length]

    win = 100
    n_wins = length // win
    if n_wins == 0:
        matched_ratio = 1.0 if best_score >= 0.60 else 0.0
    else:
        win_scores = [
            _pearson_band_mean(a_al[i * win : (i + 1) * win], b_al[i * win : (i + 1) * win])
            for i in range(n_wins)
        ]
        matched_ratio = sum(1 for s in win_scores if s >= 0.55) / len(win_scores)

    lag_sec = best_lag * (FRAME_SAMPLES / SAMPLE_RATE)
    return best_score, lag_sec, matched_ratio


def classify_match(similarity: float, matched_ratio: float) -> str:
    if similarity >= 0.65 and matched_ratio >= 0.75:
        return "FULL_MATCH"
    if similarity >= 0.45 or matched_ratio >= 0.25:
        return "PARTIAL_MATCH"
    return "NO_MATCH"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read-only check for overlapping audio between two stations."
    )
    parser.add_argument(
        "--archive",
        type=Path,
        default=DEFAULT_ARCHIVE_DIR,
        help=f"Path to fm_archive root (default: {DEFAULT_ARCHIVE_DIR})",
    )
    parser.add_argument("--station-a", default="AIR_Mysuru", help="First station folder name")
    parser.add_argument("--station-b", default="AIR_Dharwad", help="Second station folder name")
    parser.add_argument("--start-hour", type=float, default=9.0, help="Window start hour (default: 9)")
    parser.add_argument("--end-hour", type=float, default=11.0, help="Window end hour (default: 11)")
    parser.add_argument(
        "--date",
        default=None,
        help="Optional single date in DDMMYY format (default: scan all days)",
    )
    parser.add_argument(
        "--max-lag-sec",
        type=float,
        default=45.0,
        help="Max stream timing offset to search in seconds (default: 45)",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args()

    if not args.archive.is_dir():
        print(f"Error: archive directory not found: {args.archive}", file=sys.stderr)
        return 1

    target_date: date | None = None
    if args.date:
        target_date = parse_date_dir(args.date)
        if target_date is None:
            print(f"Error: invalid --date {args.date!r} (expected DDMMYY)", file=sys.stderr)
            return 1

    win_start = args.start_hour * 3600.0
    win_end = args.end_hour * 3600.0

    chunks_a = collect_station_chunks(args.archive, args.station_a, win_start, win_end, target_date)
    chunks_b = collect_station_chunks(args.archive, args.station_b, win_start, win_end, target_date)

    common_dates = sorted(set(chunks_a) & set(chunks_b))
    if not common_dates:
        print(
            f"No overlapping dates found for {args.station_a} and {args.station_b} "
            f"in {fmt_hms(win_start)}-{fmt_hms(win_end)}."
        )
        return 0

    results = []
    print(
        f"Checking {args.station_a} vs {args.station_b} "
        f"({fmt_hms(win_start)}-{fmt_hms(win_end)}) across {len(common_dates)} day(s)...\n"
    )
    header = (
        f"{'Date':<12} {'Mysuru File':<20} {'Dharwad File':<20} "
        f"{'Overlap':<17} {'Sim':>5} {'Match%':>6} {'Lag(s)':>7} {'Verdict'}"
    )
    print(header)
    print("-" * len(header))

    for rec_date in common_dates:
        for ca in chunks_a[rec_date]:
            for cb in chunks_b[rec_date]:
                ov_start = max(ca.start_sec, cb.start_sec, win_start)
                ov_end = min(ca.end_sec, cb.end_sec, win_end)
                ov_dur = ov_end - ov_start
                if ov_dur < 10.0:
                    continue

                pcm_a = decode_pcm_mono(ca.path, ov_start - ca.start_sec, ov_dur)
                pcm_b = decode_pcm_mono(cb.path, ov_start - cb.start_sec, ov_dur)
                feat_a = extract_band_features(pcm_a)
                feat_b = extract_band_features(pcm_b)

                sim, lag_sec, match_ratio = compare_features(
                    feat_a, feat_b, max_lag_sec=args.max_lag_sec
                )
                verdict = classify_match(sim, match_ratio)

                print(
                    f"{rec_date.isoformat():<12} {ca.path.name:<20} {cb.path.name:<20} "
                    f"{fmt_hms(ov_start)}-{fmt_hms(ov_end):<8} "
                    f"{sim:5.2f} {match_ratio * 100:5.0f}% {lag_sec:+7.1f} {verdict}"
                )
                results.append(
                    {
                        "date": rec_date.isoformat(),
                        "station_a_file": str(ca.path),
                        "station_b_file": str(cb.path),
                        "overlap_start": fmt_hms(ov_start),
                        "overlap_end": fmt_hms(ov_end),
                        "overlap_sec": round(ov_dur, 1),
                        "similarity": round(sim, 3),
                        "matched_window_ratio": round(match_ratio, 3),
                        "lag_sec": round(lag_sec, 1),
                        "verdict": verdict,
                    }
                )

    if args.json_out:
        args.json_out.write_text(json.dumps(results, indent=2), encoding="utf-8")
        print(f"\nSaved JSON report to {args.json_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
