"""FFprobe and FFmpeg helpers for probing, cropping, splitting, and merging MP3s."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path


def require_ffmpeg_tools() -> tuple[str, str]:
    """Return (ffmpeg_bin, ffprobe_bin) or raise if either is missing."""
    ffmpeg_bin = shutil.which("ffmpeg")
    ffprobe_bin = shutil.which("ffprobe")
    if not ffmpeg_bin or not ffprobe_bin:
        raise RuntimeError(
            "Both 'ffmpeg' and 'ffprobe' must be installed and available on PATH."
        )
    return ffmpeg_bin, ffprobe_bin


def probe_duration_sec(audio_path: Path, ffprobe_bin: str | None = None) -> float:
    """Return duration in seconds for an MP3 file using ffprobe."""
    if ffprobe_bin is None:
        _, ffprobe_bin = require_ffmpeg_tools()

    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(audio_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = proc.stderr.strip() or f"ffprobe exited with code {proc.returncode}"
        raise ValueError(err)

    raw = proc.stdout.strip()
    try:
        dur = float(raw)
    except ValueError as exc:
        raise ValueError(f"Unparseable duration {raw!r}") from exc

    if dur <= 0:
        raise ValueError(f"Non-positive duration {dur:.3f}s")
    return dur


def run_ffmpeg(ffmpeg_bin: str, args: list[str]) -> None:
    """Run an FFmpeg command and raise RuntimeError on non-zero exit."""
    proc = subprocess.run(
        [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error", *args],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg failed: {proc.stderr.strip()}")


def extract_segment(
    src_path: Path,
    dst_path: Path,
    start_sec: float,
    end_sec: float,
    *,
    ffmpeg_bin: str | None = None,
    bitrate: str = "192k",
    sample_rate: int = 44100,
    channels: int = 2,
) -> None:
    """Crop [start_sec, end_sec] from src_path into dst_path (normalized MP3)."""
    if ffmpeg_bin is None:
        ffmpeg_bin, _ = require_ffmpeg_tools()

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = dst_path.with_suffix(".tmp.mp3")
    try:
        run_ffmpeg(
            ffmpeg_bin,
            [
                "-ss",
                f"{start_sec:.6f}",
                "-to",
                f"{end_sec:.6f}",
                "-i",
                str(src_path),
                "-vn",
                "-ac",
                str(channels),
                "-ar",
                str(sample_rate),
                "-c:a",
                "libmp3lame",
                "-b:a",
                bitrate,
                str(tmp_out),
            ],
        )
        tmp_out.replace(dst_path)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)


def extract_and_merge_segments(
    segments: list[tuple[Path, float, float]],
    dst_path: Path,
    *,
    ffmpeg_bin: str | None = None,
    bitrate: str = "192k",
    sample_rate: int = 44100,
    channels: int = 2,
) -> None:
    """Crop multiple (src_path, start_sec, end_sec) slices and concat into dst_path."""
    if not segments:
        raise ValueError("Cannot merge empty segment list.")
    if ffmpeg_bin is None:
        ffmpeg_bin, _ = require_ffmpeg_tools()

    if len(segments) == 1:
        src, start_s, end_s = segments[0]
        extract_segment(
            src,
            dst_path,
            start_s,
            end_s,
            ffmpeg_bin=ffmpeg_bin,
            bitrate=bitrate,
            sample_rate=sample_rate,
            channels=channels,
        )
        return

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    temp_dir = Path(tempfile.mkdtemp(prefix="fm_org_merge_"))
    tmp_merged = dst_path.with_suffix(".tmp.mp3")
    part_paths: list[Path] = []
    try:
        for idx, (src_path, start_s, end_s) in enumerate(segments, start=1):
            part = temp_dir / f"part_{idx:04d}.mp3"
            extract_segment(
                src_path,
                part,
                start_s,
                end_s,
                ffmpeg_bin=ffmpeg_bin,
                bitrate=bitrate,
                sample_rate=sample_rate,
                channels=channels,
            )
            part_paths.append(part)

        concat_file = temp_dir / "concat_list.txt"
        lines = [
            "file '" + str(p.resolve()).replace("'", "'\\''") + "'"
            for p in part_paths
        ]
        concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

        run_ffmpeg(
            ffmpeg_bin,
            [
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_file),
                "-c",
                "copy",
                str(tmp_merged),
            ],
        )
        tmp_merged.replace(dst_path)
    finally:
        if tmp_merged.exists():
            tmp_merged.unlink(missing_ok=True)
        shutil.rmtree(temp_dir, ignore_errors=True)


@dataclass(frozen=True)
class WavConversionSummary:
    """Summary counts from batch MP3-to-WAV conversion."""

    converted: int
    skipped: int
    failed: int


def convert_mp3_to_wav(
    src_path: Path,
    dst_path: Path,
    *,
    ffmpeg_bin: str | None = None,
    sample_rate: int = 16000,
    channels: int = 1,
) -> float:
    """Convert an MP3 file to PCM WAV using ffmpeg and return duration in seconds."""
    if ffmpeg_bin is None:
        ffmpeg_bin, _ = require_ffmpeg_tools()

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = dst_path.with_suffix(".tmp.wav")
    try:
        run_ffmpeg(
            ffmpeg_bin,
            [
                "-i",
                str(src_path),
                "-vn",
                "-ac",
                str(channels),
                "-ar",
                str(sample_rate),
                "-c:a",
                "pcm_s16le",
                str(tmp_out),
            ],
        )
        tmp_out.replace(dst_path)
    finally:
        if tmp_out.exists():
            tmp_out.unlink(missing_ok=True)

    return probe_duration_sec(dst_path)


def convert_directory_mp3_to_wav(
    input_dir: Path,
    output_dir: Path | None = None,
    *,
    sample_rate: int = 16000,
    channels: int = 1,
    recursive: bool = False,
    max_workers: int | None = None,
) -> WavConversionSummary:
    """Batch-convert MP3 files in input_dir to 16 kHz mono WAVs in parallel, skipping existing outputs."""
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input directory not found: {input_dir}")

    ffmpeg_bin, ffprobe_bin = require_ffmpeg_tools()
    resolved_output = output_dir if output_dir is not None else input_dir / "wav"
    resolved_output.mkdir(parents=True, exist_ok=True)

    candidates = input_dir.rglob("*") if recursive else input_dir.iterdir()
    mp3_files = sorted(
        p for p in candidates if p.is_file() and p.suffix.lower() == ".mp3"
    )

    if not mp3_files:
        print(f"[*] No .mp3 files found in {input_dir}")
        return WavConversionSummary(converted=0, skipped=0, failed=0)

    converted = 0
    skipped = 0
    failed = 0
    sr_khz = f"{sample_rate // 1000}k" if sample_rate % 1000 == 0 else f"{sample_rate}Hz"
    ch_label = "mono" if channels == 1 else f"{channels}ch"

    pending: list[tuple[Path, Path]] = []
    for mp3_path in mp3_files:
        rel_parent = mp3_path.relative_to(input_dir).parent if recursive else Path(".")
        target_dir = resolved_output / rel_parent
        wav_path = target_dir / f"{mp3_path.stem}_16k.wav"

        if wav_path.exists():
            print(f"[skip] Already exists: {wav_path}")
            skipped += 1
            continue
        pending.append((mp3_path, wav_path))

    if pending:
        resolved_workers = (
            max(1, max_workers) if max_workers is not None else min(4, os.cpu_count() or 2)
        )

        def _convert_one(mp3_p: Path, wav_p: Path) -> tuple[Path, Path, float | None, Exception | None]:
            try:
                convert_mp3_to_wav(
                    mp3_p,
                    wav_p,
                    ffmpeg_bin=ffmpeg_bin,
                    sample_rate=sample_rate,
                    channels=channels,
                )
                duration = round(probe_duration_sec(wav_p, ffprobe_bin=ffprobe_bin), 2)
                return mp3_p, wav_p, duration, None
            except Exception as exc:
                return mp3_p, wav_p, None, exc

        with ThreadPoolExecutor(max_workers=resolved_workers) as executor:
            futures = [executor.submit(_convert_one, m, w) for m, w in pending]
            for fut in as_completed(futures):
                mp3_p, wav_p, duration, err = fut.result()
                if err is not None:
                    print(f"[!] Failed to convert {mp3_p.name}: {err}", flush=True)
                    failed += 1
                else:
                    print(
                        f"[ok] Saved {wav_p.name} ({sr_khz} {ch_label} WAV). Duration (s): {duration}",
                        flush=True,
                    )
                    converted += 1

    print(f"Done: {converted} converted, {skipped} skipped, {failed} failed.", flush=True)
    return WavConversionSummary(converted=converted, skipped=skipped, failed=failed)
