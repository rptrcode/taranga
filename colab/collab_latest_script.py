"""Recursive batch Kannada radio-schedule transcription for Colab T4.

Workflow:
1. Recursively scan `AUDIO_DIR` and all its subdirectories for `.wav` files.
2. Skip any `.wav` file whose output `.txt` transcript already exists (no timing logged).
3. Run Silero VAD once per pending `.wav` file and cache only integer `(start, end)`
   sample offsets in memory so large directories stay memory-safe.
4. Load the Whisper model once on T4 (`float16`), stream one `.wav` file at a time,
   run batched GPU inference (`BATCH_SIZE`), and format each pause-separated segment
   as its own line ending with `FULL_STOP`.
5. Log `INFO+` progress and conversion timings to `AUDIO_DIR / LOG_FILENAME` on Google
   Drive and `DEBUG+INFO` logs to the Colab console (never printing translation text).
6. Delete each source `.wav` file immediately after its transcript is written and
   verified on disk (controlled by `DELETE_WAV_ON_SUCCESS`).
"""

import gc
import logging
from pathlib import Path
import sys
import time
from typing import Callable

import librosa
import numpy as np

try:
    import sympy
    import sympy.logic  # Ensure sympy.logic is bound before torch/transformers lazy-import it
except Exception:
    pass

import torch
from transformers import WhisperForConditionalGeneration, WhisperProcessor

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

MODEL_LABEL = "vaani_medium"
MODEL_ID = "ARTPARK-IISc/whisper-medium-vaani-kannada"

# Root directory containing 16 kHz mono .wav files (scanned recursively).
AUDIO_DIR = Path("/content/drive/MyDrive/kannada_audio/fm_schedules/")
LOG_FILENAME = "transcription_timing_debug.txt"

SAMPLE_RATE = 16000
MIN_PAUSE_SEC = 0.5           # Minimum silence gap to split speech into a new line
MAX_SEGMENT_SEC = 28.0        # Safety cap for long continuous speech within Whisper's 30s window
MIN_SEGMENT_SEC = 0.4         # Ignore ultra-short VAD blips that rarely contain valid speech
BATCH_SIZE = 8                # Number of VAD segments transcribed per GPU batch on T4
FULL_STOP = "."               # Sentence terminator appended to each line (or "।" for danda)
DELETE_WAV_ON_SUCCESS = True  # Delete source .wav once its .txt transcript is written & verified


# ---------------------------------------------------------------------------
# Logging Setup (INFO+ to Google Drive File, DEBUG+INFO to Console)
# ---------------------------------------------------------------------------


def configure_logger(log_path: Path) -> logging.Logger:
    """Configure dual logging: INFO+ to Google Drive file, DEBUG+INFO to console.

    Translation text itself is never logged to either destination.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("kannada_t4_transcribe")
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

    # INFO+ logs (skips, per-file conversion times, deletions, errors, summary) saved to Google Drive.
    file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    # Console receives both DEBUG and INFO logs.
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

    # Run Silero VAD to locate speech regions separated by >= min_pause_sec silence.
    speech_timestamps = get_speech_timestamps(
        wav_tensor,
        vad_model,
        sampling_rate=sr,
        min_silence_duration_ms=int(min_pause_sec * 1000),
        speech_pad_ms=120,
    )

    # Cap each speech segment at max_segment_sec (Whisper's 30s limit) and drop tiny blips.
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


def build_output_path(wav_path: Path, label: str = MODEL_LABEL) -> Path:
    """Build the output transcript path alongside the source WAV file."""
    return wav_path.with_name(f"{wav_path.stem}_{label}_kannada.txt")


def format_rel_path(path: Path, base_dir: Path) -> str:
    """Return a clean relative path string for logging, falling back to filename."""
    try:
        return str(path.relative_to(base_dir))
    except ValueError:
        return path.name


# ---------------------------------------------------------------------------
# Whisper Model Loading, Inference & GPU Memory Management
# ---------------------------------------------------------------------------


def free_gpu_memory(*objs: object) -> None:
    """Delete model/processor references and reclaim CUDA memory."""
    for obj in objs:
        del obj
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def load_whisper_model_t4(
    model_id: str = MODEL_ID,
) -> tuple[WhisperProcessor, WhisperForConditionalGeneration, float]:
    """Load the Whisper model and processor onto T4 GPU in fp16 and return load time."""
    assert torch.cuda.is_available(), "Select a GPU (T4) runtime in Colab first."
    device = "cuda"
    dtype = torch.float16

    # Synchronize CUDA before/after loading to capture accurate GPU load timing.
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

    # Lock generation to Kannada transcription (not English translation).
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

    # Synchronize CUDA so conversion timing reflects actual GPU completion.
    torch.cuda.synchronize()
    infer_start = time.perf_counter()

    # Process VAD segments in GPU batches of `batch_size` for higher T4 throughput.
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

        # Decode batch tokens to Kannada strings and ensure each non-empty line ends with FULL_STOP.
        raw_texts = processor.batch_decode(pred_ids, skip_special_tokens=True)
        for raw_text in raw_texts:
            line = format_line_with_fullstop(raw_text, fullstop=fullstop)
            if line:
                lines.append(line)

    torch.cuda.synchronize()
    inference_time_sec = time.perf_counter() - infer_start
    return "\n".join(lines), len(lines), inference_time_sec


# ---------------------------------------------------------------------------
# Directory Orchestration
# ---------------------------------------------------------------------------


def prepare_pending_ranges(
    wav_files: list[Path],
    audio_dir: Path,
    model_label: str,
    logger: logging.Logger,
) -> tuple[dict[Path, list[tuple[int, int]]], list[Path], int, int]:
    """Identify pending WAVs and cache Silero VAD sample ranges for each pending file.

    Skipped WAVs (whose `.txt` transcript already exists) are logged without timing
    and never loaded or passed through Silero VAD.

    Returns:
        (ranges_by_wav, pending_wavs, skipped_count, vad_failed_count)
    """
    pending_wavs: list[Path] = []
    skipped_count = 0

    # Step 1: Skip any WAV whose output .txt file already exists.
    for wav_path in wav_files:
        out_path = build_output_path(wav_path, model_label)
        rel_wav = format_rel_path(wav_path, audio_dir)
        if out_path.exists():
            skipped_count += 1
            logger.info("[skip] %s -> %s already exists", rel_wav, out_path.name)
        else:
            pending_wavs.append(wav_path)

    # Short-circuit if every discovered WAV already has a transcript.
    ranges_by_wav: dict[Path, list[tuple[int, int]]] = {}
    if not pending_wavs:
        logger.info("All %d WAV file(s) already have transcripts; nothing to convert.", skipped_count)
        return ranges_by_wav, [], skipped_count, 0

    # Step 2: Load Silero VAD once and compute (start, end) sample offsets for each pending WAV.
    logger.debug("Loading Silero VAD for %d pending WAV file(s)...", len(pending_wavs))
    vad_load_start = time.perf_counter()
    vad_model, get_speech_timestamps = load_silero_vad()
    logger.debug("Silero VAD loaded in %.2fs", time.perf_counter() - vad_load_start)

    valid_pending: list[Path] = []
    vad_failed_count = 0

    for wav_path in pending_wavs:
        rel_wav = format_rel_path(wav_path, audio_dir)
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
            valid_pending.append(wav_path)
            logger.debug(
                "VAD segmented %s (%.2fs audio) -> %d pause-separated segments in %.2fs",
                rel_wav,
                audio_duration_sec,
                len(ranges),
                time.perf_counter() - seg_start,
            )
            # Release raw waveform immediately; only integer sample offsets are retained.
            del audio
        except Exception as exc:
            # Record VAD/load errors per file so corrupted WAVs do not abort the batch.
            vad_failed_count += 1
            logger.exception("[fail] Audio/VAD failed for %s: %s", rel_wav, exc)

    # Free Silero VAD before loading the Whisper model onto the GPU.
    del vad_model
    gc.collect()
    return ranges_by_wav, valid_pending, skipped_count, vad_failed_count


def run_directory_transcription_t4(
    audio_dir: Path = AUDIO_DIR,
    model_id: str = MODEL_ID,
    model_label: str = MODEL_LABEL,
    fullstop: str = FULL_STOP,
    delete_wav_on_success: bool = DELETE_WAV_ON_SUCCESS,
) -> None:
    """Recursively transcribe all `.wav` files under `audio_dir` using a single Whisper model.

    Logs per-file conversion times and final total conversion time (skipping timing logs
    for already-converted files). Deletes each `.wav` immediately after its `.txt` output
    is written and verified on disk.
    """
    # Validate AUDIO_DIR early and list available Google Drive folders if missing.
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

    # Initialize dual logging (INFO+ to Drive log file, DEBUG+INFO to Colab console).
    log_path = audio_dir / LOG_FILENAME
    logger = configure_logger(log_path)
    logger.info("=" * 80)
    logger.info("Starting Kannada T4 transcription (%s) in: %s", model_id, audio_dir)

    # Recursively discover all .wav files across AUDIO_DIR and all nested subdirectories.
    wav_files = sorted(
        p for p in audio_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".wav"
    )
    logger.info("Discovered %d .wav file(s) across subdirectories.", len(wav_files))

    if not wav_files:
        logger.info("No .wav files found; exiting.")
        return

    # Run Silero VAD once per pending WAV and skip files with existing transcripts.
    ranges_by_wav, pending_wavs, skipped_count, failed_count = prepare_pending_ranges(
        wav_files, audio_dir, model_label, logger
    )
    if not pending_wavs:
        logger.info("Summary: processed=0, skipped=%d, failed=%d", skipped_count, failed_count)
        return

    processed_count = 0
    deleted_count = 0
    total_conversion_sec = 0.0
    load_time_sec = 0.0

    processor = None
    model = None
    try:
        # Load the Whisper model once onto T4 GPU for all pending WAV files.
        logger.info("Loading model %s for %d pending file(s)...", model_id, len(pending_wavs))
        try:
            processor, model, load_time_sec = load_whisper_model_t4(model_id)
        except Exception as exc:
            logger.exception("[fail] Could not load model %s: %s", model_id, exc)
            failed_count += len(pending_wavs)
            logger.info("Summary: processed=0, skipped=%d, failed=%d", skipped_count, failed_count)
            return

        logger.info("Loaded %s in %.2fs", model_id, load_time_sec)

        # Stream one WAV at a time, transcribe in GPU batches, and optionally delete on success.
        for wav_path in pending_wavs:
            rel_wav = format_rel_path(wav_path, audio_dir)
            out_path = build_output_path(wav_path, model_label)
            segment_ranges = ranges_by_wav[wav_path]
            logger.info(
                "[processing] %s | segments=%d | batch_size=%d",
                rel_wav,
                len(segment_ranges),
                BATCH_SIZE,
            )

            try:
                audio, _ = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
                audio = np.asarray(audio, dtype=np.float32)
                segments = [audio[start:end] for start, end in segment_ranges]

                transcript_text, line_count, conversion_sec = transcribe_segments_with_loaded_model(
                    segments=segments,
                    processor=processor,
                    model=model,
                    fullstop=fullstop,
                    batch_size=BATCH_SIZE,
                )
                del audio, segments

                out_path.write_text(transcript_text, encoding="utf-8")
                processed_count += 1
                total_conversion_sec += conversion_sec
                logger.info(
                    "[done] %s | lines=%d | time=%.2fs -> %s",
                    rel_wav,
                    line_count,
                    conversion_sec,
                    out_path.name,
                )

                # Safe cleanup: delete source .wav only after its .txt file is verified on disk.
                if delete_wav_on_success and out_path.is_file():
                    try:
                        wav_path.unlink()
                        deleted_count += 1
                        logger.info("[deleted] %s", rel_wav)
                    except Exception as del_exc:
                        logger.exception("[fail] Could not delete %s: %s", rel_wav, del_exc)
            except Exception as exc:
                failed_count += 1
                logger.exception("[fail] %s | error=%s", rel_wav, exc)
    finally:
        # Always release GPU VRAM when the batch finishes or exits early.
        free_gpu_memory(model, processor)
        logger.debug("Freed GPU memory after %s.", model_id)

    # Log final summary; include conversion timing only when at least one file was converted.
    if processed_count > 0:
        logger.info(
            "Summary: processed=%d, skipped=%d, failed=%d, deleted=%d | "
            "model_load=%.2fs | total_conversion=%.2fs | total=%.2fs",
            processed_count,
            skipped_count,
            failed_count,
            deleted_count,
            load_time_sec,
            total_conversion_sec,
            load_time_sec + total_conversion_sec,
        )
    else:
        logger.info(
            "Summary: processed=0, skipped=%d, failed=%d, deleted=%d",
            skipped_count,
            failed_count,
            deleted_count,
        )


if __name__ == "__main__":
    # Mount Google Drive when running inside a Colab notebook/runtime, then start batch run.
    from google.colab import drive

    drive.mount("/content/drive")
    run_directory_transcription_t4()
