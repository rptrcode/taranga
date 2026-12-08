"""Batch Kannada radio-schedule transcription and model timing comparison for Colab T4.

Workflow:
1. Scan `AUDIO_DIR` for all `.wav` files.
2. Skip any `(wav_file, model)` pair whose output `.txt` transcript already exists.
3. Run Silero VAD once per `.wav` file that has at least one missing transcript so
   both Whisper models transcribe the exact same pause-separated speech segments.
4. Format every pause-separated segment as its own line ending with `FULL_STOP`.
5. Load each Whisper model once on T4 (`float16`), transcribe all pending files,
   free GPU memory, and write debug logs + timing comparisons to a `.txt` file
   inside `AUDIO_DIR` (without printing translation text to the console).
"""

from dataclasses import dataclass, field
import gc
import logging
from pathlib import Path
import sys
import time
from typing import Callable

import librosa
import numpy as np
import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Models to benchmark: (short_output_label, huggingface_model_id)
MODELS: list[tuple[str, str]] = [
    ("vaani_medium", "ARTPARK-IISc/whisper-medium-vaani-kannada"),
    ("vasista_small", "vasista22/whisper-kannada-small"),
]

# Directory containing 16 kHz mono .wav files; outputs and debug log are written here.
AUDIO_DIR = Path("/content/drive/MyDrive/kannada_audio/fm_schedules/")
LOG_FILENAME = "transcription_timing_debug.txt"

SAMPLE_RATE = 16000
MIN_PAUSE_SEC = 0.5       # Minimum silence gap to split speech into a new line
MAX_SEGMENT_SEC = 28.0    # Safety cap for long continuous speech within Whisper's 30s window
MIN_SEGMENT_SEC = 0.4     # Ignore ultra-short VAD blips that rarely contain valid speech
BATCH_SIZE = 8            # Number of VAD segments transcribed per GPU batch on T4
FULL_STOP = "."           # Sentence terminator appended to each line (or "।" for danda)


# ---------------------------------------------------------------------------
# Data Structures for Timing & Benchmark Reporting
# ---------------------------------------------------------------------------


@dataclass
class FileTiming:
    """Stores per-file transcription status, counts, and GPU inference duration."""

    wav_name: str
    output_path: Path
    segment_count: int = 0
    line_count: int = 0
    inference_time_sec: float = 0.0
    skipped: bool = False
    error: str = ""


@dataclass
class ModelBenchmark:
    """Aggregates model load time, inference timings, and file counts for one model."""

    label: str
    model_id: str
    load_time_sec: float = 0.0
    total_inference_time_sec: float = 0.0
    total_time_sec: float = 0.0
    processed_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    file_timings: list[FileTiming] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Logging Setup (File-Only Debug + Timing Output; No Translation on Console)
# ---------------------------------------------------------------------------


def configure_debug_logger(log_path: Path) -> logging.Logger:
    """Configure dual logging: INFO+ to Google Drive file, DEBUG+INFO to console.

    Translation text itself is never logged to either destination.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("kannada_t4_benchmark")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    # Clear existing handlers if the script/function is re-run in the same Colab kernel.
    if logger.handlers:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)

    formatter = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # INFO+ logs (skips, file completion, errors, timing summary) saved to Google Drive
    file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Console receives both DEBUG and INFO logs
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    return logger


# ---------------------------------------------------------------------------
# Audio Segmentation (Silero VAD) & Text Formatting
# ---------------------------------------------------------------------------


def load_silero_vad() -> tuple[torch.nn.Module, Callable]:
    """Load Silero VAD once per run to avoid repeated hub initialization overhead."""
    vad_model, utils = torch.hub.load(
        repo_or_dir="snakers4/silero-vad",
        model="silero_vad",
        force_reload=False,
        onnx=False,
        trust_repo=True,
    )
    get_speech_timestamps = utils[0]
    return vad_model, get_speech_timestamps


def get_pause_separated_ranges(
    audio: np.ndarray,
    vad_model: torch.nn.Module,
    get_speech_timestamps: Callable,
    sr: int = SAMPLE_RATE,
    min_pause_sec: float = MIN_PAUSE_SEC,
    max_segment_sec: float = MAX_SEGMENT_SEC,
) -> list[tuple[int, int]]:
    """Detect pause-separated speech sample ranges (start, end) using Silero VAD.

    Returning integer sample offsets instead of audio arrays keeps memory usage
    minimal when scanning large directories. Any speech region exceeding
    `max_segment_sec` is split into Whisper-sized chunks.
    """
    # Silero VAD expects a 2D float tensor shaped [batch, num_samples].
    wav_tensor = torch.from_numpy(audio).float().unsqueeze(0)

    speech_timestamps = get_speech_timestamps(
        wav_tensor,
        vad_model,
        sampling_rate=sr,
        min_silence_duration_ms=int(min_pause_sec * 1000),
        speech_pad_ms=120,
    )

    max_samples = int(max_segment_sec * sr)
    min_samples = int(MIN_SEGMENT_SEC * sr)
    ranges: list[tuple[int, int]] = []

    for ts in speech_timestamps:
        start = int(ts["start"])
        end = int(ts["end"])
        for sub_start in range(start, end, max_samples):
            sub_end = min(sub_start + max_samples, end)
            if (sub_end - sub_start) >= min_samples:
                ranges.append((sub_start, sub_end))

    return ranges


def format_line_with_fullstop(text: str, fullstop: str = FULL_STOP) -> str:
    """Normalize whitespace/trailing punctuation and append a single full stop."""
    cleaned = text.strip().rstrip(".।!?").strip()
    if not cleaned:
        return ""
    return f"{cleaned}{fullstop}"


def build_output_path(wav_path: Path, label: str) -> Path:
    """Build the per-model output transcript path alongside the source WAV file."""
    return wav_path.with_name(f"{wav_path.stem}_{label}_kannada.txt")


# ---------------------------------------------------------------------------
# Whisper Model Loading, Inference & GPU Memory Management
# ---------------------------------------------------------------------------


def free_gpu_memory(*objs: object) -> None:
    """Delete model/processor references and reclaim CUDA memory between model runs."""
    for obj in objs:
        del obj
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def load_whisper_model_t4(
    model_id: str,
) -> tuple[WhisperProcessor, WhisperForConditionalGeneration, float]:
    """Load a Whisper model and processor onto T4 GPU in fp16 and measure load time."""
    assert torch.cuda.is_available(), "Select a GPU (T4) runtime in Colab first."
    device = "cuda"
    dtype = torch.float16

    torch.cuda.synchronize()
    load_start = time.perf_counter()

    processor = WhisperProcessor.from_pretrained(model_id)
    model = WhisperForConditionalGeneration.from_pretrained(
        model_id,
        torch_dtype=dtype,
    ).to(device)
    model.eval()

    # Populate legacy generation_config mappings required by newer transformers releases.
    vocab = processor.tokenizer.get_vocab()
    if not hasattr(model.generation_config, "no_timestamps_token_id"):
        model.generation_config.no_timestamps_token_id = vocab.get("<|notimestamps|>", 50363)

    model.generation_config.lang_to_id = vocab
    model.generation_config.task_to_id = {"transcribe": 50359, "translate": 50358}
    model.generation_config.language = "kannada"
    model.generation_config.task = "transcribe"

    torch.cuda.synchronize()
    load_time_sec = time.perf_counter() - load_start
    return processor, model, load_time_sec


def transcribe_segments_with_loaded_model(
    segments: list[np.ndarray],
    processor: WhisperProcessor,
    model: WhisperForConditionalGeneration,
    fullstop: str = FULL_STOP,
    batch_size: int = BATCH_SIZE,
) -> tuple[str, int, float]:
    """Transcribe pre-segmented audio in batches with a loaded Whisper model on T4.

    Returns:
        (formatted_transcript, line_count, gpu_inference_seconds)
    """
    device = "cuda"
    dtype = torch.float16
    lines: list[str] = []

    torch.cuda.synchronize()
    infer_start = time.perf_counter()

    for batch_start in range(0, len(segments), batch_size):
        batch = segments[batch_start : batch_start + batch_size]
        inputs = processor(batch, sampling_rate=SAMPLE_RATE, return_tensors="pt")
        input_features = inputs.input_features.to(device=device, dtype=dtype)

        with torch.no_grad():
            # no_speech_threshold=None avoids a transformers fallback bug (UnboundLocalError).
            pred_ids = model.generate(
                input_features,
                condition_on_prev_tokens=False,
                no_speech_threshold=None,
            )

        raw_texts = processor.batch_decode(pred_ids, skip_special_tokens=True)
        for raw_text in raw_texts:
            line = format_line_with_fullstop(raw_text, fullstop=fullstop)
            if line:
                lines.append(line)

    torch.cuda.synchronize()
    inference_time_sec = time.perf_counter() - infer_start
    return "\n".join(lines), len(lines), inference_time_sec


# ---------------------------------------------------------------------------
# Directory Orchestration & Timing Comparison Logging
# ---------------------------------------------------------------------------


def prepare_pending_ranges(
    wav_files: list[Path],
    models: list[tuple[str, str]],
    logger: logging.Logger,
) -> tuple[dict[Path, list[tuple[int, int]]], dict[str, list[Path]], dict[Path, str]]:
    """Determine which WAVs need transcription and cache VAD sample ranges once per needed WAV.

    Any WAV whose output `.txt` files already exist for all configured models is
    skipped completely without loading audio or running Silero VAD. Storing integer
    (start, end) sample offsets instead of audio arrays keeps memory usage minimal.
    """
    pending_by_model: dict[str, list[Path]] = {label: [] for label, _ in models}
    wavs_needing_vad: list[Path] = []
    vad_errors: dict[Path, str] = {}

    for wav_path in wav_files:
        needs_any = False
        for label, _ in models:
            out_path = build_output_path(wav_path, label)
            if out_path.exists():
                logger.info("[skip] %s (%s) -> %s already exists", wav_path.name, label, out_path.name)
            else:
                pending_by_model[label].append(wav_path)
                needs_any = True
        if needs_any:
            wavs_needing_vad.append(wav_path)

    ranges_by_wav: dict[Path, list[tuple[int, int]]] = {}
    if not wavs_needing_vad:
        logger.info("All WAV files already have transcripts for every configured model.")
        return ranges_by_wav, pending_by_model, vad_errors

    logger.debug("Loading Silero VAD for %d WAV file(s) requiring transcription...", len(wavs_needing_vad))
    vad_load_start = time.perf_counter()
    vad_model, get_speech_timestamps = load_silero_vad()
    logger.debug("Silero VAD loaded in %.2fs", time.perf_counter() - vad_load_start)

    for wav_path in wavs_needing_vad:
        seg_start = time.perf_counter()
        try:
            audio, _ = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
            audio = np.asarray(audio, dtype=np.float32)
            audio_duration_sec = len(audio) / SAMPLE_RATE

            ranges = get_pause_separated_ranges(
                audio=audio,
                vad_model=vad_model,
                get_speech_timestamps=get_speech_timestamps,
                sr=SAMPLE_RATE,
            )
            ranges_by_wav[wav_path] = ranges
            logger.debug(
                "VAD segmented %s (%.2fs audio) -> %d pause-separated segments in %.2fs",
                wav_path.name,
                audio_duration_sec,
                len(ranges),
                time.perf_counter() - seg_start,
            )
            del audio
        except Exception as exc:
            vad_errors[wav_path] = str(exc)
            logger.exception("[fail] Audio/VAD failed for %s: %s", wav_path.name, exc)

    del vad_model
    gc.collect()
    return ranges_by_wav, pending_by_model, vad_errors


def log_timing_comparison(benchmarks: list[ModelBenchmark], logger: logging.Logger) -> None:
    """Write per-model timing totals and speedup comparison to the debug log file."""
    logger.info("=" * 90)
    logger.info("MODEL TIMING COMPARISON SUMMARY")
    logger.info("=" * 90)
    logger.info(
        "%-42s %8s %9s %9s %6s %6s %6s",
        "Model",
        "Load(s)",
        "Infer(s)",
        "Total(s)",
        "Done",
        "Skip",
        "Fail",
    )
    logger.info("-" * 90)

    for bm in benchmarks:
        logger.info(
            "%-42s %8.2f %9.2f %9.2f %6d %6d %6d",
            bm.model_id,
            bm.load_time_sec,
            bm.total_inference_time_sec,
            bm.total_time_sec,
            bm.processed_count,
            bm.skipped_count,
            bm.failed_count,
        )
    logger.info("=" * 90)

    # Compare inference speed when at least two models processed one or more files.
    active = [bm for bm in benchmarks if bm.processed_count > 0]
    if len(active) >= 2:
        ranked = sorted(active, key=lambda b: b.total_inference_time_sec)
        fastest = ranked[0]
        slowest = ranked[-1]
        diff = slowest.total_inference_time_sec - fastest.total_inference_time_sec
        speedup = (
            slowest.total_inference_time_sec / fastest.total_inference_time_sec
            if fastest.total_inference_time_sec > 0
            else 0.0
        )
        logger.info(
            "Inference winner: %s (%.2fs faster, %.2fx speed of %s)",
            fastest.model_id,
            diff,
            speedup,
            slowest.model_id,
        )


def run_directory_comparison_t4(
    audio_dir: Path = AUDIO_DIR,
    models: list[tuple[str, str]] = MODELS,
    fullstop: str = FULL_STOP,
) -> list[ModelBenchmark]:
    """Process all `.wav` files in `audio_dir`, skipping existing `.txt` outputs.

    Writes all debug logs, per-file inference times, and model comparison metrics
    to `audio_dir / LOG_FILENAME`. Never prints translation text to the console.
    """
    if not audio_dir.is_dir():
        parent = audio_dir.parent
        hint = ""
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir() if p.is_dir())
            hint = f" Available folders in {parent}: {siblings}"
        elif Path("/content/drive/MyDrive").is_dir():
            roots = sorted(p.name for p in Path("/content/drive/MyDrive").iterdir() if p.is_dir())
            hint = f" Top-level folders in MyDrive: {roots}"
        raise FileNotFoundError(f"Audio directory not found: {audio_dir}.{hint}")

    log_path = audio_dir / LOG_FILENAME
    logger = configure_debug_logger(log_path)
    logger.info("=" * 90)
    logger.info("Starting Kannada T4 batch transcription & benchmark in: %s", audio_dir)

    wav_files = sorted(
        p for p in audio_dir.iterdir() if p.is_file() and p.suffix.lower() == ".wav"
    )
    logger.info("Discovered %d .wav file(s).", len(wav_files))

    if not wav_files:
        logger.info("No .wav files found; exiting.")
        return []

    ranges_by_wav, pending_by_model, vad_errors = prepare_pending_ranges(wav_files, models, logger)
    benchmarks: list[ModelBenchmark] = []

    for label, model_id in models:
        pending_wavs = set(pending_by_model[label])
        bm = ModelBenchmark(label=label, model_id=model_id)

        # Record already-existing outputs as skipped before checking if model load is needed.
        for wav_path in wav_files:
            out_path = build_output_path(wav_path, label)
            if wav_path not in pending_wavs:
                bm.skipped_count += 1
                bm.file_timings.append(
                    FileTiming(wav_name=wav_path.name, output_path=out_path, skipped=True)
                )
            elif wav_path in vad_errors:
                pending_wavs.discard(wav_path)
                bm.failed_count += 1
                bm.file_timings.append(
                    FileTiming(wav_name=wav_path.name, output_path=out_path, error=vad_errors[wav_path])
                )

        if not pending_wavs:
            logger.info("Model %s: all %d file(s) skipped (outputs already exist).", model_id, bm.skipped_count)
            benchmarks.append(bm)
            continue

        processor = None
        model = None
        try:
            logger.info("Loading model %s for %d pending file(s)...", model_id, len(pending_wavs))
            try:
                processor, model, load_time_sec = load_whisper_model_t4(model_id)
            except Exception as exc:
                logger.exception("[fail] Could not load model %s: %s", model_id, exc)
                for wav_path in wav_files:
                    if wav_path in pending_wavs:
                        bm.failed_count += 1
                        bm.file_timings.append(
                            FileTiming(
                                wav_name=wav_path.name,
                                output_path=build_output_path(wav_path, label),
                                error=f"Model load failed: {exc}",
                            )
                        )
                benchmarks.append(bm)
                continue

            bm.load_time_sec = load_time_sec
            logger.info("Loaded %s in %.2fs", model_id, load_time_sec)

            for wav_path in wav_files:
                if wav_path not in pending_wavs:
                    continue

                out_path = build_output_path(wav_path, label)
                segment_ranges = ranges_by_wav[wav_path]
                logger.info(
                    "[processing] %s | model=%s | segments=%d | batch_size=%d",
                    wav_path.name,
                    label,
                    len(segment_ranges),
                    BATCH_SIZE,
                )
                try:
                    # Stream one WAV at a time in RAM using cached VAD sample offsets.
                    audio, _ = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
                    audio = np.asarray(audio, dtype=np.float32)
                    segments = [audio[start:end] for start, end in segment_ranges]

                    transcript_text, line_count, infer_sec = transcribe_segments_with_loaded_model(
                        segments=segments,
                        processor=processor,
                        model=model,
                        fullstop=fullstop,
                        batch_size=BATCH_SIZE,
                    )
                    del audio, segments
                    out_path.write_text(transcript_text, encoding="utf-8")

                    bm.processed_count += 1
                    bm.total_inference_time_sec += infer_sec
                    bm.file_timings.append(
                        FileTiming(
                            wav_name=wav_path.name,
                            output_path=out_path,
                            segment_count=len(segment_ranges),
                            line_count=line_count,
                            inference_time_sec=infer_sec,
                        )
                    )
                    logger.info(
                        "[done] %s | model=%s | lines=%d | infer=%.2fs -> %s",
                        wav_path.name,
                        label,
                        line_count,
                        infer_sec,
                        out_path.name,
                    )
                except Exception as exc:
                    bm.failed_count += 1
                    bm.file_timings.append(
                        FileTiming(
                            wav_name=wav_path.name,
                            output_path=out_path,
                            segment_count=len(segment_ranges),
                            error=str(exc),
                        )
                    )
                    logger.exception("[fail] %s | model=%s | error=%s", wav_path.name, label, exc)
        finally:
            free_gpu_memory(model, processor)
            logger.debug("Freed GPU memory after %s.", model_id)

        bm.total_time_sec = bm.load_time_sec + bm.total_inference_time_sec
        benchmarks.append(bm)

    log_timing_comparison(benchmarks, logger)
    return benchmarks


if __name__ == "__main__":
    if not Path("/content/drive/MyDrive").exists():
        from google.colab import drive

        drive.mount("/content/drive")
    run_directory_comparison_t4()
