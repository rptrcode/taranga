"""End-to-end Daily-Merged Colab GPU pipeline for Kannada FM radio schedules.

Stages (run recursively across `AUDIO_DIR` and all nested subdirectories, auto-tuned for A100 / L4 / T4):
1. Stage 1   — WAV -> Raw Kannada (`<stem>_<ASR_LABEL>_kannada.txt`)
   - Silero VAD pause-based segmentation + batched fp16 Whisper (`vaani_medium`).
   - Deletes each `.wav` on verified write (`DELETE_WAV_ON_SUCCESS`) and frees GPU VRAM.
2. Stage 1.5 — CPU Daily Pre-Merge (Option B) -> `<station>/<DDMMYY>_combined_kannada.txt`
   - Uses `schedule.yaml` to map overlapping bulletins (`0600` + `1230` + `1800` +
     previous-day `1800` next-day slots) to their true `(station, target_date, HHMM)`.
   - Strips pre-bulletin ads/stories and closing clock announcements, deduplicates matching
     slots, and joins meaningfully different multi-bulletin versions with ` || ALT: ` so
     Gemma-2 fuses the cleanest details from both recordings (~50%-65% lower GPU cost!).
   - Rebuilds a date when its source list or merged slot text changes.
3. Stage 2   — Combined Kannada -> Merged English (`<DDMMYY>_combined_english.txt`)
4. Stage 3   — Dual-Input (Combined Kannada + English + Drive `glossary.json`)
               -> Merged Refined Kannada + 24h times (`<DDMMYY>_combined_clean_kannada.txt`)
5. Stage 4   — Refined Kannada -> Plain ASCII Romanized (`<DDMMYY>_combined_romanized.txt`)
               on CPU in <0.05s/file (zero GPU time).

Original raw Stage 1 `.txt` files are never modified or deleted.
"""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
import gc
import json
import logging
import os

# Reduce PyTorch CUDA memory fragmentation on 16 GB T4 GPUs (must be set before importing torch).
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
# Enable fast Xet high-performance Hugging Face Hub downloads (replaces deprecated hf_transfer).
os.environ.setdefault("HF_XET_HIGH_PERFORMANCE", "1")
# Stage 1 Whisper initializes CUDA before Stage 2 vLLM; explicitly declaring 'spawn'
# avoids vLLM's multiprocessing override warning when EngineCore starts.
os.environ.setdefault("VLLM_WORKER_MULTIPROC_METHOD", "spawn")
# Greedy decoding (temperature=0.0) does not need FlashInfer's top-k/top-p sampler.
# Disabling it skips ~100-110s of cold C++/CUDA JIT compilation on fresh Colab L4/A100 VMs.
os.environ.setdefault("VLLM_USE_FLASHINFER_SAMPLER", "0")
from pathlib import Path
import re
import sys
import textwrap
import threading
import time
from typing import Callable
import warnings

import librosa
import numpy as np

try:
    import soundfile as sf  # Fast native C WAV reader (~5x-10x faster than librosa.load for 16k WAVs)
except Exception:
    sf = None

try:
    import sympy
    import sympy.logic  # Ensure sympy.logic is bound before torch/transformers lazy-import it
except Exception:
    pass

import torch
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    WhisperForConditionalGeneration,
    WhisperProcessor,
)
try:
    from transformers.generation.streamers import BaseStreamer
except Exception:
    class BaseStreamer:  # type: ignore[no-redef]
        """Minimal fallback base class if transformers BaseStreamer import path changes."""

        def put(self, value: object) -> None:
            pass

        def end(self) -> None:
            pass

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Stage 1 (ASR) model settings
ASR_LABEL = "vaani_medium"
ASR_MODEL_ID = "ARTPARK-IISc/whisper-medium-vaani-kannada"

# Stage 2, 3 & 4 LLM settings
# "auto" selects the fastest compatible model for the detected GPU:
#   - A100 / >=38 GB VRAM: native bfloat16 "google/gemma-2-9b-it" (no quantization, vLLM CUDA graphs)
#   - L4 / 22-38 GB VRAM: vLLM dynamic FP8 "google/gemma-2-9b-it" (~10 GB weights on Ada Lovelace)
#     with automatic fallback to 4-bit "unsloth/gemma-2-9b-it-bnb-4bit" on transformers
#   - T4 / <22 GB VRAM: pre-quantized 4-bit "unsloth/gemma-2-9b-it-bnb-4bit" on transformers (~6 GB)
# Or set explicitly to e.g. "RedHatAI/gemma-2-9b-it-FP8", "google/gemma-2-9b-it", "Qwen/Qwen2.5-7B-Instruct".
LLM_MODEL_ID = "auto"

# Root Google Drive directory containing .wav / .txt files (scanned recursively).
AUDIO_DIR = Path("/content/drive/MyDrive/kannada_audio/fm_schedules/")
LOG_FILENAME = "pipeline_daily_merged_timing.txt"
CONSOLE_MAX_WIDTH = 100       # Maximum character width per line on the Colab console
HEARTBEAT_INTERVAL_SEC = 30.0 # Console DEBUG token-progress heartbeat interval during model.generate()

# Stage 1.5 (Daily Merge Option B) parameters
COMBINED_SUFFIX = "_combined_kannada.txt"
COMBINED_MANIFEST_FILENAME = ".combined_manifest.json"
MERGE_ALT_SIMILARITY_THRESHOLD = 0.85  # Include ` || ALT: ` only when 2 bulletins differ below this ratio
ALT_SEPARATOR = " || ALT: "
MAX_SLOT_CONTINUATION_LINES = 3        # Max consecutive non-HHMM ASR lines attached to one slot
MAX_SLOT_CHARS = 450                   # Hard char cap per slot (prevents gluing trailing news/songs)

# Upload the glossary, station metadata, and capture schedule to AUDIO_DIR on Google Drive.
GLOSSARY_FILENAME = "glossary.json"           # Required: Kannada glossary, manual_words & stopwords
STATION_CONFIG_FILENAME = "station_config.json"  # Optional station names and known slots
CAPTURE_SCHEDULE_FILENAME = "schedule.yaml"  # Bulletin timing and coverage rules
REGULAR_PROGRAMS_FILENAME = "regular_programs.yaml"  # Recurring station shows (kn/en titles & weekdays)
TRANSCRIPT_RULES_FILENAME = "transcript_rules.yaml"  # Optional YAML ASR time/cue overrides
KANNADA_SPELLING_FILENAME = "kannada_spelling.yaml"  # Optional YAML deterministic Kannada spelling rules
GLOSSARY_MIN_FREQUENCY = 50           # Minimum cumulative word occurrences required for glossary
GLOSSARY_TOP_N = 100                  # Optional max cap on glossary terms injected into Stage 3
GLOSSARY_MIN_LENGTH = 3               # Minimum Kannada character length when counting new words
UPDATE_GLOSSARY_ON_RUN = True         # Update glossary.json on Drive with newly refined transcripts

# Stage 1 (VAD + Whisper) parameters
SAMPLE_RATE = 16000
MIN_PAUSE_SEC = 0.5           # Minimum silence gap to split speech into a new line
MAX_SEGMENT_SEC = 28.0        # Safety cap for long continuous speech within Whisper's 30s window
MIN_SEGMENT_SEC = 0.4         # Ignore ultra-short VAD blips that rarely contain valid speech
ASR_BATCH_SIZE = 16           # Base T4 Whisper batch size (auto-scales: L4=48, A100-40G=48, A100-80G=64)
ASR_FILE_GROUP_SIZE = 6       # Files pooled per cross-file Whisper mega-batch (auto-scales by GPU)
ASR_PREFETCH_WORKERS = 2      # Background CPU threads for soundfile WAV prefetching from Drive
FULL_STOP = "."               # Sentence terminator appended to each line (or "।" for danda)
DELETE_WAV_ON_SUCCESS = True  # Delete source .wav once its raw Kannada .txt is written & verified

# Stage 2, 3 & 4 (LLM) parameters
LLM_BACKEND = "auto"          # "auto" (uses vLLM if installed, else transformers), "vllm", or "transformers"
VLLM_GPU_MEM_UTIL = 0.92      # Fraction of GPU VRAM reserved for vLLM KV cache + weights
VLLM_GPU_MEM_UTIL_L4 = 0.85   # L4 headroom (~18.7/22.0 GiB) after Stage 1 Whisper CUDA init
VLLM_MAX_MODEL_LEN = 4096     # Max context length for vLLM (keeps KV cache compact)
LLM_BATCH_SIZE = 4            # Base T4 batch size (avoids bs=6 eager-attn OOM; L4=20, A100=32/48)
LLM_FILE_GROUP_SIZE = 4       # Base T4 files/group for ~10-min Drive checkpoints (L4=12, A100=16/24)
RUN_STAGE4_ROMANIZE = True    # Set False to skip Stage 4 Romanized output completely
STAGE4_ROMANIZE_MODE = "cpu"  # "cpu" (instant phonetic + loanword map, <0.05s/file) or "llm"
MAX_CHUNK_CHARS = 1400        # Max characters per Stage 2 transformers chunk (fewer repeated headers)
MAX_DUAL_CHUNK_CHARS = 750    # Tighter T4 chunk cap for Stage 3 dual-input (keeps prompts ~2.2k tok, zero OOM)
# On vLLM (L4/A100), decode is memory-bandwidth-bound while prefix caching makes repeated
# static headers nearly free; smaller chunks double continuous-batch concurrency and halve
# sequential output tokens per request (~35-45% faster Stage 3 wall time, zero quality loss).
MAX_CHUNK_CHARS_VLLM = 900
MAX_DUAL_CHUNK_CHARS_VLLM = 800
STAGE3_CHUNK_GLOSSARY_CAP = 50  # Max relevant glossary terms injected per Stage 3 chunk
MAX_NEW_TOKENS = 1280         # Hard upper cap on generated tokens per chunk (dynamic cap used per batch)
KANNADA_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")

# Stage 2 prompt: Combined daily Kannada -> accurate merged English (Option B ` || ALT: ` aware).
TRANSLATE_EN_PROMPT = """You are a precise Kannada-to-English translator for Akashvani (All India Radio) Kannada radio broadcasts.
The input inside <kannada_text> has numbered lines ([L1], [L2], ...) from speech-to-text (Whisper ASR) with minor ASR spelling typos (e.g. 'ಆಕರ್ಷವಾಣಿ' = 'Akashvani', 'ಚಿತ್ರಿಗೇತಗಳು' = 'film songs', 'ರಂಶಕ್ಕೆ' = 'minutes').
Translate EVERY numbered line into clear, natural English.
STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, or add lines.
2. MERGE RULE: If a line contains ' || ALT: ', both sides are ASR transcripts of the SAME broadcast slot from two different bulletins. Combine the clearest, most complete details from both into ONE single English line (do NOT repeat the slot twice and NEVER output 'ALT:').
3. NEVER refuse or add commentary, even if a line is a story, ad, or noisy ASR fragment.
4. Preserve all program names, artist/speaker names, places, and schedule details.
5. NUMBER / TIME FORMAT RULE: Write times and schedule numbers as plain 4-digit numbers with NO colon (for example: 0635, 1030, 1130, 1830). Copy any existing 4-digit schedule times from the Kannada input exactly and in order. Do not use colons like 11:30.
6. Output ONLY the numbered English lines ([L1] ...)."""


# Dynamic prompt builders so Stage 3 reads all Kannada glossary terms from Drive glossary.json
# and fuses Option B ` || ALT: ` multi-bulletin variants into one clean Kannada line.
def build_refine_dual_prompt(glossary_str: str) -> str:
    """Build Stage 3 dual-input refinement prompt embedding the Drive glossary (if present)."""
    glossary_block = (
        f"\nCommon Akashvani Kannada spellings to prefer when applicable:\n{glossary_str}\n"
        if glossary_str.strip()
        else ""
    )
    return f"""You are an expert Kannada proofreader refining an Akashvani (All India Radio) Kannada broadcast schedule.
You are given BOTH numbered inputs ([L1], [L2], ...):
- <raw_kannada>: Whisper speech-to-text Kannada (if a line contains ' || ALT: ', both sides are two ASR transcripts of the SAME broadcast slot from different bulletins)
- <english_reference>: merged English translation of the same numbered lines (use ONLY to disambiguate garbled ASR typos)
{glossary_block}
STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, duplicate, or add lines.
2. MERGE RULE: When a <raw_kannada> line contains ' || ALT: ', fuse the cleanest, most accurate Kannada words, show titles, speaker names, and details from BOTH versions (guided by <english_reference> and the glossary) into ONE single refined Kannada line. NEVER keep ' || ALT: ' in the output.
3. Fix obvious Whisper ASR spelling and spacing errors in Kannada (e.g. 'ಆಕರ್ಷವಾಣಿ' -> 'ಆಕಾಶವಾಣಿ', 'ಚಿತ್ರಿಗೇತಗಳು' -> 'ಚಿತ್ರಗೀತೆಗಳು', 'ಪ್ರಾರ್ಶಿತ' -> 'ಪ್ರಾಯೋಜಿತ', 'ರಂಶಕ್ಕೆ'/'ನಮಷೆಗೆ' -> 'ನಿಮಿಷಕ್ಕೆ', 'ಹೃದಿಯ' -> 'ಹೃದಯ').
4. NEVER replace a valid Kannada word with an English loanword from <english_reference> (e.g. keep 'ಪ್ರತಿಭಾವಂತ', do NOT turn it into 'ತಾಲೆಂಟೆಡ್').
5. NEVER paraphrase, rewrite meaning, or add quotation marks. Preserve authentic Kannada show titles, person names, places, and copy 4-digit times from <raw_kannada> exactly and in order.
6. NEVER refuse or reply in English, even if a line is a story, advertisement, greeting, or noisy fragment — always output cleaned Kannada.
7. Output ONLY the numbered refined Kannada lines ([L1] ...)."""


def build_refine_solo_prompt(glossary_str: str) -> str:
    """Build Stage 3 fallback prompt (used if Stage 2 English failed for a file)."""
    glossary_block = (
        f"Common Akashvani Kannada spellings to prefer when applicable:\n{glossary_str}\n\n"
        if glossary_str.strip()
        else ""
    )
    return f"""You are an expert Kannada proofreader refining an Akashvani (All India Radio) Kannada broadcast transcript generated by Whisper ASR.
{glossary_block}STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, duplicate, or add lines.
2. MERGE RULE: If a line contains ' || ALT: ', combine the cleanest Kannada words and details from both versions into ONE single refined Kannada line. NEVER keep ' || ALT: ' in the output.
3. Fix ONLY obvious speech-to-text spelling and spacing errors in Kannada. Copy existing 4-digit schedule times exactly and in order.
4. NEVER paraphrase, add quotation marks, refuse, or reply in English — even for stories, ads, or noisy fragments.
5. Output ONLY the numbered corrected Kannada lines ([L1] ...)."""


def build_kannada_spelling_polish_prompt() -> str:
    """Build Stage 3.5 focused Kannada-only orthography and word-spacing proofreader prompt."""
    return """You are a strict Kannada orthography and spelling proofreader for Akashvani (All India Radio) broadcast schedules.
Your ONLY job is to fix Kannada spelling mistakes, missing vowel signs/ottaksharas, and merged or split Kannada words.
STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, duplicate, or add lines.
2. Copy every 4-digit timestamp (e.g. 0610, 1830) and all person/place/institution names EXACTLY.
3. Fix Kannada spelling, ottaksharas, and word spacing (e.g. 'ವರುಹಾಡಿರುವ' -> 'ಅವರು ಹಾಡಿರುವ', 'ವಿಶ್ವವಿದ್ಯಾನಿಲಿಯ' -> 'ವಿಶ್ವವಿದ್ಯಾನಿಲಯ', 'ಪ್ರಾರ್ಥಕರು'/'ಪ್ರಯೋಜಕರು' -> 'ಪ್ರಾಯೋಜಕರು', 'ಕೇಳುಕರೆ' -> 'ಕೇಳುಗರೇ', 'ವಾಜನ' -> 'ವಾಚನ', 'ಮುದ್ರಣ್ಣದ' -> 'ಮುದ್ರಣದ').
4. NEVER translate to English, NEVER add Latin words, NEVER paraphrase or shorten/drop details, and NEVER add commentary or quotation marks.
5. If a line is already spelled correctly in Kannada, copy it unchanged.
6. Output ONLY the numbered polished Kannada lines ([L1] ...)."""


# Regex for counting Kannada-script words when updating glossary.json after Stage 3.
KANNADA_WORD_RE = re.compile(r"[\u0C80-\u0CFF]+")


def load_glossary_from_json(
    glossary_path: Path | None,
    top_n: int | None,
    logger: logging.Logger,
) -> tuple[str, Counter[str], list[str], set[str], int]:
    """Load manual_words, glossary counts, and stopwords from glossary.json on Google Drive.

    Expects Option 2 schema (`"manual_words": [...]`, `"glossary": {"word": count}`, `"stopwords": [...]`)
    and also supports reading legacy (`"glossary": [...]` + `"word_counts": {...}`) files.
    All Kannada glossary words and stopwords live in `glossary.json` on Drive (no hardcoded
    word lists in Python). Raises `FileNotFoundError` if `glossary.json` is missing and
    `ValueError` if it is unreadable or contains no usable terms, stopping execution early.
    """
    if glossary_path is None or not glossary_path.is_file():
        msg = (
            f"Required glossary.json not found at: {glossary_path}. "
            "Upload glossary.json to Google Drive before running the pipeline."
        )
        logger.error(msg)
        raise FileNotFoundError(msg)

    try:
        data = json.loads(glossary_path.read_text(encoding="utf-8"))
    except Exception as exc:
        msg = f"Failed to parse glossary.json at {glossary_path}: {exc}"
        logger.error(msg)
        raise ValueError(msg) from exc

    if not isinstance(data, dict):
        msg = f"Invalid glossary.json at {glossary_path}: expected a JSON object."
        logger.error(msg)
        raise ValueError(msg)

    stopwords: set[str] = {w for w in data.get("stopwords", []) if isinstance(w, str)}

    manual_words: list[str] = []
    seen_manual: set[str] = set()
    for w in data.get("manual_words", []):
        if isinstance(w, str):
            cleaned = w.strip()
            if cleaned and cleaned not in stopwords and cleaned not in seen_manual:
                seen_manual.add(cleaned)
                manual_words.append(cleaned)

    word_counts: Counter[str] = Counter()
    raw_glossary = data.get("glossary")
    if isinstance(raw_glossary, dict):
        # Option 2 format: {"glossary": {"word": count, ...}}
        for w, c in raw_glossary.items():
            if isinstance(w, str) and isinstance(c, int) and w not in stopwords:
                word_counts[w] = c
        auto_terms = [
            w for w, _ in sorted(word_counts.items(), key=lambda item: (-item[1], item[0]))
        ]
    else:
        # Legacy fallback: {"glossary": [...], "word_counts": {"word": count, ...}}
        for w, c in data.get("word_counts", {}).items():
            if isinstance(w, str) and isinstance(c, int) and w not in stopwords:
                word_counts[w] = c
        auto_terms = [
            w for w in (raw_glossary if isinstance(raw_glossary, list) else [])
            if isinstance(w, str) and w not in stopwords
        ]

    if top_n is not None and top_n > 0:
        auto_terms = auto_terms[:top_n]

    # Combine pinned manual_words first, then auto-counted glossary terms (deduplicated).
    combined_terms: list[str] = list(manual_words)
    seen_combined = set(combined_terms)
    for w in auto_terms:
        if w not in seen_combined:
            seen_combined.add(w)
            combined_terms.append(w)

    files_scanned = int(data.get("files_scanned", 0))
    if not combined_terms:
        msg = (
            f"glossary.json at {glossary_path} contains no usable glossary or manual_words terms "
            "(all entries missing or filtered by stopwords)."
        )
        logger.error(msg)
        raise ValueError(msg)

    logger.info(
        "Loaded %d glossary terms (%d manual + %d auto) & %d stopwords from %s",
        len(combined_terms),
        len(manual_words),
        len(auto_terms),
        len(stopwords),
        glossary_path,
    )
    return ", ".join(combined_terms), word_counts, manual_words, stopwords, files_scanned


def update_glossary_json(
    glossary_path: Path,
    refined_texts: list[str],
    word_counts: Counter[str],
    manual_words: list[str],
    stopwords: set[str],
    prev_files_scanned: int,
    min_frequency: int,
    top_n: int | None,
    logger: logging.Logger,
) -> None:
    """Merge word frequencies from newly refined Stage 3 transcripts into glossary.json.

    Preserves `manual_words` untouched (excluding stopwords) and retains only non-stopword
    Kannada words occurring `>= min_frequency` times in `"glossary"` (optionally capped by `top_n`).
    """
    if not refined_texts:
        return

    updated_counts = Counter(word_counts)
    for text in refined_texts:
        for word in KANNADA_WORD_RE.findall(text):
            if len(word) >= GLOSSARY_MIN_LENGTH and word not in stopwords:
                updated_counts[word] += 1

    qualifying_pairs = sorted(
        ((w, c) for w, c in updated_counts.items() if c >= min_frequency and w not in stopwords),
        key=lambda item: (-item[1], item[0]),
    )
    if top_n is not None and top_n > 0:
        qualifying_pairs = qualifying_pairs[:top_n]

    glossary_map = dict(qualifying_pairs)
    clean_manual = [w for w in manual_words if w not in stopwords]

    payload = {
        "updated_at": datetime.now(IST_TZ).isoformat(timespec="seconds"),
        "min_frequency": min_frequency,
        "top_n": top_n,
        "min_length": GLOSSARY_MIN_LENGTH,
        "files_scanned": prev_files_scanned + len(refined_texts),
        "manual_words": clean_manual,
        "glossary": glossary_map,
        "stopwords": sorted(stopwords),
    }
    try:
        glossary_path.parent.mkdir(parents=True, exist_ok=True)
        glossary_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        logger.info(
            "Updated glossary JSON -> %s (%d terms >= %d freq, %d manual, +%d refined file(s))",
            glossary_path,
            len(glossary_map),
            min_frequency,
            len(clean_manual),
            len(refined_texts),
        )
    except Exception as exc:
        logger.warning("Failed to update glossary JSON at %s: %s", glossary_path, exc)


def load_station_config(
    config_path: Path | None,
    logger: logging.Logger,
    *,
    schedule_path: Path | None = None,
    regular_programs_path: Path | None = None,
) -> dict[str, object]:
    """Combine station titles and known slots with bulletin rules from schedule.yaml
    and recurring programs from regular_programs.yaml."""
    data: dict[str, object] = {"stations": {}}
    if config_path is not None and config_path.is_file():
        data = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("stations", {}), dict):
            raise ValueError(f"Invalid station metadata in {config_path}")

    stations = data.setdefault("stations", {})
    data["bulletin_defaults"] = {}
    data["bulletin_schedules"] = {}

    import yaml

    # Build city -> station_id index upfront so regular_programs.yaml works even without schedule.yaml.
    city_stations = stations
    if schedule_path is not None:
        city_metadata_path = schedule_path.with_name("schedule_station_config.json")
        if city_metadata_path.is_file():
            city_metadata = json.loads(city_metadata_path.read_text(encoding="utf-8"))
            city_stations = city_metadata.get("stations", {})
    station_ids_by_city: dict[str, list[str]] = {}
    for station_id, metadata in city_stations.items():
        if not isinstance(metadata, dict):
            continue
        city = metadata.get("city")
        if isinstance(city, str) and city.strip():
            station_ids_by_city.setdefault(city.strip().casefold(), []).append(station_id)

    if schedule_path is None or not schedule_path.is_file():
        logger.info("No capture schedule at %s; using filename-based bulletin defaults.", schedule_path)
    else:
        try:
            schedule = yaml.safe_load(schedule_path.read_text(encoding="utf-8"))
        except yaml.YAMLError as exc:
            raise ValueError(f"Invalid YAML capture schedule {schedule_path}: {exc}") from exc
        if not isinstance(schedule, dict) or not isinstance(schedule.get("streams", []), list):
            raise ValueError(f"Invalid capture schedule in {schedule_path}")
        defaults = schedule.get("bulletin_defaults", {})
        if not isinstance(defaults, dict):
            raise ValueError(f"Expected a bulletin_defaults mapping in {schedule_path}")

        bulletin_schedules = {}
        for stream in schedule.get("streams", []):
            if not isinstance(stream, dict):
                raise ValueError(f"Expected station mappings under streams in {schedule_path}")
            if "bulletins" not in stream:
                continue
            bulletins = stream["bulletins"]
            if not isinstance(bulletins, dict) or any(
                not isinstance(time, str)
                or re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9]", time) is None
                or not isinstance(rules, dict)
                for time, rules in bulletins.items()
            ):
                raise ValueError(f"Expected quoted HHMM keys with bulletin rules in {schedule_path}")
            station_id = stream.get("station_id") or stream.get("name")
            if not station_id:
                city = str(stream.get("city") or "").strip()
                matches = station_ids_by_city.get(city.casefold(), [])
                if len(matches) != 1:
                    raise ValueError(f"Cannot resolve bulletin city {city!r} in {schedule_path}. Specify station_id.")
                station_id = matches[0]
            station_rules = bulletin_schedules.setdefault(station_id, {})
            if station_rules.keys() & bulletins.keys():
                raise ValueError(f"Duplicate bulletin times for {station_id} in {schedule_path}")
            station_rules.update(bulletins)
            stations.setdefault(station_id, {})

        data["bulletin_defaults"] = defaults
        data["bulletin_schedules"] = bulletin_schedules
        logger.info("Loaded bulletin rules for %d station(s) from %s", len(bulletin_schedules), schedule_path)

    # Overlay recurring programs from regular_programs.yaml (if present) into each station's
    # regular_slots (daily) and weekly_slots[weekday] (day-filtered) so Stage 1 Whisper prompt,
    # Stage 2/3 <known_slots>, and the in-memory glossary stay in sync with regular_programs.yaml.
    if regular_programs_path is not None and regular_programs_path.is_file():
        try:
            reg_raw = yaml.safe_load(regular_programs_path.read_text(encoding="utf-8")) or {}
        except yaml.YAMLError as exc:
            logger.warning("Failed to parse %s: %s", regular_programs_path, exc)
            reg_raw = {}
        if isinstance(reg_raw, dict):
            merged_rp_count = 0
            for key, entries in reg_raw.items():
                if not isinstance(key, str) or not isinstance(entries, list):
                    continue
                # Resolve city name (e.g. "Dharwad") or direct station_id (e.g. "AIR_Dharwad").
                st_id = key if key in stations else None
                if st_id is None:
                    matches = station_ids_by_city.get(key.strip().casefold(), [])
                    if len(matches) == 1:
                        st_id = matches[0]
                if st_id is None:
                    continue
                st_cfg = stations.setdefault(st_id, {})
                if not isinstance(st_cfg, dict):
                    continue
                reg_slots = st_cfg.setdefault("regular_slots", {})
                wk_slots = st_cfg.setdefault("weekly_slots", {})
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    raw_times = entry.get("time")
                    times_list = [raw_times] if isinstance(raw_times, str) else (
                        raw_times if isinstance(raw_times, list) else []
                    )
                    raw_title = entry.get("title")
                    if isinstance(raw_title, dict):
                        kn_title = str(raw_title.get("kn") or "").strip()
                        en_title = str(raw_title.get("en") or "").strip()
                    elif isinstance(raw_title, str):
                        kn_title = raw_title.strip()
                        en_title = ""
                    else:
                        continue
                    if not kn_title and not en_title:
                        continue
                    slot_info: dict[str, object] = {"kn": kn_title or en_title}
                    if en_title:
                        slot_info["en"] = en_title
                    if bool(entry.get("static", False)):
                        slot_info["static"] = True
                    raw_aliases = entry.get("cleanup_kn_prefixes")
                    if isinstance(raw_aliases, list):
                        aliases = [str(a).strip() for a in raw_aliases if str(a).strip()]
                        if aliases:
                            slot_info["aliases"] = aliases
                    days = entry.get("days")
                    day_list = [str(d).strip() for d in days if str(d).strip()] if isinstance(days, list) else []
                    parsed_hhmms: list[str] = []
                    for t_str in times_list:
                        if not isinstance(t_str, str):
                            continue
                        # Support both bare "HH:MM" and range "HH:MM-HH:MM" (extract start HHMM).
                        start_part = t_str.strip().split("-", 1)[0].strip()
                        hhmm = start_part.replace(":", "")
                        if re.fullmatch(r"(?:[01][0-9]|2[0-3])[0-5][0-9]", hhmm) is None:
                            continue
                        if hhmm not in parsed_hhmms:
                            parsed_hhmms.append(hhmm)
                    if len(parsed_hhmms) > 1:
                        slot_info["paired_times"] = list(parsed_hhmms)
                    for hhmm in parsed_hhmms:
                        if day_list:
                            for wd in day_list:
                                wk_slots.setdefault(wd, {})[hhmm] = dict(slot_info)
                        else:
                            reg_slots[hhmm] = dict(slot_info)
                        merged_rp_count += 1
            if merged_rp_count:
                logger.info(
                    "Merged %d recurring slot(s) from %s into station_config.",
                    merged_rp_count,
                    regular_programs_path,
                )

    return data


def resolve_bulletin_info(
    file_path: Path,
    audio_dir: Path,
    station_config: dict[str, object] | None,
) -> dict[str, object] | None:
    """Resolve the YAML bulletin rules for the station and time of `file_path`.

    Matches the station folder name case-insensitively against `station_config["stations"]`
    and picks the nearest configured bulletin key within the configured `tolerance_minutes`
    of the filename's `HHMM` timestamp. Returns `None` if no station match is configured.
    """
    if not station_config or not isinstance(station_config.get("stations"), dict):
        return None

    stations_map: dict[str, object] = station_config["stations"]  # type: ignore[assignment]
    lower_lookup = {k.lower(): (k, v) for k, v in stations_map.items() if isinstance(v, dict)}

    # Match station from any relative parent folder component (e.g. AIR_Mysuru/021226_1800_...).
    try:
        rel_parts = file_path.relative_to(audio_dir).parts[:-1]
    except ValueError:
        rel_parts = file_path.parts[:-1]

    matched_station_key: str | None = None
    matched_station_cfg: dict[str, object] | None = None
    for part in rel_parts:
        hit = lower_lookup.get(part.lower())
        if hit is not None:
            matched_station_key, matched_station_cfg = hit
            break
    if matched_station_key is None or matched_station_cfg is None:
        return None

    defaults = station_config.get("bulletin_defaults", {})
    if not isinstance(defaults, dict):
        defaults = {}
    tolerance_min = int(defaults.get("tolerance_minutes", 0))

    fn_match = FILENAME_BROADCAST_RE.search(file_path.name)
    file_hhmm = f"{fn_match.group(1)}{fn_match.group(2)}" if fn_match else ""
    file_mins = (int(fn_match.group(1)) * 60 + int(fn_match.group(2))) if fn_match else None

    bulletins = station_config.get("bulletin_schedules", {}).get(matched_station_key, {})
    matched_b_key: str | None = None
    matched_b_cfg: dict[str, object] | None = None
    if isinstance(bulletins, dict) and file_mins is not None:
        best_diff: int | None = None
        for b_key, b_val in bulletins.items():
            if not isinstance(b_val, dict) or len(b_key) != 4 or not b_key.isdigit():
                continue
            b_mins = int(b_key[:2]) * 60 + int(b_key[2:])
            diff = abs(file_mins - b_mins)
            if diff <= tolerance_min and (best_diff is None or diff < best_diff):
                best_diff = diff
                matched_b_key = b_key
                matched_b_cfg = b_val

    if matched_b_cfg is None:
        return None

    display_name = str(matched_station_cfg.get("display_name") or matched_station_key)
    covers = [str(c) for c in matched_b_cfg.get("covers", defaults.get("covers", []))]
    includes_next_day = bool(matched_b_cfg.get("includes_next_day", defaults.get("includes_next_day", False)))
    has_repeats = bool(matched_b_cfg.get("has_repeat_broadcasts", defaults.get("has_repeat_broadcasts", False)))
    notes = str(matched_b_cfg.get("notes", "")).strip()

    flags: list[str] = []
    if includes_next_day:
        flags.append("transitions to next-day morning schedule")
    if has_repeats:
        flags.append("may mention repeat/rebroadcast times")
    flag_str = f" ({'; '.join(flags)})" if flags else ""
    prompt_hint = (
        f"<bulletin_context>\n"
        f"Station: {display_name} | Bulletin: {matched_b_key or file_hhmm} | "
        f"Covers: {', '.join(covers)}{flag_str}."
        + (f" {notes}" if notes else "")
        + "\n</bulletin_context>"
    )
    return {
        "station": matched_station_key,
        "display_name": display_name,
        "bulletin_hhmm": matched_b_key or file_hhmm,
        "covers": covers,
        "includes_next_day": includes_next_day,
        "has_repeat_broadcasts": has_repeats,
        "notes": notes,
        "prompt_hint": prompt_hint,
    }


_WEEKDAY_NAMES: tuple[str, ...] = (
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday",
)


def resolve_day_slots(
    file_path: Path,
    audio_dir: Path,
    station_config: dict[str, object] | None,
) -> tuple[dict[str, dict[str, object]], str]:
    """Return `(merged_slots_by_hhmm, known_slots_prompt_block)` for `(station, weekday)`.

    Merges `regular_slots` (daily) with `weekly_slots[weekday]` from `station_config.json`
    so Stage 2 & Stage 3 know canonical show names for each `HHMM` on that specific weekday.
    """
    if not station_config or not isinstance(station_config.get("stations"), dict):
        return {}, ""

    stations_map: dict[str, object] = station_config["stations"]  # type: ignore[assignment]
    lower_lookup = {k.lower(): (k, v) for k, v in stations_map.items() if isinstance(v, dict)}

    try:
        rel_parts = file_path.relative_to(audio_dir).parts[:-1]
    except ValueError:
        rel_parts = file_path.parts[:-1]

    matched_key: str | None = None
    matched_cfg: dict[str, object] | None = None
    for part in rel_parts:
        hit = lower_lookup.get(part.lower())
        if hit is not None:
            matched_key, matched_cfg = hit
            break
    if matched_key is None or matched_cfg is None:
        return {}, ""

    merged: dict[str, dict[str, object]] = {}
    reg = matched_cfg.get("regular_slots", {})
    if isinstance(reg, dict):
        for hhmm, info in reg.items():
            if isinstance(info, dict) and info.get("kn"):
                merged[str(hhmm)] = dict(info)

    # Overlay weekday-specific weekly_slots if filename has a valid DDMMYY date.
    file_date = _parse_file_date(file_path.name)
    weekday_name = _WEEKDAY_NAMES[file_date.weekday()] if file_date is not None else ""
    wk = matched_cfg.get("weekly_slots", {})
    if weekday_name and isinstance(wk, dict):
        wday_map = wk.get(weekday_name, {})
        if isinstance(wday_map, dict):
            for hhmm, info in wday_map.items():
                if isinstance(info, dict) and info.get("kn"):
                    merged[str(hhmm)] = dict(info)

    if not merged:
        return {}, ""

    display_name = str(matched_cfg.get("display_name") or matched_key)
    day_label = f"{display_name}, {weekday_name}" if weekday_name else display_name
    pairs = []
    for hhmm in sorted(merged.keys()):
        kn = str(merged[hhmm].get("kn", "")).strip()
        en = str(merged[hhmm].get("en", "")).strip()
        pairs.append(f"{hhmm}={kn}" + (f" ({en})" if en else ""))
    block = (
        f"<known_slots>\n"
        f"Known recurring slots ({day_label}): {', '.join(pairs)}\n"
        f"</known_slots>"
    )
    return merged, block


def build_chunk_known_slots_block(
    chunk_lines: list[str],
    day_slots: dict[str, dict[str, object]],
) -> str:
    """Build a compact `<known_slots>` block filtered to ONLY HHMM times present in `chunk_lines`."""
    if not day_slots or not chunk_lines:
        return ""
    chunk_text = "\n".join(chunk_lines)
    hhmms_in_chunk = {f"{m.group(1)}{m.group(2)}" for m in _HHMM_TOKEN_RE.finditer(chunk_text)}
    if not hhmms_in_chunk:
        return ""
    pairs: list[str] = []
    for hhmm in sorted(hhmms_in_chunk):
        info = day_slots.get(hhmm)
        if not isinstance(info, dict):
            continue
        kn = str(info.get("kn", "")).strip()
        en = str(info.get("en", "")).strip()
        if kn:
            pairs.append(f"{hhmm}={kn}" + (f" ({en})" if en else ""))
    if not pairs:
        return ""
    return f"<known_slots>\nKnown recurring slots: {', '.join(pairs)}\n</known_slots>"


def build_chunk_glossary_block(
    chunk_lines: list[str],
    glossary_terms: list[str],
    *,
    core_terms: list[str],
    max_terms: int = STAGE3_CHUNK_GLOSSARY_CAP,
) -> str:
    """Filter glossary terms to those sharing a 3-char Kannada prefix with `chunk_lines` (+ core terms).

    Why this exists:
      Injecting all ~200 glossary terms (~1,400 tokens) into every Stage 3 dual-input chunk
      pushes T4 eager-attention prompts past 4,100 tokens (O(seq^2) OOMs and ~65s prefill).
      Selecting only chunk-relevant terms plus a compact core set keeps prompts ~2,000-2,400
      tokens with identical spelling accuracy and ~2x faster Stage 3 throughput.
    """
    if not glossary_terms:
        return ""
    chunk_text = "\n".join(chunk_lines)
    chunk_prefixes: set[str] = set()
    for word in KANNADA_WORD_RE.findall(chunk_text):
        if len(word) >= 3:
            chunk_prefixes.add(word[:3])
        if len(word) >= 2:
            chunk_prefixes.add(word[:2])

    selected: list[str] = []
    seen: set[str] = set()
    # 1. All glossary terms whose Kannada word prefix appears in this chunk.
    for term in glossary_terms:
        if term in seen:
            continue
        term_words = KANNADA_WORD_RE.findall(term)
        if any((len(w) >= 3 and w[:3] in chunk_prefixes) for w in term_words):
            selected.append(term)
            seen.add(term)
            if len(selected) >= max_terms:
                break

    # 2. Fill remaining slots up to max_terms with top high-frequency core AIR terms.
    for term in core_terms:
        if len(selected) >= max_terms:
            break
        if term not in seen:
            selected.append(term)
            seen.add(term)

    if not selected:
        return ""
    return (
        "<glossary>\n"
        f"Common Akashvani Kannada spellings to prefer: {', '.join(selected)}\n"
        "</glossary>"
    )


def collect_station_roman_overrides(station_config: dict[str, object] | None) -> dict[str, str]:
    """Build `{kn_title: en_title}` overrides from `station_config.json` for CPU Stage 4."""
    overrides: dict[str, str] = {}
    if not station_config or not isinstance(station_config.get("stations"), dict):
        return overrides
    for st_cfg in station_config["stations"].values():  # type: ignore[union-attr]
        if not isinstance(st_cfg, dict):
            continue
        for bucket in (st_cfg.get("regular_slots", {}),):
            if isinstance(bucket, dict):
                for info in bucket.values():
                    if isinstance(info, dict) and info.get("kn") and info.get("en"):
                        overrides[str(info["kn"]).strip()] = str(info["en"]).strip()
        wk = st_cfg.get("weekly_slots", {})
        if isinstance(wk, dict):
            for day_map in wk.values():
                if isinstance(day_map, dict):
                    for info in day_map.values():
                        if isinstance(info, dict) and info.get("kn") and info.get("en"):
                            overrides[str(info["kn"]).strip()] = str(info["en"]).strip()
    return overrides


def collect_station_kannada_terms(station_config: dict[str, object] | None) -> tuple[list[str], list[str]]:
    """Collect unique Kannada show titles and individual Kannada words from station regular/weekly slots.

    Returns ``(unique_titles, unique_words)`` so Stage 1 Whisper can condition on canonical
    show titles and Stage 3's in-memory glossary automatically includes every recurring show word.
    """
    if not station_config or not isinstance(station_config.get("stations"), dict):
        return [], []
    titles: list[str] = []
    words: list[str] = []
    seen_titles: set[str] = set()
    seen_words: set[str] = set()

    def _consume(slot_map: object) -> None:
        if not isinstance(slot_map, dict):
            return
        for info in slot_map.values():
            if not isinstance(info, dict):
                continue
            kn = str(info.get("kn") or "").strip()
            if not kn:
                continue
            if kn not in seen_titles and KANNADA_WORD_RE.search(kn):
                seen_titles.add(kn)
                titles.append(kn)
            for w in KANNADA_WORD_RE.findall(kn):
                if w not in seen_words:
                    seen_words.add(w)
                    words.append(w)

    for st_cfg in station_config["stations"].values():  # type: ignore[union-attr]
        if not isinstance(st_cfg, dict):
            continue
        _consume(st_cfg.get("regular_slots"))
        wk = st_cfg.get("weekly_slots")
        if isinstance(wk, dict):
            for day_map in wk.values():
                _consume(day_map)
    return titles, words


def _build_whisper_prompt_ids(
    processor: WhisperProcessor,
    station_config: dict[str, object] | None,
    device: str,
    logger: logging.Logger,
    max_prompt_tokens: int = 120,
) -> torch.Tensor | None:
    """Build Whisper ``prompt_ids`` from canonical Kannada show titles within a safe token budget."""
    titles, _ = collect_station_kannada_terms(station_config)
    if not titles or not hasattr(processor, "get_prompt_ids"):
        return None
    # Kannada UTF-8 script tokenizes to ~25-30 Whisper BPE tokens per title, so cap by actual
    # token count (<=120) to stay well within Whisper's 448 max_target_positions minus max_new_tokens.
    chosen_titles: list[str] = []
    chosen_raw_ids = None
    try:
        for title in titles:
            candidate_titles = [*chosen_titles, title]
            candidate_ids = processor.get_prompt_ids(", ".join(candidate_titles), return_tensors="pt")
            tok_len = int(candidate_ids.shape[-1]) if hasattr(candidate_ids, "shape") else len(candidate_ids)
            if tok_len > max_prompt_tokens:
                break
            chosen_titles = candidate_titles
            chosen_raw_ids = candidate_ids
        if chosen_raw_ids is None:
            return None
        prompt_ids = (
            chosen_raw_ids.to(device=device)
            if hasattr(chosen_raw_ids, "to")
            else torch.tensor(chosen_raw_ids, device=device)
        )
        tok_len = int(prompt_ids.shape[-1]) if hasattr(prompt_ids, "shape") else len(prompt_ids)
        logger.info(
            "Whisper initial_prompt enabled with %d Kannada show title(s) (%d tokens, cap=%d).",
            len(chosen_titles),
            tok_len,
            max_prompt_tokens,
        )
        return prompt_ids
    except Exception as exc:
        logger.warning("Skipping Whisper initial_prompt conditioning: %s", exc)
        return None


def _text_matches_slot_info(text: str, slot_info: dict[str, object]) -> bool:
    """Return True if `text` shares a meaningful Kannada title/alias token with `slot_info`."""
    candidates: list[str] = []
    kn = str(slot_info.get("kn") or "").strip()
    if kn:
        candidates.append(kn)
    aliases = slot_info.get("aliases")
    if isinstance(aliases, list):
        candidates.extend(str(a).strip() for a in aliases if str(a).strip())
    if not candidates:
        return False
    text_words = set(KANNADA_WORD_RE.findall(text))
    if not text_words:
        return False
    for cand in candidates:
        if cand in text:
            return True
        cand_words = [w for w in KANNADA_WORD_RE.findall(cand) if len(w) >= 3]
        if cand_words and any(w in text_words for w in cand_words):
            return True
    return False


def split_static_slot_lines(
    lines: list[str],
    day_slots: dict[str, dict[str, object]],
    field: str,
) -> tuple[list[str], dict[int, str]]:
    """Bypass LLM on CPU for `static: true` slots that have canonical `kn`+`en` and no extra guest text.

    Guards against overwriting truncated stubs or mismatched shows by verifying that the raw
    line actually matches the configured Kannada title/aliases.
    Returns `(lines_for_llm, bypassed_by_original_index)`.
    """
    if not day_slots:
        return lines, {}

    llm_lines: list[str] = []
    bypassed: dict[int, str] = {}
    for idx, ln in enumerate(lines):
        if ALT_SEPARATOR in ln:
            llm_lines.append(ln)
            continue
        m = _HHMM_TOKEN_RE.search(ln)
        if not m:
            llm_lines.append(ln)
            continue
        hhmm = f"{m.group(1)}{m.group(2)}"
        slot_cfg = day_slots.get(hhmm)
        if (
            slot_cfg
            and bool(slot_cfg.get("static", False))
            and str(slot_cfg.get("kn", "")).strip()
            and str(slot_cfg.get("en", "")).strip()
        ):
            kn = str(slot_cfg["kn"]).strip()
            val = str(slot_cfg[field]).strip()
            # Only bypass when raw line matches the configured show and has no extra guest details.
            if len(ln) <= max(60, len(kn) + 30) and _text_matches_slot_info(ln, slot_cfg):
                bypassed[idx] = f"{hhmm} {val}."
                continue
        llm_lines.append(ln)
    return llm_lines, bypassed


def merge_bypassed_lines(
    total_lines: int,
    llm_outputs: list[str],
    bypassed: dict[int, str],
) -> list[str]:
    """Re-insert CPU-bypassed static slot lines into their exact original line positions."""
    merged: list[str] = []
    llm_iter = iter(llm_outputs)
    for idx in range(total_lines):
        if idx in bypassed:
            merged.append(bypassed[idx])
        else:
            merged.append(next(llm_iter, ""))
    return merged

# Stage 4 prompt: Refined Kannada -> plain ASCII Romanized Kanglish (used only when STAGE4_ROMANIZE_MODE="llm").
ROMANIZE_PROMPT = """You are a Kannada-to-English transliterator (Romanizer) for Akashvani FM radio broadcasts.
Convert every numbered Kannada line ([L1], [L2], ...) inside <kannada_text> into natural, everyday Romanized English letters (plain ASCII a-z, A-Z, 0-9 only — NO diacritics like ā, ī, ṅ, ṭ).
Do NOT translate Kannada words into their English meanings — transliterate their sounds!
Examples:
- 'ನಮಸ್ಕಾರ' -> 'Namaskara'
- 'ಸಂಗೀತ' -> 'Sangeetha'
- 'ಚಿತ್ರಗೀತೆಗಳು' -> 'Chitrageethegalu'
- 'ಆಕಾಶವಾಣಿ ಮೈಸೂರು' -> 'Akashvani Mysuru'
- English loanwords written in Kannada script should use normal English spelling: 'ಡಾಕ್ಟರ್' -> 'Doctor', 'ಪ್ರೊಫೆಸರ್' -> 'Professor', 'ಕ್ಲಿನಿಕ್' -> 'Clinic', 'ಗೇಮ್ ಶೋ' -> 'Game Show'.
STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, or add lines.
2. Keep all 4-digit times (e.g. 0745, 1945) unchanged. NEVER refuse or add commentary.
3. Output ONLY the numbered Romanized lines ([L1] ...)."""


# ---------------------------------------------------------------------------
# Fast Deterministic CPU Kannada -> Plain ASCII Romanizer (Stage 4 default)
# ---------------------------------------------------------------------------

# Common AIR radio English loanwords and standard proper-noun spellings so CPU
# transliteration outputs natural English spellings instead of raw phonetic approximations.
KN_ROMAN_OVERRIDES: dict[str, str] = {
    "ಆಕಾಶವಾಣಿ": "Akashvani",
    "ಮೈಸೂರು": "Mysuru",
    "ಧಾರವಾಡ": "Dharwad",
    "ಬೆಂಗಳೂರು": "Bengaluru",
    "ಕರ್ನಾಟಕ": "Karnataka",
    "ಕನ್ನಡ": "Kannada",
    "ಹಿಂದಿ": "Hindi",
    "ಸಂಗೀತ": "Sangeetha",
    "ಕಾರ್ಯಕ್ರಮ": "Karyakrama",
    "ಚಿತ್ರಗೀತೆಗಳು": "Chitrageethegalu",
    "ಭಾವಗೀತೆಗಳು": "Bhavageethegalu",
    "ಭಕ್ತಿಗೀತೆಗಳು": "Bhaktigeethegalu",
    "ಆಯುಷ್ವಾಣಿ": "Ayushvani",
    "ಕೃಷಿರಂಗ": "Krishiranga",
    "ಯೋಗವಾಣಿ": "Yogavani",
    "ಯುವವಾಣಿ": "Yuvavani",
    "ಡಾಕ್ಟರ್": "Doctor",
    "ಪ್ರೊಫೆಸರ್": "Professor",
    "ಕ್ಲಿನಿಕ್": "Clinic",
    "ಕ್ಯಾನ್ಸರ್": "Cancer",
    "ರೇಡಿಯೋ": "Radio",
    "ಎಫ್ಎಂ": "FM",
    "ಹ್ಯಾಪಿ": "Happy",
    "ಜರ್ನಿ": "Journey",
    "ಲೈವ್": "Live",
    "ಫೋನ್": "Phone",
    "ಫೋನಿನ್": "Phone-in",
    "ಸ್ಪೆಷಲ್": "Special",
    "ಸೊಸೈಟಿ": "Society",
    "ಚಾಪ್ಟರ್": "Chapter",
    "ಪ್ರೋಗ್ರಾಮ್": "Program",
    "ಮ್ಯೂಸಿಕ್": "Music",
    "ಸ್ಕೂಲ್": "School",
    "ಕಾಲೇಜ್": "College",
    "ಯೂನಿವರ್ಸಿಟಿ": "University",
    "ಇಂಡಿಯನ್": "Indian",
    "ಇಂಟರ್ನ್ಯಾಷನಲ್": "International",
    "ಮಾಸ್ಟರ್": "Master",
    "ಅಥ್ಲೀಟ್": "Athlete",
    "ಪಾರ್ಲಿಮೆಂಟ್": "Parliament",
    "ರಿವ್ಯೂ": "Review",
    "ಏಡ್ಸ್": "AIDS",
    "ಎಚ್ಐವಿ": "HIV",
    "ಸಿಡಾಕ್": "CDAC",
    "ಸೀಡಾಕ್": "CDAC",
    "ಗೋಲ್ಡ್": "Gold",
    "ಲೋನ್": "Loan",
    "ಆನ್ಲೈನ್": "Online",
    "ಟೌನ್": "Town",
    "ಹಾಲ್": "Hall",
    "ಪೋಸ್ಟ್": "Post",
    "ಆಫೀಸ್": "Office",
    "ಮಿಷನ್": "Mission",
    "ಸ್ಟಾಕ್": "Stock",
    "ಟೈಮ್": "Time",
    "ಟೀ": "Tea",
    "ಮೆಗಾಹರ್ಟ್ಸ್": "MHz",
}

_KN_VOWELS: dict[str, str] = {
    "ಅ": "a", "ಆ": "aa", "ಇ": "i", "ಈ": "ee", "ಉ": "u", "ಊ": "oo",
    "ಋ": "ru", "ಎ": "e", "ಏ": "e", "ಐ": "ai", "ಒ": "o", "ಓ": "o", "ಔ": "au",
}
_KN_MATRAS: dict[str, str] = {
    "ಾ": "a", "ಿ": "i", "ೀ": "ee", "ು": "u", "ೂ": "oo", "ೃ": "ru",
    "ೆ": "e", "ೇ": "e", "ೈ": "ai", "ೊ": "o", "ೋ": "o", "ೌ": "au",
    "ೕ": "", "ೖ": "i",  # Stray decomposed Kannada length marks (U+0CD5 / U+0CD6)
}
_KN_CONSONANTS: dict[str, str] = {
    "ಕ": "k", "ಖ": "kh", "ಗ": "g", "ಘ": "gh", "ಙ": "ng",
    "ಚ": "ch", "ಛ": "chh", "ಜ": "j", "ಝ": "jh", "ಞ": "ny",
    "ಟ": "t", "ಠ": "th", "ಡ": "d", "ಢ": "dh", "ಣ": "n",
    "ತ": "t", "ಥ": "th", "ದ": "d", "ಧ": "dh", "ನ": "n",
    "ಪ": "p", "ಫ": "ph", "ಬ": "b", "ಭ": "bh", "ಮ": "m",
    "ಯ": "y", "ರ": "r", "ಱ": "r", "ಲ": "l", "ವ": "v",
    "ಶ": "sh", "ಷ": "sh", "ಸ": "s", "ಹ": "h", "ಳ": "l", "ೞ": "l",
}
_KN_HALANT = "್"
_KN_ANUSVARA = "ಂ"
_KN_VISARGA = "ಃ"
_KN_WORD_TOKEN_RE = re.compile(r"[\u0C80-\u0CFF]+")


def _romanize_kannada_word(word: str) -> str:
    """Convert a single Kannada-script word into plain ASCII Kanglish."""
    if word in KN_ROMAN_OVERRIDES:
        return KN_ROMAN_OVERRIDES[word]

    out: list[str] = []
    i = 0
    n = len(word)
    while i < n:
        ch = word[i]
        # Special conjuncts: ಕ್ಷ -> ksh, ಜ್ಞ -> jn
        if ch == "ಕ" and i + 2 < n and word[i + 1] == _KN_HALANT and word[i + 2] == "ಷ":
            out.append("ksh")
            i += 3
            if i < n and word[i] in _KN_MATRAS:
                out.append(_KN_MATRAS[word[i]])
                i += 1
            elif i < n and word[i] == _KN_HALANT:
                i += 1
            else:
                out.append("a")
            continue
        if ch == "ಜ" and i + 2 < n and word[i + 1] == _KN_HALANT and word[i + 2] == "ಞ":
            out.append("jn")
            i += 3
            if i < n and word[i] in _KN_MATRAS:
                out.append(_KN_MATRAS[word[i]])
                i += 1
            elif i < n and word[i] == _KN_HALANT:
                i += 1
            else:
                out.append("a")
            continue

        if ch in _KN_CONSONANTS:
            out.append(_KN_CONSONANTS[ch])
            nxt = word[i + 1] if i + 1 < n else ""
            if nxt == _KN_HALANT:
                i += 2
            elif nxt in _KN_MATRAS:
                out.append(_KN_MATRAS[nxt])
                i += 2
            else:
                out.append("a")
                i += 1
        elif ch in _KN_VOWELS:
            out.append(_KN_VOWELS[ch])
            i += 1
        elif ch == _KN_ANUSVARA:
            nxt = word[i + 1] if i + 1 < n else ""
            # Labials (ಪ, ಫ, ಬ, ಭ, ಮ) take 'm'; others take 'n'.
            out.append("m" if nxt in ("ಪ", "ಫ", "ಬ", "ಭ", "ಮ", "") else "n")
            i += 1
        elif ch == _KN_VISARGA:
            out.append("h")
            i += 1
        elif ch in _KN_MATRAS:
            out.append(_KN_MATRAS[ch])
            i += 1
        elif ch == _KN_HALANT:
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def romanize_kannada_cpu(
    text: str,
    extra_overrides: dict[str, str] | None = None,
) -> str:
    """Fast, deterministic CPU transliteration of Kannada text into plain ASCII Kanglish.

    Preserves exact line-by-line structure, 4-digit 24h times, and punctuation in <0.05s/file.
    """
    import unicodedata

    text = unicodedata.normalize("NFC", text).translate(KANNADA_DIGITS)
    overrides = {**KN_ROMAN_OVERRIDES, **(extra_overrides or {})}
    # Apply multi-word phrase overrides first (e.g. canonical show names from station_config.json).
    phrase_overrides = sorted(
        ((k, v) for k, v in overrides.items() if " " in k),
        key=lambda item: -len(item[0]),
    )
    out_lines: list[str] = []
    for line in text.splitlines():
        for k_phrase, v_phrase in phrase_overrides:
            if k_phrase in line:
                line = line.replace(k_phrase, v_phrase)
        rom = _KN_WORD_TOKEN_RE.sub(
            lambda m: overrides.get(m.group(0), _romanize_kannada_word(m.group(0))),
            line,
        )
        # Capitalize the first alphabetical character on each line for readability.
        for idx, ch in enumerate(rom):
            if ch.isalpha():
                rom = rom[:idx] + ch.upper() + rom[idx + 1 :]
                break
        out_lines.append(rom)
    return "\n".join(out_lines)


# ---------------------------------------------------------------------------
# Shared Logging, Path & GPU Utilities
# ---------------------------------------------------------------------------


# Indian Standard Time (UTC+05:30) for all Colab console logs, Drive logs, and glossary timestamps.
IST_TZ = timezone(timedelta(hours=5, minutes=30))


def _ist_converter(timestamp: float | None = None) -> time.struct_time:
    """Convert epoch seconds to Indian Standard Time (IST, UTC+05:30) for logging formatters."""
    ts = timestamp if timestamp is not None else time.time()
    return datetime.fromtimestamp(ts, tz=IST_TZ).timetuple()


class Console100Formatter(logging.Formatter):
    """Compact console formatter that wraps every line to at most `max_width` chars (IST timestamps).

    Uses a 16-char prefix (`HH:MM:SS [INFO] `) so status lines fit cleanly on a single
    row, while long paths or summaries wrap with aligned indentation under 100 chars.
    """

    converter = staticmethod(_ist_converter)

    LEVEL_SHORT = {
        "DEBUG": "DEBG",
        "INFO": "INFO",
        "WARNING": "WARN",
        "ERROR": "ERRO",
        "CRITICAL": "CRIT",
    }

    def __init__(self, max_width: int = CONSOLE_MAX_WIDTH) -> None:
        super().__init__(datefmt="%H:%M:%S")
        self.max_width = max_width

    def format(self, record: logging.LogRecord) -> str:
        ts = self.formatTime(record, self.datefmt)
        lvl = self.LEVEL_SHORT.get(record.levelname, record.levelname[:4])
        prefix = f"{ts} [{lvl}] "
        msg = record.getMessage()

        wrapped_lines: list[str] = []
        for idx, raw_line in enumerate(msg.splitlines() or [""]):
            first_prefix = prefix if idx == 0 else (" " * len(prefix))
            if len(first_prefix) + len(raw_line) <= self.max_width:
                wrapped_lines.append(first_prefix + raw_line)
            else:
                wrapped_lines.append(
                    textwrap.fill(
                        raw_line,
                        width=self.max_width,
                        initial_indent=first_prefix,
                        subsequent_indent=" " * len(prefix),
                        break_long_words=True,
                        break_on_hyphens=False,
                    )
                )

        if record.exc_info:
            exc_text = self.formatException(record.exc_info)
            for line in exc_text.splitlines():
                wrapped_lines.append(
                    line[: self.max_width] if len(line) > self.max_width else line
                )

        return "\n".join(wrapped_lines)


def short_label(name: str, max_len: int = 26) -> str:
    """Shorten a long relative path/filename so status lines fit cleanly on one row."""
    if len(name) <= max_len:
        return name
    return "..." + name[-(max_len - 3) :]


def format_duration(seconds: float) -> str:
    """Format elapsed seconds compactly for 100-col console logs (e.g. '14.2s', '3m12s', '1h05m')."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    total_sec = int(round(seconds))
    mins, secs = divmod(total_sec, 60)
    if mins < 60:
        return f"{mins}m{secs:02d}s"
    hours, mins = divmod(mins, 60)
    return f"{hours}h{mins:02d}m"


def configure_logger(log_path: Path) -> logging.Logger:
    """Configure dual logging: INFO+ to Google Drive file, DEBUG+INFO (<=100 cols) to console.

    Transcripts, translations, and Romanized text are never logged to either destination.
    """
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("kannada_4stage_pipeline")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    if logger.handlers:
        for handler in list(logger.handlers):
            handler.close()
            logger.removeHandler(handler)

    file_formatter = logging.Formatter(
        fmt="%(asctime)s IST [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    file_formatter.converter = _ist_converter

    file_handler = logging.FileHandler(log_path, mode="a", encoding="utf-8")
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(file_formatter)
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.DEBUG)
    console_handler.setFormatter(Console100Formatter(max_width=CONSOLE_MAX_WIDTH))
    logger.addHandler(console_handler)

    return logger


def free_gpu_memory(*objs: object) -> None:
    """Delete model/processor references and reclaim CUDA VRAM between pipeline stages."""
    for obj in objs:
        del obj
    gc.collect()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()


def format_rel_path(path: Path, base_dir: Path) -> str:
    """Return a clean relative path string for logging, falling back to filename."""
    try:
        return str(path.relative_to(base_dir))
    except ValueError:
        return path.name


def get_hf_token() -> str | None:
    """Resolve HF_TOKEN from environment variables or Colab Secrets (required for gated Gemma).

    Strips surrounding whitespace so empty or blank strings are treated as missing.
    """
    token = (os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN") or "").strip()
    if token:
        return token
    try:
        from google.colab import userdata

        secret = userdata.get("HF_TOKEN")
        if isinstance(secret, str) and secret.strip():
            return secret.strip()
        return None
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Stage 1: Recursive WAV -> Raw Kannada Transcript (Silero VAD + Whisper)
# ---------------------------------------------------------------------------


def build_raw_kannada_path(wav_path: Path, label: str = ASR_LABEL) -> Path:
    """Build the Stage 1 raw Kannada transcript path alongside the source WAV."""
    return wav_path.with_name(f"{wav_path.stem}_{label}_kannada.txt")


# Thread-local cache so each CPU VAD worker thread gets its own private ~2 MB Silero
# RNN instance (Silero VAD mutates internal hidden state per call and is not thread-safe).
_VAD_THREAD_LOCAL = threading.local()


def load_silero_vad() -> tuple[torch.nn.Module, Callable]:
    """Load Silero VAD to detect speech pauses (downloads/caches Torch Hub repo on first call)."""
    # Upstream silero-vad hubconf still loads its TorchScript archive via torch.jit.load,
    # which emits a benign FutureWarning on PyTorch 2.6+ for every worker thread.
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message=r".*torch\.jit\.load.*deprecated.*",
            category=FutureWarning,
        )
        vad_model, utils = torch.hub.load(
            repo_or_dir="snakers4/silero-vad",
            model="silero_vad",
            force_reload=False,
            onnx=False,
            trust_repo=True,
        )
    return vad_model, utils[0]


def _get_thread_local_vad() -> tuple[torch.nn.Module, Callable]:
    """Return this worker thread's private Silero VAD model + timestamp helper."""
    cached = getattr(_VAD_THREAD_LOCAL, "vad_pair", None)
    if cached is None:
        cached = load_silero_vad()
        _VAD_THREAD_LOCAL.vad_pair = cached
    return cached


def get_pause_separated_ranges(
    audio: np.ndarray,
    vad_model: torch.nn.Module,
    get_speech_timestamps: Callable,
    sr: int = SAMPLE_RATE,
    min_pause_sec: float = MIN_PAUSE_SEC,
    max_segment_sec: float = MAX_SEGMENT_SEC,
) -> list[tuple[int, int]]:
    """Return pause-separated `(start, end)` sample offsets capped at `max_segment_sec`.

    Returning integer offsets instead of audio slices keeps RAM usage low when scanning
    many files across subdirectories.
    """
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
    return f"{cleaned}{fullstop}" if cleaned else ""


def load_whisper_model_t4(
    model_id: str = ASR_MODEL_ID,
    hf_token: str | None = None,
) -> tuple[WhisperProcessor, WhisperForConditionalGeneration, float]:
    """Load the Whisper model onto GPU in fp16 and measure GPU load time."""
    assert torch.cuda.is_available(), "Select a GPU (T4/L4/A100) runtime in Colab first."
    device = "cuda"
    dtype = torch.float16
    resolved_token = hf_token or get_hf_token()

    torch.cuda.synchronize()
    load_start = time.perf_counter()

    processor = WhisperProcessor.from_pretrained(model_id, token=resolved_token)
    # PyTorch SDPA (Flash/Memory-Efficient Attention) speeds up Whisper encoder/decoder
    # attention on Ada (L4) and Ampere (A100) GPUs with identical FP16 outputs; fall back
    # cleanly if an older transformers build rejects attn_implementation.
    try:
        model = WhisperForConditionalGeneration.from_pretrained(
            model_id, dtype=dtype, token=resolved_token, attn_implementation="sdpa"
        ).to(device)
    except (TypeError, ValueError):
        model = WhisperForConditionalGeneration.from_pretrained(
            model_id, dtype=dtype, token=resolved_token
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
    return processor, model, time.perf_counter() - load_start


def _load_wav_mono_16k(wav_path: Path, target_sr: int = SAMPLE_RATE) -> np.ndarray:
    """Load an audio file as 16 kHz mono float32, preferring fast C-backed `soundfile.read`.

    Why this exists:
      Our pre-converted schedule WAVs are already 16 kHz mono PCM (`*_16k.wav`).
      Reading them with `soundfile.read` skips `librosa.load`'s Python resampling and
      audioread/ffmpeg fallback checks (~5x-10x faster, and safe to run inside background
      `ThreadPoolExecutor` threads because `libsndfile` releases the GIL). Falls back to
      `librosa.load` if `soundfile` is unavailable or encounters a non-PCM codec.
    """
    if sf is not None:
        try:
            audio, sr = sf.read(str(wav_path), dtype="float32", always_2d=False)
            if audio.ndim > 1:
                audio = audio.mean(axis=1, dtype=np.float32)
            if sr != target_sr:
                audio = librosa.resample(audio, orig_sr=sr, target_sr=target_sr)
            return np.asarray(audio, dtype=np.float32)
        except Exception:
            pass
    audio, _ = librosa.load(wav_path, sr=target_sr, mono=True)
    return np.asarray(audio, dtype=np.float32)


def _load_and_vad_single_wav(
    wav_path: Path,
    audio_dir: Path,
    logger: logging.Logger,
) -> tuple[Path, list[np.ndarray] | None, Exception | None]:
    """Single-pass CPU worker: read WAV once via soundfile, run thread-local Silero VAD, slice."""
    rel_wav = format_rel_path(wav_path, audio_dir)
    seg_start = time.perf_counter()
    try:
        audio = _load_wav_mono_16k(wav_path)
        vad_model, get_speech_timestamps = _get_thread_local_vad()
        ranges = get_pause_separated_ranges(audio, vad_model, get_speech_timestamps)
        segs = [audio[s:e] for s, e in ranges]
        dur_sec = len(audio) / SAMPLE_RATE
        del audio
        logger.debug(
            "VAD %s (%.1fs) -> %d segments in %.2fs",
            rel_wav,
            dur_sec,
            len(segs),
            time.perf_counter() - seg_start,
        )
        return wav_path, segs, None
    except Exception as exc:
        return wav_path, None, exc


def _load_and_vad_file_group(
    wav_paths: list[Path],
    audio_dir: Path,
    logger: logging.Logger,
    vad_workers: int,
) -> list[tuple[Path, list[np.ndarray] | None, Exception | None]]:
    """Read + Silero-VAD + slice a group of WAV files in parallel across CPU worker threads.

    Executed in the background while the GPU runs Whisper on the previous file group,
    hiding both Google Drive I/O and Silero VAD latency behind GPU inference and avoiding
    any second disk read of the same WAV file.
    """
    with ThreadPoolExecutor(max_workers=vad_workers) as vad_pool:
        futures = [
            vad_pool.submit(_load_and_vad_single_wav, p, audio_dir, logger)
            for p in wav_paths
        ]
        return [f.result() for f in futures]


class _GenerationHeartbeatStreamer(BaseStreamer):
    """Zero-overhead `transformers` streamer that emits periodic console-only DEBUG heartbeats.

    Why this exists:
      On a T4 GPU, a single Gemma-2 sub-batch (`bs=6`, `max_new=1024`) can take 3-5 minutes
      inside `model.generate()`. Counting decode steps inside `put()` proves the GPU is
      actively generating tokens (with live `tok/s` and reserved VRAM) without printing any
      transcript text or adding GPU synchronization overhead.
    """

    def __init__(
        self,
        logger: logging.Logger | None,
        label: str,
        max_new_tokens: int | None = None,
        interval_sec: float = HEARTBEAT_INTERVAL_SEC,
        skip_first_prompt: bool = True,
    ) -> None:
        self._logger = logger
        self._label = label
        self._max_new_tokens = max_new_tokens
        self._interval_sec = interval_sec
        self._skip_first_prompt = skip_first_prompt
        self._seen_first = False
        self._start_ts = time.perf_counter()
        self._last_log_ts = self._start_ts
        self.tokens_generated = 0

    def put(self, value: object) -> None:
        # Decoder-only LLMs emit the full prompt tensor on the first `put()` call.
        if self._skip_first_prompt and not self._seen_first:
            self._seen_first = True
            return
        self.tokens_generated += 1
        if self._logger is None:
            return
        now = time.perf_counter()
        if (now - self._last_log_ts) < self._interval_sec:
            return
        self._last_log_ts = now
        elapsed = max(1e-3, now - self._start_ts)
        tok_s = self.tokens_generated / elapsed
        vram_part = ""
        if torch.cuda.is_available():
            try:
                vram_gb = torch.cuda.memory_reserved(0) / (1024 ** 3)
                vram_part = f" | vram={vram_gb:.1f}G"
            except Exception:
                pass
        tok_str = (
            f"{self.tokens_generated}/{self._max_new_tokens} tok"
            if self._max_new_tokens is not None
            else f"{self.tokens_generated} tok"
        )
        self._logger.debug(
            "[HEARTBT ] %s | %s (%.1f tok/s)%s | %s",
            self._label,
            tok_str,
            tok_s,
            vram_part,
            format_duration(elapsed),
        )

    def end(self) -> None:
        return


def transcribe_segments_batched(
    segments: list[np.ndarray],
    processor: WhisperProcessor,
    model: WhisperForConditionalGeneration,
    fullstop: str = FULL_STOP,
    batch_size: int = ASR_BATCH_SIZE,
    sort_by_duration: bool = True,
    logger: logging.Logger | None = None,
    prompt_ids: torch.Tensor | None = None,
) -> tuple[list[str], float]:
    """Transcribe audio segments in duration-sorted GPU batches with CPU mel prefetching.

    Returns ``(decoded_lines_in_original_order, gpu_seconds)`` with exact 1-to-1
    positional correspondence to ``segments`` (empty strings preserved for silent clips
    so callers can map multi-file mega-batches back to individual files cleanly).

    Optimizations:
      - **Duration sorting** (longest-first): groups clips of similar length into the
        same Whisper batch so short 3s clips don't stall waiting for a 28s clip's
        autoregressive decode loop, and any peak VRAM spike hits batch 0 immediately.
      - **Overlapped CPU mel extraction**: computes the next batch's log-Mel
        ``input_features`` on a background thread while the GPU runs ``model.generate``.
      - **Automatic OOM halving**: catches ``torch.OutOfMemoryError``, frees CUDA cache,
        halves the active batch size (down to 1), and retries cleanly.
    """
    n_segs = len(segments)
    if n_segs == 0:
        return [], 0.0

    device = "cuda"
    dtype = torch.float16

    # Longest-first ordering maximizes GPU decode efficiency and exposes peak VRAM early.
    if sort_by_duration and n_segs > 1:
        order = sorted(range(n_segs), key=lambda i: len(segments[i]), reverse=True)
    else:
        order = list(range(n_segs))

    ordered_segs = [segments[i] for i in order]
    ordered_lines: list[str] = [""] * n_segs

    def _extract_features(batch_audio: list[np.ndarray]) -> tuple[torch.Tensor, torch.Tensor]:
        out = processor(
            batch_audio,
            sampling_rate=SAMPLE_RATE,
            return_tensors="pt",
            return_attention_mask=True,
        )
        return out.input_features, out.attention_mask

    torch.cuda.synchronize()
    infer_start = time.perf_counter()

    cur_bs = max(1, batch_size)
    pos = 0
    with ThreadPoolExecutor(max_workers=1) as mel_pool:
        # Kick off mel extraction for the very first batch immediately.
        first_end = min(n_segs, cur_bs)
        next_future = mel_pool.submit(_extract_features, ordered_segs[0:first_end])
        next_span = (0, first_end)

        while pos < n_segs:
            if next_future is not None and next_span[0] == pos and (next_span[1] - pos) <= cur_bs:
                cpu_features, cpu_attn_mask = next_future.result()
                batch_end = next_span[1]
                next_future = None
            else:
                batch_end = min(n_segs, pos + cur_bs)
                cpu_features, cpu_attn_mask = _extract_features(ordered_segs[pos:batch_end])

            # Overlap CPU mel extraction for the NEXT batch while GPU decodes THIS batch.
            if batch_end < n_segs and next_future is None:
                ahead_end = min(n_segs, batch_end + cur_bs)
                next_future = mel_pool.submit(_extract_features, ordered_segs[batch_end:ahead_end])
                next_span = (batch_end, ahead_end)

            input_features = None
            attention_mask = None
            pred_ids = None
            try:
                input_features = cpu_features.to(device=device, dtype=dtype, non_blocking=True)
                attention_mask = cpu_attn_mask.to(device=device, non_blocking=True)
                asr_streamer = _GenerationHeartbeatStreamer(
                    logger=logger,
                    label=f"ASR segs={pos + 1}-{batch_end}/{n_segs} (bs={batch_end - pos})",
                    max_new_tokens=None,
                    skip_first_prompt=False,
                )
                with torch.no_grad():
                    # no_speech_threshold=None prevents a transformers fallback UnboundLocalError.
                    gen_kwargs: dict[str, object] = {
                        "attention_mask": attention_mask,
                        "condition_on_prev_tokens": False,
                        "no_speech_threshold": None,
                        "streamer": asr_streamer,
                    }
                    if prompt_ids is not None:
                        gen_kwargs["prompt_ids"] = prompt_ids
                    pred_ids = model.generate(input_features, **gen_kwargs)
                decoded = processor.batch_decode(
                    pred_ids,
                    skip_special_tokens=True,
                    clean_up_tokenization_spaces=False,
                )
                for offset, raw_text in enumerate(decoded):
                    ordered_lines[pos + offset] = format_line_with_fullstop(raw_text, fullstop=fullstop)
                pos = batch_end
            except torch.OutOfMemoryError:
                input_features = None
                attention_mask = None
                pred_ids = None
                cpu_features = None
                cpu_attn_mask = None
                torch.cuda.empty_cache()
                if cur_bs <= 1:
                    raise
                new_bs = max(1, cur_bs // 2)
                if logger is not None:
                    logger.warning(
                        "[oom-asr] Whisper OOM at batch=%d -> halving to batch=%d",
                        cur_bs,
                        new_bs,
                    )
                cur_bs = new_bs
                next_future = None  # Discard oversized prefetched batch
            finally:
                input_features = None
                attention_mask = None
                pred_ids = None

    torch.cuda.synchronize()
    elapsed = time.perf_counter() - infer_start

    # Restore exact original segment ordering.
    restored = [""] * n_segs
    for sorted_idx, orig_idx in enumerate(order):
        restored[orig_idx] = ordered_lines[sorted_idx]
    return restored, elapsed


def run_stage1_asr(
    audio_dir: Path,
    logger: logging.Logger,
    asr_model_id: str = ASR_MODEL_ID,
    asr_label: str = ASR_LABEL,
    delete_wav_on_success: bool = DELETE_WAV_ON_SUCCESS,
    pipeline_start_ts: float | None = None,
    asr_batch_size: int = ASR_BATCH_SIZE,
    asr_file_group_size: int = ASR_FILE_GROUP_SIZE,
) -> dict[str, float | int]:
    """Stage 1: Recursively convert all pending .wav files to pause-separated Kannada .txt.

    Uses cross-file mega-batching (pooling VAD segments across ``asr_file_group_size``
    files at a time), duration-sorted Whisper batching, and background ``soundfile``
    prefetching so Google Drive I/O and CPU mel extraction overlap with GPU inference.
    """
    start_ref = pipeline_start_ts if pipeline_start_ts is not None else time.perf_counter()
    # Fail fast inside Stage 1 itself before scanning WAVs or loading Silero VAD / Whisper
    # (so direct callers of `run_stage1_asr` never waste GPU minutes without HF_TOKEN).
    hf_token = get_hf_token()
    if not hf_token:
        msg = (
            "HF_TOKEN is not available. Add HF_TOKEN in Google Colab Secrets "
            "(or set the HF_TOKEN environment variable) before running Stage 1."
        )
        logger.error(msg)
        raise RuntimeError(msg)

    logger.info(
        "--- Stage 1: WAV -> Raw Kannada ASR (%s, batch=%d, file_group=%d) ---",
        asr_model_id,
        asr_batch_size,
        asr_file_group_size,
    )
    wav_files = sorted(
        p for p in audio_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".wav"
    )
    logger.info("Stage 1 discovered %d .wav file(s).", len(wav_files))

    pending_wavs: list[Path] = []
    skipped = 0
    for wav_path in wav_files:
        out_path = build_raw_kannada_path(wav_path, asr_label)
        rel_wav = format_rel_path(wav_path, audio_dir)
        if out_path.exists():
            skipped += 1
            logger.info("[skip-asr] %s -> %s already exists", rel_wav, out_path.name)
        else:
            pending_wavs.append(wav_path)

    if not pending_wavs:
        logger.info("Stage 1: no pending .wav files (skipped=%d).", skipped)
        return {"done": 0, "skipped": skipped, "failed": 0, "deleted": 0, "load_sec": 0.0, "conv_sec": 0.0}

    # Warm-load Silero VAD once on the main thread so the Torch Hub repo is cached on disk
    # before parallel CPU worker threads instantiate their own private ~2 MB RNN copies.
    vad_workers = max(ASR_PREFETCH_WORKERS, min(4, os.cpu_count() or 2))
    logger.debug(
        "Warming Silero VAD cache for %d pending .wav file(s) (vad_workers=%d)...",
        len(pending_wavs),
        vad_workers,
    )
    try:
        warm_vad, _ = load_silero_vad()
        del warm_vad
    except Exception as exc:
        logger.exception("[fail-vad-load] Could not load Silero VAD: %s", exc)
        return {"done": 0, "skipped": skipped, "failed": len(pending_wavs), "deleted": 0, "load_sec": 0.0, "conv_sec": 0.0}

    done = 0
    failed = 0
    deleted = 0
    load_sec = 0.0
    conv_sec = 0.0
    processor = None
    model = None

    try:
        logger.info("Loading ASR model %s for %d pending file(s)...", asr_model_id, len(pending_wavs))
        processor, model, load_sec = load_whisper_model_t4(asr_model_id, hf_token=hf_token)
        logger.info("Loaded ASR model in %.2fs", load_sec)

        # Build optional Whisper prompt_ids from station_config.json + regular_programs.yaml
        # so Whisper is biased toward canonical Kannada show names during Stage 1 decoding.
        asr_station_cfg = load_station_config(
            audio_dir / STATION_CONFIG_FILENAME,
            logger=logger,
            schedule_path=audio_dir / CAPTURE_SCHEDULE_FILENAME,
            regular_programs_path=audio_dir / REGULAR_PROGRAMS_FILENAME,
        )
        whisper_prompt_ids = _build_whisper_prompt_ids(processor, asr_station_cfg, "cuda", logger)

        total_asr = len(pending_wavs)
        group_size = max(1, asr_file_group_size)
        file_groups = [
            pending_wavs[i : i + group_size]
            for i in range(0, total_asr, group_size)
        ]
        total_groups = len(file_groups)

        # Single-pass pipelining: while the GPU runs Whisper on Group G, background CPU
        # threads read Group G+1 via soundfile, run per-thread Silero VAD in parallel,
        # and slice its speech segments (eliminating both upfront VAD wait and 2x Drive I/O).
        processed_count = 0
        with ThreadPoolExecutor(max_workers=1) as group_prefetch_pool:
            next_group_future = group_prefetch_pool.submit(
                _load_and_vad_file_group, file_groups[0], audio_dir, logger, vad_workers
            )

            for g_idx, group_paths in enumerate(file_groups, 1):
                loaded_group = next_group_future.result()
                if g_idx < total_groups:
                    next_group_future = group_prefetch_pool.submit(
                        _load_and_vad_file_group, file_groups[g_idx], audio_dir, logger, vad_workers
                    )

                # Flatten all valid files in this group into one cross-file mega-batch.
                pooled_segments: list[np.ndarray] = []
                file_spans: list[tuple[Path, int, int]] = []  # (wav_path, start_idx, end_idx)
                for wav_path, segs, load_exc in loaded_group:
                    rel_wav = format_rel_path(wav_path, audio_dir)
                    if load_exc is not None or segs is None:
                        failed += 1
                        processed_count += 1
                        logger.exception("[fail-asr] %s: %s", rel_wav, load_exc)
                        continue
                    s_start = len(pooled_segments)
                    pooled_segments.extend(segs)
                    file_spans.append((wav_path, s_start, len(pooled_segments)))

                if not file_spans:
                    continue

                logger.info(
                    "[asr-group] (%d/%d) %d file(s) | pooled_segments=%d | batch=%d",
                    g_idx,
                    total_groups,
                    len(file_spans),
                    len(pooled_segments),
                    asr_batch_size,
                )

                try:
                    decoded_all, group_gpu_sec = transcribe_segments_batched(
                        pooled_segments,
                        processor,
                        model,
                        batch_size=asr_batch_size,
                        sort_by_duration=True,
                        logger=logger,
                        prompt_ids=whisper_prompt_ids,
                    )
                except Exception as exc:
                    # If the entire mega-batch failed unexpectedly, log every file in the group.
                    for wav_path, _, _ in file_spans:
                        failed += 1
                        processed_count += 1
                        logger.exception(
                            "[fail-asr] %s: %s", format_rel_path(wav_path, audio_dir), exc
                        )
                    del pooled_segments
                    continue

                del pooled_segments
                conv_sec += group_gpu_sec
                total_group_segs = max(1, sum(e - s for _, s, e in file_spans))

                # Reassemble and write each file's transcript immediately for crash-resumability.
                for wav_path, s_start, s_end in file_spans:
                    processed_count += 1
                    rel_wav = format_rel_path(wav_path, audio_dir)
                    out_path = build_raw_kannada_path(wav_path, asr_label)
                    file_lines = [ln for ln in decoded_all[s_start:s_end] if ln]
                    transcript_text = "\n".join(file_lines)
                    line_count = len(file_lines)
                    # Proportional GPU time attributed to this file by segment share.
                    file_sec = group_gpu_sec * ((s_end - s_start) / total_group_segs)

                    try:
                        out_path.write_text(transcript_text, encoding="utf-8")
                        done += 1
                        logger.info(
                            "[done-asr] %s | lines=%d | time=%.2fs -> %s",
                            rel_wav,
                            line_count,
                            file_sec,
                            out_path.name,
                        )

                        # Delete source .wav immediately once its raw .txt output is verified on disk.
                        if delete_wav_on_success and out_path.is_file():
                            try:
                                wav_path.unlink()
                                deleted += 1
                                logger.info("[deleted] %s", rel_wav)
                            except Exception as del_exc:
                                logger.exception("[fail-delete] %s: %s", rel_wav, del_exc)
                    except Exception as exc:
                        failed += 1
                        logger.exception("[fail-asr] %s: %s", rel_wav, exc)

                    # Console-only live progress update with per-file ASR time and cumulative elapsed time.
                    logger.debug(
                        "[S1/4 ASR] %d/%d | %s | tot=%s | done=%d/%d pend=%d fail=%d\n-> %s",
                        processed_count,
                        total_asr,
                        format_duration(file_sec),
                        format_duration(time.perf_counter() - start_ref),
                        done,
                        total_asr,
                        total_asr - processed_count,
                        failed,
                        rel_wav,
                    )
    except Exception as exc:
        logger.exception("[fail-asr-load] Could not load %s: %s", asr_model_id, exc)
        failed += len(pending_wavs) - done
    finally:
        # Release Whisper VRAM completely before loading the 4-bit LLM for Stages 2-4.
        free_gpu_memory(model, processor)
        logger.debug("Freed GPU memory after Stage 1 ASR.")

    return {"done": done, "skipped": skipped, "failed": failed, "deleted": deleted, "load_sec": load_sec, "conv_sec": conv_sec}


# ---------------------------------------------------------------------------
# Deterministic Kannada Time Normalizer (e.g. 'ಏಳು ಗಂಟೆ ನಲವತ್ತೈದು' -> '0745'/'1945')
# ---------------------------------------------------------------------------

KN_HOUR_TOKENS: dict[str, int] = {
    "ಒಂದು": 1, "ಒಂದ": 1, "ಒಂದಕ್ಕೆ": 1, "ಒಂದೂ": 1, "ಮಧ್ಯಾಹ್ನವಾಂತ": 1, "1": 1,
    "ಎರಡು": 2, "ಎರಡ": 2, "ಎರಡಕ್ಕೆ": 2, "ಎರಡೂ": 2, "ಎರೆಡು": 2, "2": 2,
    "ಮೂರು": 3, "ಮೂರ": 3, "ಮೂರಕ್ಕೆ": 3, "ಮೂರೂ": 3, "ಮುರು": 3, "3": 3,
    "ನಾಲ್ಕು": 4, "ನಾಲ್ಕ": 4, "ನಾಲ್ಕಕ್ಕೆ": 4, "ನಾಲ್ಕೂ": 4, "ನಲ್ಕು": 4, "ನಲ್ಕ": 4, "ನಲ್ಕಕ್ಕೆ": 4, "ನಾಲಕು": 4, "4": 4,
    "ಐದು": 5, "ಐದ": 5, "ಐದಕ್ಕೆ": 5, "ಐದೂ": 5, "ಐತು": 5, "5": 5,
    "ಆರು": 6, "ಆರ": 6, "ಆರಕ್ಕೆ": 6, "ಆರೂ": 6, "ಅರು": 6, "ಅರ": 6, "ಅರವತ್ತು": 6, "ಆರ್ವೆ": 6, "ಸಂಜಾರು": 6, "6": 6,
    "ಏಳು": 7, "ಏಳ್": 7, "ಏಳ": 7, "ಏಳಕ್ಕೆ": 7, "ಏಳೂ": 7, "ಏಳುಗಡೆ": 7, "ಎಳು": 7, "ಎಳ": 7, "ಇಳು": 7, "ಎಪ್ಪತ್ತು": 7, "7": 7,
    "ಎಂಟು": 8, "ಎಂಟ": 8, "ಎಂಟಕ್ಕೆ": 8, "ಎಂಟೂ": 8, "ಎಂಟಿ": 8, "ಎಂಟೆ": 8, "8": 8,
    "ಒಂಬತ್ತು": 9, "ಒಂಬತ್ತ": 9, "ಒಂಬತ್ತಕ್ಕೆ": 9, "ಒಂಬತ್ತೂ": 9, "ಒಂಬತ್ತಿ": 9,
    "ಒಂಭತ್ತು": 9, "ಒಂಭತ್ತ": 9, "ಒಂಭತ್ತಕ್ಕೆ": 9, "ಒಂಬಹತ್ತು": 9, "9": 9,
    "ಹತ್ತು": 10, "ಹತ್ತ": 10, "ಹತ್ತಕ್ಕೆ": 10, "ಹತ್ತೂ": 10, "10": 10,
    "ಹನ್ನೊಂದು": 11, "ಹನ್ನೊಂದ": 11, "ಹನ್ನೊಂದಕ್ಕೆ": 11, "ಹನೊಂದು": 11, "ಹನೊಂದ": 11, "ಹನೊಂದಕ್ಕೆ": 11, "11": 11,
    "ಹನ್ನೆರಡು": 12, "ಹನ್ನೆರಡ": 12, "ಹನ್ನೆರಡಕ್ಕೆ": 12, "12": 12,
}

# Standard minute tokens (5-minute increments + common AIR ASR variants).
KN_MINUTE_TOKENS: dict[str, int] = {
    "ಐದು": 5, "ಐದ": 5, "ಐತು": 5, "ಆಯಿತು": 5, "ಇದು": 5, "ಎದು": 5, "ಎದುರು": 5, "ಮತ್ತೈದು": 5, "ಇದ್ರೂ": 5, "ಗಂಟೈದು": 5, "5": 5, "05": 5,
    "ಹತ್ತು": 10, "ಹತ್ತ": 10, "ಹತಕ್ಕೆ": 10, "ಹಾತು": 10, "10": 10,
    "ಹದಿನೈದು": 15, "ಹದಿನೈದಕ್ಕೆ": 15, "ಹದ್ನೈದು": 15, "ಹದಲೈದು": 15, "ಹದನೈದು": 15, "ಹದನೈದಕ್ಕೆ": 15, "ಹೆದಲೈದು": 15, "ಹೆದಲೈದಕ್ಕೆ": 15, "ಹತ್ತು ಎದು": 15, "ಹತ್ತೈದು": 15, "15": 15,
    "ಇಪ್ಪತ್ತು": 20, "ಇಪ್ಪತ್ತ": 20, "ಇಪ್ಪತ್ತಕ್ಕೆ": 20, "ಇಪ್ಪತ್ತ್": 20, "20": 20,
    "ಇಪ್ಪತ್ತೈದು": 25, "ಇಪ್ಪತ್ತೈದಕ್ಕೆ": 25, "ಇಪ್ಪತ್ತು ಐದು": 25, "25": 25,
    "ಮೂವತ್ತು": 30, "ಮೂವತ್ತ್": 30, "ಮೂವತ್ತ": 30, "ಮೂವತ್ತಕ್ಕೆ": 30, "ಮೂವತು": 30, "ಮೂವತ್ಕೆ": 30,
    "ಮುವತ್ತು": 30, "ಮುವತ್ತ": 30, "ಮುವತ್ತ್": 30, "ಮುವತ್": 30, "ಮುವತ್ತಕ್ಕೆ": 30, "ಮಾವತಕ್ಕೆ": 30, "ಮೋತಕ್ಕೆ": 30, "ಮುಹತ್ತು": 30, "ಮುಹತ್ತಕ್ಕೆ": 30, "ಮುವ್ವತ್ತು": 30, "ಮುವ್ವತ್ತಕ್ಕೆ": 30, "30": 30,
    "ಮೂವತ್ತೊಂದು": 31, "ಮೂವತ್ತೆಂದು": 31, "31": 31,
    "ಮೂವತ್ತೈದು": 35, "ಮುವತ್ತೈದು": 35, "ಮುವ್ವತ್ತೈದು": 35, "ಮುವ್ವತ್ತೈದಕ್ಕೆ": 35, "ಮುವತ್ತೈದಕ್ಕೆ": 35, "ಮೂವತ್ತು ಐದು": 35, "ಮುವತ್ತು ಐದು": 35,
    "ಮೂವತ್ತ್’ಐದು": 35, "ಮೂವತ್ತ್ ಐದು": 35, "ಮುವತ್ತ್ ಐದು": 35, "ಮೂವತ್ತೈದಕ್ಕೆ": 35, "ಮೂವತ್ತೈ": 35, "ಮೌತೈದಕ್ಕೆ": 35, "35": 35,
    "39": 39,
    "ನಲವತ್ತು": 40, "ನಲವತ್ತ": 40, "ನಲವತ್ತಕ್ಕೆ": 40, "ನಲ್ವತ್ತು": 40, "ನಲ್ವತ್ತ": 40, "ನಲ್ವತ್ತಕ್ಕೆ": 40, "ನೆಲವತ್ತು": 40, "ನಲುತ್ತು": 40, "ನಲುತ್ತಕ್ಕೆ": 40, "40": 40,
    "ನಲವತ್ತೈದು": 45, "ನಲವತ್ತೈದಕ್ಕೆ": 45, "ನಲವತ್ತೈ": 45, "ನಲವತ್ತು ಐದು": 45, "ನಲ್ವತ್ತೈದು": 45, "ನಲ್ವತ್ತೈದಕ್ಕೆ": 45,
    "ನೆಲವತ್ತೈದು": 45, "ನೆಲವತ್ತೈದಕ್ಕೆ": 45, "ನೆಲ್ವತ್ತೈದು": 45, "ನವತ್ತೈದು": 45, "ನನವತ್ತೈದು": 45, "ರೆಲ್ಲವತ್ತೈದು": 45,
    "ನಲತ್ತೈದು": 45, "ನಲತ್ತೈದಕ್ಕೆ": 45, "ನಲ್ಬತ್ತೈದು": 45, "ನಲ್ಬತ್ತೈದಕ್ಕೆ": 45, "ನೆಲಕ್ಕೆತ್ತು": 45, "ನೆಲಕ್ಕೈದು": 45, "45": 45,
    "ಐವತ್ತು": 50, "ಐವತ್ತ": 50, "ಐವತ್ತಕ್ಕೆ": 50, "ಇವತ್ತು": 50, "ಇವತ್ತಕ್ಕೆ": 50, "50": 50,
    "ಐವತ್ತೊಂದು": 51, "ಐವತ್ತೊಂದಕ್ಕೆ": 51, "ಐವತ್ತು ಒಂದು": 51, "ಇತ್ತೊಂದು": 51, "ಇವತ್ತೊಂದು": 51, "51": 51,
    "ಐವತ್ತೈದು": 55, "ಐವತ್ತು ಐದು": 55, "ಐವತ್ತ್ ಐದು": 55, "ಇವತ್ತೈದು": 55, "55": 55,
}

# Single-digit minutes (1-4, 6-9) that ONLY attach to an hour when explicitly followed
# by a minute marker (e.g. 'ಹತ್ತು ಗಂಟೆ ಒಂಬತ್ತು ನಿಮಿಷಕ್ಕೆ' -> 1009, but NOT 'ಒಂಬತ್ತು ಗಂಟೆಗೆ ಒಂದು ವಿಶೇಷ').
KN_EXPLICIT_MINUTE_ONLY: dict[str, int] = {
    "ಒಂದು": 1, "ಎರಡು": 2, "ಎರೆಡು": 2, "ಮೂರು": 3, "ನಾಲ್ಕು": 4,
    "ಆರು": 6, "ಏಳು": 7, "ಎಂಟು": 8, "ಒಂಬತ್ತು": 9, "ಒಂಭತ್ತು": 9,
}

KN_SPECIAL_TIME_PHRASES: dict[str, tuple[int, int]] = {
    "ಅರಮೂವತ್ತ": (6, 30),
    "ಅರಮೂವತ್ತಕ್ಕೆ": (6, 30),
    "ಅರಗುಂಟೆ ಮೂವತ್ತು": (6, 30),
    "ಆರ್ವೆಐವತ್ತಕ್ಕೆ": (6, 50),
    "ಆರ್ವೈವತ್ತು": (6, 50),
    "ಆರ ಇವತ್ತಕ್ಕೆ": (6, 50),
    "ಆರು ಗಂಟೆ ಎತ್ತು ನಿಮಿಷ": (6, 50),
    "ಮುರುಮೋತಕ್ಕೆ": (3, 30),
    "ಎಂಟುಮುವತ್ತೈದಕ್ಕೆ": (8, 35),
    "ಎಂಟುಮೂವತ್ತೈದಕ್ಕೆ": (8, 35),
    "ಹನ್ನೆರಡೈದಕ್ಕೆ": (12, 5),
    "ಹನ್ನೆರಡೈದು": (12, 5),
    "ಹನ್ನೆರಡುಐದಕ್ಕೆ": (12, 5),
    "ಏಳುನಲ್ವತ್ತೈದು": (7, 45),
    "ಏಳುನಲವತ್ತೈದು": (7, 45),
    "ಏಳುಮುವತ್ತಕ್ಕೆ": (7, 30),
    "ಏಳುಮೂವತ್ತಕ್ಕೆ": (7, 30),
    "ಎರಡುನಲ್ವತ್ತು": (2, 40),
    "ಎರಡುನಲವತ್ತು": (2, 40),
    "ಎಂಟುಹದಿನೈದಕ್ಕೆ": (8, 15),
}

KN_PERIOD_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Morning": ("ಬೆಳಗ್ಗೆ", "ಬೆಳಿಗ್ಗೆ", "ಬಳಿಗ್ಗೆ", "ಬಳಿಗೆ", "ಬೆಳಿಗೆ", "ಬೆಳಗಿನ", "ಬೆಳಗ", "ಏಬಳಿಗ"),
    "Afternoon": ("ಮಧ್ಯಾಹ್ನ", "ಮಧ್ಯಾಹ್ನು", "ಮದಾನ", "ಮಧ್ಯಾಹ್ನವಾಂತ"),
    "Evening": ("ಸಂಜೆ", "ಸಂಜೆಯ", "ಸಂಜಾರು", "ಸಂಜಾ", "ಸಾಯಂಕಾಲ"),
    "Night": ("ರಾತ್ರಿ", "ರಾತ್ರ"),
}
# Inline rebroadcast / second-slot connectors: resolve that single time in its own period
# WITHOUT mutating `last_main_minutes` (prevents e.g. '0745 ಹಾಗು ಮಧ್ಯಾಹ್ನ 1330' or
# 'ಮಲು ಪ್ರಸಾರ ಸಂಜೆ 1810' from shifting subsequent morning slots into 1840..2330).
KN_REBROADCAST_KEYWORDS: tuple[str, ...] = (
    "ಹಾಗೂ", "ಹಾಗು", "ಹಗು", "ಮತ್ತು", "ಮತ್ತೆ", "ಮರು ಪ್ರಸಾರ", "ಮರುಪ್ರಸಾರ", "ಮಲು ಪ್ರಸಾರ", "ಮಲುಪ್ರಸಾರ"
)

# Schedule intro cues that reset `last_main_minutes` back to the morning bulletin start
# (prevents pre-schedule concert/event promos like 'ಸಂಜೆ 1800' from poisoning the morning schedule).
KN_SCHEDULE_INTRO_CUES: tuple[str, ...] = (
    "ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯ",
    "ಪ್ರಮುಖ ಕಾರ್ಯಕ್ರಮಗಳು",
    "ನಿಲಯದಿಂದ ಪ್ರಸಾರ",
    "ನೀಲಾಯದಿಂದ ಪ್ರಸಾರ",
    "ಕೇಂದ್ರದಿಂದ ಪ್ರಸಾರವಾಗುವ ಕಾರ್ಯಕ್ರಮ",
)

# Tomorrow-morning transition cues inside evening (1800) bulletins that reset `last_main_minutes`
# back to morning (05:00) so tomorrow's 06:10..11:30 slots stay in AM rather than 1810..2330.
KN_TOMORROW_MORNING_CUES: tuple[str, ...] = (
    "ಇನ್ನು ನಾಳೆ",
    "ನಾಳೆ ಬೆಳ",
    "ನಾಳ ಬೆಳ",
)

# Closing current-clock-time cues (e.g. 'ಆಕಾಶವಾಣಿ ಧಾರವಾಡ ಸಮಯ ಆರು ಗಂಟೆ ಐವತ್ತೈದು ನಿಮಿಷ ಆಗುತ್ತಲಿದೆ').
KN_CLOCK_BEFORE_CUES: tuple[str, ...] = ("ಸಮಯ", "ಸಮಿಯ", "ಸಮೆ ಸರಿಯಾಗಿ", "ವೇಳೆ")
KN_CLOCK_AFTER_CUES: tuple[str, ...] = (
    "ಆಗುತ್ತಲಿದೆ", "ಆಗುತ್ತಿದೆ", "ಆಗಲಿದೆ", "ನಿಮಿಷವಾಗುತ್ತಲಿದೆ", "ನಿಮಿಷಗಳಾಗಲಿವೆ", "ನಿಮಿಷಕಳಾಗಲಿದೆ",
    "ಸೆಕೆಂಡುಗಳು", "ಸೆಕೆಂಡ್ರಿಗಳು", "ನಿಮಿಷವಾಗ್ಲದೆ", "ನೆಮಷಿವಾಗಲಿದೆ", "ವಾಗತಲಿದೆ",
    "ನೀಮಿಷಗಳಾಗುತ್ತಿಲ್ಲದೆ", "ಗಂಟೆಯಾಗುತ್ತಲೆದೆ",
)
KN_EXTRA_HOUR_MARKERS: list[str] = ["ಗಂಟೆಯು", "ಗಂಟೆಯ"]
KN_EXTRA_MIN_MARKERS: list[str] = [
    "ನೀಮಿಷಕ್ಕೆ", "ನೀಮಿಷ", "ನೀಮುಷ್ಯಕ್ಕೆ", "ರುಮಿಷಕ್ಕೆ", "ರು ಮುಷಕ್ಕೆ", "ನೂಮಿಷಕ್ಕೆ",
    "ಇನ್ಮಿಷಕ್ಕೆ", "ತ್ರಿಮಿಷಕ್ಕೆ", "ಮುಷಕಿಗೆ", "ಮುಷಕ್ಕೆ", "ಮಷೆಕ್ಕೆ", "ನಿಮಿಷಕ್ಕಿ",
    "ನಿಮಿಷ ಕೆ", "ಎದುರು ಮುಷಕ್ಕೆ", "ಎರಡು ಮುಷಕಿಗೆ",
]
KN_BULLETIN_CLOSING_CUES: list[str] = [
    "ಇದುವರೆಗೆ ಇಂದು ನಮ್ಮ",
    "ಇವಿಷ್ಟು ಇಂದು ನಮ್ಮ",
    "ಇವಿಷ್ಟು ನಮ್ಮ",
    "ಇವು ಇಂದು ನಮ್ಮ",
    "ಇವು ಇವು ನಮ್ಮ",
    "ಮುಂದಿನ ಕಾರ್ಯಕ್ರಮ ಇದೇಗ",
    "ಕಾರ್ಯಕ್ರಮಗಳನ್ನ ಪರಿಚಯಿಸಿಕೊಂಡಿರಿ",
    "ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯ ಮಾಡಿಕೊಂಡಿರಿ",
    "ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಜೆ",
]
KN_POST_BULLETIN_STOP_CUES: list[str] = [
    "ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯ ಮುಕ್ತಾಯ",
    "ಕಾರ್ಯಕ್ರಮಗಳ ವಿವರ ಮುಕ್ತಾಯ",
    "ಇವಿಷ್ಟು ಇಂದಿನ ಕಾರ್ಯಕ್ರಮ",
    "ಆಕಾಶವಾಣಿ ವಾರ್ತೆಗಳು",
    "ವಾರ್ತೆಗಳು ಓದುತ್ತಿರುವವರು",
    "ವಾರ್ತೆಗಳನ್ನು ಓದುತ್ತಿರುವವರು",
    "ಪ್ರದೇಶ ಸಮಾಚಾರ ಓದುತ್ತಿರುವವರು",
    "ಇಂಗ್ಲಿಷ್‌ನಲ್ಲಿ ವಾರ್ತೆಗಳು",
    "ಇಂಗ್ಲಿಷ್ ನಲ್ಲಿ ವಾರ್ತೆಗಳು",
    "ಇಂಗ್ಲಿಷ್‌ನಲ್ಲಿ ವಾರ್ತಾ",
    "ಸಂಸ್ಕೃತದಲ್ಲಿ ವಾರ್ತಾ ಪ್ರಸಾರ",
    "ಸಂಪ್ರತಿ ವಾರ್ತಾ",
    "ಪ್ರವಾಚಕ",
    "ಹಿಂದಿಯಲ್ಲಿ ವಾರ್ತೆಗಳು",
    "ಲೋಕಸಭಾ ಸ್ಯಾಟ್",
    "ಪ್ರೈಮಿನಿಸ್ಟರ್ ನರೇಂದ್ರ ಮೋದಿ",
    "ಇದು ಆಕಾಶ್ವಾನಿ ನೀರ್",
    "ಇದು ಆಕಾಶವಾಣಿ ನೀರ",
]

FILENAME_BROADCAST_RE = re.compile(r"(?:^|_)\d{6}_(\d{2})(\d{2})(?:\d{2})?(?:_|$)")


def _build_kannada_time_regex() -> re.Pattern[str]:
    """Compile a regex matching spoken Kannada time phrases and compact 24h forms."""
    hour_patterns = sorted(
        set(KN_HOUR_TOKENS.keys()) | set(KN_SPECIAL_TIME_PHRASES.keys()), key=len, reverse=True
    )
    minute_patterns = sorted(KN_MINUTE_TOKENS.keys(), key=len, reverse=True)
    word_minutes = [p for p in minute_patterns if not p.isdigit()]
    digit_minutes = [p for p in minute_patterns if p.isdigit()]
    explicit_only_minutes = sorted(KN_EXPLICIT_MINUTE_ONLY.keys(), key=len, reverse=True)

    hour_alt = "(?:" + "|".join(re.escape(p) for p in hour_patterns) + ")"
    min_alt = "(?:" + "|".join(re.escape(p) for p in minute_patterns) + ")"
    word_min_alt = "(?:" + "|".join(re.escape(p) for p in word_minutes) + ")"
    digit_min_alt = "(?:" + "|".join(re.escape(p) for p in digit_minutes) + ")"
    explicit_min_alt = "(?:" + "|".join(re.escape(p) for p in explicit_only_minutes) + ")"

    extra_hm = "|".join(re.escape(p) for p in sorted(set(KN_EXTRA_HOUR_MARKERS), key=len, reverse=True))
    extra_hm_part = f"|{extra_hm}" if extra_hm else ""
    # Includes standard 'ಗಂಟೆ/ಗಂಟೆಗೆ/ಗಂಟೆಯಿಂದ/ಗಂಟೆಯ' plus Whisper doubled-consonant variants.
    hour_marker = rf"(?:[ಗಘಬಕ][ುೂ]?ಂ?(?:ಟ್)?ಟ(?:ೆಗಳಾಗಿ|ೆಗಳು|ೆಯಿಂದ|ೆಯವರೆಗೆ|ೆಯು|ೆಯ|ೆಗೆ|ೆ|ು|ಾ|ಿಗೆ)?|ಘಟಗೆ|ಕ್ಕೆ{extra_hm_part})"
    extra_mm = "|".join(re.escape(p) for p in sorted(set(KN_EXTRA_MIN_MARKERS), key=len, reverse=True))
    extra_mm_part = f"|{extra_mm}" if extra_mm else ""
    # Consume Whisper variants of “minutes” so the full time ends at the program title.
    min_marker = (
        r"(?:(?:ನಿಮಿಷ|ನೀಮಿಷ|ನಿಮಷ್ಯ|ನಿಮಷ|ನಮಿಷ|ನಮಶ|ನಮಷ್ಯ|ನಮಷಾ|ನುಮಿಷ|ನುಮಷೆ|ನಿಮಷೆ|ನಮಷೆ|ತೀರಿಮಿಷ|ಮೂಮಷೆ|ಮೂಮಷ|ಮುಷು|ಮುಷೆ|ಮುಷ|ರೂಮಿಷ|ಮೂಮಿಷ|ರಿಮಿಷ|"
        r"ರಂ\s+ಶಕೆ|ರೂಮ್ಸ|ತುರಂಶ|ರಂಶಿ?|ರಿಂಶ|ರಿಮೆಶ|ರಿಮೆಷ್ಯ|ನಂಶ|ಮಂಷ|ಮಂಶ|ಎಂದು\s+ಮಿಷ|ಮೀಷಾ|ಮೀಷ|ಮಿಷ)"
        rf"(?:ಕ್ಕೆ|ಕೆಯ|ಕೆ|ಕಿ|ೇಕಿ|ಿಗೆ|ದಿಂದ|ಗಳು|ದವರೆಗೆ|ವಾಗುತ್ತಲಿದೆ|ವಾಗುತ್ತಿದೆ|ವಾಗಲಿದೆ|ಗಳಾಗಲಿವೆ|ಕಳಾಗಲಿದೆ)?|ನೈಮ್\s*ಶಕ್ಕಿ|ಕ್ಕೆ|ಕೆ|ಗೆ{extra_mm_part})"
    )

    standalone_tokens = [
        p
        for p in dict.fromkeys([*KN_SPECIAL_TIME_PHRASES.keys(), *hour_patterns])
        if p.endswith("ಕ್ಕೆ") or p in ("ಅರವತ್ತು", "ಎಪ್ಪತ್ತು", "ಅರಮೂವತ್ತ") or p in KN_SPECIAL_TIME_PHRASES
    ]
    standalone_alt = "(?:" + "|".join(re.escape(p) for p in standalone_tokens) + ")"

    branches = [
        # Hour + hour_marker + explicit single-digit minute + REQUIRED minute marker (e.g. 'ಹತ್ತು ಗಂಟೆ ಒಂಬತ್ತು ನಿಮಿಷಕ್ಕೆ')
        rf"{hour_alt}\s*{hour_marker}\s*(?:ನೂರ\s+)?{explicit_min_alt}[\s’']*{min_marker}",
        # Hour + hour_marker + optional standard minute (plus optional Whisper-duplicated minute word) + optional minute marker
        rf"{hour_alt}\s*{hour_marker}(?:\s*(?:ನೂರ\s+)?{min_alt}(?:\s+{word_min_alt})?)?[\s’']*(?:{min_marker})?",
        # Hour + standard word minute directly (no 'ಗಂಟೆ', e.g. 'ಹನ್ನೆರಡು ಮತ್ತೈದು ನಿಮಿಷಕ್ಕೆ')
        rf"{hour_alt}\s*(?:ನೂರ\s+)?{word_min_alt}(?:\s+{word_min_alt})?[\s’']*(?:{min_marker})?",
        # Hour + digit minute + minute marker
        rf"{hour_alt}\s+{digit_min_alt}\s*{min_marker}",
        # Compact 24h digits with Kannada suffix (e.g. '1930ಗೆ')
        r"(?:[01]?\d|2[0-3])[0-5]\d\s*(?:ಕ್ಕೆ|ಗೆ)",
        standalone_alt,
    ]
    return re.compile(r"(?<!\S)(?P<time>" + "|".join(branches) + r")(?=\s|$|[,.])", re.UNICODE)


KN_TIME_REGEX = _build_kannada_time_regex()


def load_transcript_rules(rules_path: Path | None, logger: logging.Logger | None = None) -> bool:
    """Merge optional `transcript_rules.yaml` ASR variants & cues into module tables and recompile regexes."""
    global KN_TIME_REGEX, KN_CLOCK_BEFORE_CUES, KN_CLOCK_AFTER_CUES
    if rules_path is None or not rules_path.is_file():
        return False
    try:
        import yaml
        raw = yaml.safe_load(rules_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        if logger is not None:
            logger.warning("Failed to parse %s: %s", rules_path, exc)
        return False
    if not isinstance(raw, dict):
        return False

    for k, v in (raw.get("extra_hour_tokens") or {}).items():
        if isinstance(k, str) and isinstance(v, int) and 1 <= v <= 12:
            KN_HOUR_TOKENS[k.strip()] = v
    for k, v in (raw.get("extra_minute_tokens") or {}).items():
        if isinstance(k, str) and isinstance(v, int) and 0 <= v < 60:
            KN_MINUTE_TOKENS[k.strip()] = v
    for k, v in (raw.get("extra_special_time_phrases") or {}).items():
        if isinstance(k, str) and isinstance(v, list) and len(v) == 2:
            KN_SPECIAL_TIME_PHRASES[k.strip()] = (int(v[0]), int(v[1]))
    for item in raw.get("extra_hour_markers") or []:
        s = str(item).strip()
        if s and s not in KN_EXTRA_HOUR_MARKERS:
            KN_EXTRA_HOUR_MARKERS.append(s)
    for item in raw.get("extra_minute_markers") or []:
        s = str(item).strip()
        if s and s not in KN_EXTRA_MIN_MARKERS:
            KN_EXTRA_MIN_MARKERS.append(s)
    for item in raw.get("extra_closing_cues") or []:
        s = str(item).strip()
        if s and s not in KN_BULLETIN_CLOSING_CUES:
            KN_BULLETIN_CLOSING_CUES.append(s)
    for item in raw.get("extra_post_bulletin_stop_cues") or []:
        s = str(item).strip()
        if s and s not in KN_POST_BULLETIN_STOP_CUES:
            KN_POST_BULLETIN_STOP_CUES.append(s)
    extra_cb = [str(x).strip() for x in (raw.get("extra_clock_before_cues") or []) if str(x).strip()]
    if extra_cb:
        KN_CLOCK_BEFORE_CUES = tuple(dict.fromkeys([*KN_CLOCK_BEFORE_CUES, *extra_cb]))
    extra_ca = [str(x).strip() for x in (raw.get("extra_clock_after_cues") or []) if str(x).strip()]
    if extra_ca:
        KN_CLOCK_AFTER_CUES = tuple(dict.fromkeys([*KN_CLOCK_AFTER_CUES, *extra_ca]))

    KN_TIME_REGEX = _build_kannada_time_regex()
    if logger is not None:
        logger.info("Loaded transcript normalization rules from %s", rules_path)
    return True


def load_kannada_spelling_map(
    spelling_path: Path | None,
    logger: logging.Logger | None = None,
) -> tuple[re.Pattern[str] | None, dict[str, str]]:
    """Load canonical-first spelling groups into one Kannada-boundary-safe matcher."""
    if spelling_path is None or not spelling_path.is_file():
        return None, {}
    try:
        import yaml
        raw = yaml.safe_load(spelling_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        if logger is not None:
            logger.warning("Failed to parse %s: %s", spelling_path, exc)
        return None, {}
    if not isinstance(raw, dict) or raw.get("schema_version") != 2:
        if logger is not None:
            logger.warning("Unsupported Kannada spelling config schema in %s", spelling_path)
        return None, {}
    replacements: dict[str, str] = {}
    for section in ("phrases", "words"):
        groups = raw.get(section)
        if not isinstance(groups, dict):
            if logger is not None:
                logger.warning("Invalid %s section in %s", section, spelling_path)
            return None, {}
        for canonical, variants in groups.items():
            if not isinstance(canonical, str) or not isinstance(variants, list):
                if logger is not None:
                    logger.warning("Invalid canonical spelling group in %s", spelling_path)
                return None, {}
            for variant in variants:
                if not isinstance(variant, str) or not variant or variant in replacements:
                    if logger is not None:
                        logger.warning("Invalid or duplicate spelling variant %r in %s", variant, spelling_path)
                    return None, {}
                replacements[variant] = canonical
    ordered_variants = sorted(replacements, key=len, reverse=True)
    matcher = (
        re.compile(
            rf"(?<![\u0C80-\u0CFF])(?P<variant>{'|'.join(re.escape(v) for v in ordered_variants)})(?![\u0C80-\u0CFF])",
            re.UNICODE,
        )
        if ordered_variants
        else None
    )
    if matcher is not None and logger is not None:
        logger.info("Loaded %d Kannada spelling variant(s) from %s", len(replacements), spelling_path)
    return matcher, replacements


def apply_kannada_spelling_map(
    text: str,
    rules: tuple[re.Pattern[str] | None, dict[str, str]],
) -> str:
    """Apply the compiled Kannada spelling matcher in one non-cascading pass."""
    pattern, replacements = rules
    if not text or pattern is None:
        return text

    return pattern.sub(lambda match: replacements[match.group("variant")], text)

# Matches an already-normalized HHMM followed by leftover ASR duplicate minute words (e.g. '0930 ಮೂವತ್ತು ನಿಮಿಷಕ್ಕೆ').
_LEFTOVER_DUP_MIN_RE = re.compile(
    r"(\b(?:[01]\d|2[0-3])[0-5]\d\b)\s+(?:ಮೂವತ್ತು|ಮೂವತ್ತೆಂದು|ತೀರಿಮಿಷಕ್ಕೆ|ಎಂದು\s+ಮಿಷಕ್ಕೆ|ನಿಮಿಷಕ್ಕೆ|ನಿಮಿಷದವರೆಗೆ|ಮಿಷಕ್ಕೆ)\s*(?:ನಿಮಿಷಕ್ಕೆ|ಮಿಷಕ್ಕೆ)?",
    re.UNICODE,
)


def _parse_kannada_hm(time_kn: str) -> tuple[int, int] | None:
    """Extract (hour, minute) from a matched Kannada time expression."""
    s = time_kn.strip()
    for phrase, hm in KN_SPECIAL_TIME_PHRASES.items():
        if phrase in s:
            return hm

    compact = re.match(r"^([01]?\d|2[0-3])([0-5]\d)\s*(?:ಕ್ಕೆ|ಗೆ)$", s)
    if compact:
        return int(compact.group(1)), int(compact.group(2))

    hour: int | None = None
    minute = 0
    hour_end_idx = 0

    digit_match = re.match(r"^(1[0-2]|[1-9])(?=\D|$)", s)
    if digit_match:
        hour = int(digit_match.group(1))
        hour_end_idx = digit_match.end()
    else:
        best_match: tuple[int, int, str] | None = None
        for h_word in KN_HOUR_TOKENS:
            if h_word.isdigit():
                continue
            pos = s.find(h_word)
            if pos != -1:
                candidate = (pos, -len(h_word), h_word)
                if best_match is None or candidate < best_match:
                    best_match = candidate
        if best_match is not None:
            pos, _, h_word = best_match
            hour = KN_HOUR_TOKENS[h_word]
            hour_end_idx = pos + len(h_word)

    if hour is None:
        return None

    minute_area = s[hour_end_idx:]
    min_digit = re.search(r"(?<!\d)(\d{1,2})(?!\d)", minute_area)
    if min_digit and 0 <= int(min_digit.group(1)) < 60:
        minute = int(min_digit.group(1))
    else:
        all_min_tokens = {**KN_EXPLICIT_MINUTE_ONLY, **KN_MINUTE_TOKENS}
        for m_word in sorted(all_min_tokens.keys(), key=len, reverse=True):
            if not m_word.isdigit() and m_word in minute_area:
                minute = all_min_tokens[m_word]
                break

    return hour, minute


def _resolve_24h_hhmm(
    hour_12: int,
    minute: int,
    explicit_period: str | None,
    last_main_minutes: int,
) -> tuple[int, str]:
    """Convert 12h/24h (hour, minute) into (minutes_since_midnight, plain 'HHMM')."""
    if hour_12 >= 13:
        hour_24 = hour_12
    elif explicit_period == "Morning":
        hour_24 = 12 if hour_12 == 12 else hour_12
    elif explicit_period in ("Afternoon", "Evening"):
        hour_24 = 12 if hour_12 == 12 else hour_12 + 12
    elif explicit_period == "Night":
        if hour_12 == 12:
            # AIR Kannada stations do not broadcast at 00:xx; 12:xx is always noon (12:xx).
            hour_24 = 12
        elif 6 <= hour_12 <= 11:
            hour_24 = hour_12 + 12
        else:
            hour_24 = hour_12
    else:
        if last_main_minutes < 12 * 60:
            if hour_12 == 12:
                hour_24 = 12
            elif 6 <= hour_12 <= 11 and (hour_12 * 60 + minute) >= last_main_minutes - 60:
                hour_24 = hour_12
            else:
                hour_24 = hour_12 + 12
        else:
            hour_24 = 12 if hour_12 == 12 else hour_12 + 12

    return hour_24 * 60 + minute, f"{hour_24:02d}{minute:02d}"


def normalize_kannada_times_to_24h(
    text: str,
    filename: str = "",
    bulletin_info: dict[str, object] | None = None,
    day_slots: dict[str, dict[str, object]] | None = None,
) -> str:
    """Replace spoken Kannada time expressions with plain 4-digit 24h times (e.g. 0745, 1945).

    Also converts Kannada digits (೦-೯ -> 0-9), uses per-station `bulletin_info` (from
    `schedule.yaml`, if available) to anchor the starting period and next-day morning
    transitions, resets to morning at schedule intros after pre-bulletin promos, scopes
    inline rebroadcast times, and anchors closing current-clock-time lines to the bulletin hour.
    """
    # First normalize any Kannada-script digits (e.g. '೧೦೩.೩' -> '103.3').
    text = text.translate(KANNADA_DIGITS)

    bulletin_hour: int | None = None
    initial_minutes = 5 * 60
    fn_match = FILENAME_BROADCAST_RE.search(filename)
    if fn_match:
        b_hour = int(fn_match.group(1))
        if 0 <= b_hour <= 23:
            bulletin_hour = b_hour
            initial_minutes = max(0, (b_hour - 1) * 60)

    # Apply bulletin period and next-day rules from schedule.yaml when configured.
    includes_next_day: bool | None = None
    if bulletin_info:
        covers = [str(c).lower() for c in bulletin_info.get("covers", [])]  # type: ignore[union-attr]
        if covers:
            first_period = covers[0]
            if first_period.startswith("morning"):
                initial_minutes = 5 * 60
            elif first_period.startswith("afternoon"):
                initial_minutes = 12 * 60
            elif first_period.startswith("evening") or first_period.startswith("night"):
                initial_minutes = 17 * 60
        if "includes_next_day" in bulletin_info:
            includes_next_day = bool(bulletin_info["includes_next_day"])

    last_main_minutes = initial_minutes
    is_morning_bulletin = (initial_minutes < 12 * 60)
    allow_next_day_wrap = True if includes_next_day is None else includes_next_day

    out_parts: list[str] = []
    cursor = 0
    prev_was_time_end = -10

    for match in KN_TIME_REGEX.finditer(text):
        start_pos, end_pos = match.start(), match.end()
        matched_str = match.group("time").strip()

        # Reset period to morning when the actual schedule intro begins after pre-schedule promos,
        # OR when an evening (1800) bulletin with next-day coverage transitions to tomorrow morning.
        intervening = text[cursor:start_pos]
        if is_morning_bulletin and any(cue in intervening for cue in KN_SCHEDULE_INTRO_CUES):
            last_main_minutes = initial_minutes
        elif allow_next_day_wrap and any(cue in intervening for cue in KN_TOMORROW_MORNING_CUES):
            # Only reset to morning if not explicitly 'ನಾಳೆ ರಾತ್ರಿ' / 'ನಾಳೆ ಸಂಜೆ' / 'ನಾಳೆ ಮಧ್ಯಾಹ್ನ'.
            tail_after_cue = intervening[-30:]
            if not any(k in tail_after_cue for k in ("ರಾತ್ರಿ", "ರಾತ್ರ", "ಸಂಜೆ", "ಮಧ್ಯಾಹ್ನ")):
                last_main_minutes = 5 * 60

        # Guard against stray standalone '...ಕ್ಕೆ' (like 'ಮೂರಕ್ಕೆ' right after '0715' -> '0715 0300').
        if (
            matched_str in KN_HOUR_TOKENS
            and matched_str.endswith("ಕ್ಕೆ")
            and start_pos - prev_was_time_end <= 3
        ):
            out_parts.append(text[cursor:start_pos])
            cursor = end_pos
            continue

        hm = _parse_kannada_hm(matched_str)
        if hm is None:
            continue

        # Never reach back across a previous time match when scanning for period/rebroadcast cues
        # (prevents e.g. 'ಮರು ಪ್ರಸಾರ ಸಂಜೆ 1810' from bleeding 'ಸಂಜೆ' into the next '0640' slot).
        window_before = text[max(0, prev_was_time_end, start_pos - 35) : start_pos]
        window_after = text[end_pos : min(len(text), end_pos + 30)]

        # Ignore station clock-seconds announcements (e.g. 'ಸಮಯ ಆರು ಗಂಟೆ ಮೂವತ್ತೈದು ಸೆಕೆಂಡುಗಳು')
        # so they never parse as a fake 0635 slot and overwrite real 06:35 shows.
        if re.match(r"^\s*(?:ಸೆಕೆಂಡು|ಸೆಕೆಂಡ್ರಿ)", window_after):
            continue

        # Detect closing current-clock-time announcements ('ಸಮಯ ಆರು ಗಂಟೆ ಐವತ್ತೈದು ನಿಮಿಷ ಆಗುತ್ತಲಿದೆ').
        is_clock_announcement = (
            any(c in window_before[-25:] for c in KN_CLOCK_BEFORE_CUES)
            or any(c in window_after for c in KN_CLOCK_AFTER_CUES)
        )

        explicit_period: str | None = None
        if is_clock_announcement and bulletin_hour is not None:
            explicit_period = "Morning" if bulletin_hour < 12 else "Evening"
        else:
            for period_name, keywords in KN_PERIOD_KEYWORDS.items():
                if any(k in window_before for k in keywords) or any(k in matched_str for k in keywords):
                    explicit_period = period_name
                    break

        is_rebroadcast = any(k in window_before for k in KN_REBROADCAST_KEYWORDS)

        # Use station regular_programs (`day_slots`) as an AM/PM disambiguation anchor when
        # period is implicit and the upcoming text clearly matches the AM or PM show title.
        if explicit_period is None and day_slots and 5 <= hm[0] <= 11:
            am_hhmm = f"{hm[0]:02d}{hm[1]:02d}"
            pm_hhmm = f"{hm[0] + 12:02d}{hm[1]:02d}"
            lookahead = text[end_pos : min(len(text), end_pos + 90)]
            am_cfg = day_slots.get(am_hhmm)
            pm_cfg = day_slots.get(pm_hhmm)
            am_hit = isinstance(am_cfg, dict) and _text_matches_slot_info(lookahead, am_cfg)
            pm_hit = isinstance(pm_cfg, dict) and _text_matches_slot_info(lookahead, pm_cfg)
            if am_hit and not pm_hit:
                explicit_period = "Morning"
            elif pm_hit and not am_hit:
                explicit_period = "Evening"

        total_mins, hhmm = _resolve_24h_hhmm(hm[0], hm[1], explicit_period, last_main_minutes)
        is_adjacent_multi_time = (
            prev_was_time_end >= 0
            and (start_pos - prev_was_time_end) <= 25
            and "\n" not in text[prev_was_time_end:start_pos]
        )
        if not is_rebroadcast and not is_clock_announcement:
            if explicit_period == "Morning":
                last_main_minutes = total_mins
            elif (
                is_morning_bulletin
                and last_main_minutes < 10 * 60
                and total_mins >= 12 * 60
                and is_adjacent_multi_time
            ):
                # Prevent adjacent multi-time film-song lists (e.g. '07:45 ಮಧ್ಯಾಹ್ನ 14:40 ರಾತ್ರಿ 19:45')
                # inside a morning block from shifting subsequent 08:30-11:30 slots into PM.
                pass
            elif total_mins >= last_main_minutes - 60:
                last_main_minutes = total_mins

        out_parts.append(text[cursor:start_pos])
        out_parts.append(hhmm)
        cursor = end_pos
        prev_was_time_end = end_pos

    out_parts.append(text[cursor:])
    result = "".join(out_parts)
    # Clean up any leftover Whisper-duplicated minute words immediately following a 4-digit time.
    result = _LEFTOVER_DUP_MIN_RE.sub(r"\1", result)
    return result


def normalize_english_numbers(text: str) -> str:
    """Convert leftover Kannada digits to ASCII and strip colons in HH:MM times."""
    text = text.translate(KANNADA_DIGITS)
    return re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: f"{int(m.group(1)):02d}{m.group(2)}", text)


# Collapses 4+ consecutive identical words caused by Whisper ASR hallucination loops
# (e.g. 'ಸಾಧ್ಯವನ್ನು ಸಾಧ್ಯವನ್ನು ಸಾಧ್ಯವನ್ನು...' -> 'ಸಾಧ್ಯವನ್ನು').
_REPEAT_WORD_RE = re.compile(r"(\S+)(?:\s+\1){3,}", re.UNICODE)
_LINE_TAG_RE = re.compile(r"^\s*\[L(\d+)\]\s*(.*)$")


def scrub_whisper_repetitions(text: str) -> str:
    """Collapse 4+ consecutive repeated tokens per line before sending text to the LLM."""
    return "\n".join(_REPEAT_WORD_RE.sub(r"\1", ln) for ln in text.splitlines())


def format_numbered_lines(lines: list[str]) -> str:
    """Prefix each line with `[L1]`, `[L2]`, ... so the LLM preserves strict 1-to-1 alignment."""
    return "\n".join(f"[L{i}] {ln}" for i, ln in enumerate(lines, 1))


def parse_numbered_lines(output_text: str, expected_count: int) -> dict[int, str]:
    """Parse `[Lk] ...` lines from LLM output into a 1-indexed dict.

    Falls back to positional mapping only when the LLM omitted `[Lk]` tags AND returned
    the exact `expected_count` non-empty lines.
    """
    raw_out = [ln.strip() for ln in output_text.splitlines() if ln.strip()]
    parsed: dict[int, str] = {}
    for ln in raw_out:
        m = _LINE_TAG_RE.match(ln)
        if m:
            idx = int(m.group(1))
            if 1 <= idx <= expected_count and idx not in parsed:
                parsed[idx] = m.group(2).strip()

    if len(parsed) == expected_count:
        return parsed

    # If tags were omitted entirely but line count matches 1-to-1, accept positional alignment.
    if not parsed and len(raw_out) == expected_count:
        return {i: ln for i, ln in enumerate(raw_out, 1)}

    return parsed


_KANGLISH_MARKER_RE = re.compile(
    r"\b(?:karyakrama|karya\s+krama|prasara|prasaravagalide|avara|avarondige|bhagavahisuttare|"
    r"sandarshana|sandarshaka|koduge|kendrada|chitragitegalu|bhavagitegalu|prastuti|"
    r"prayojita|praarjit|haagu|kuritu|visiya|visaya|keluviri|aalisuviri)\b",
    re.IGNORECASE,
)
_HHMM_GLUED_KN_RE = re.compile(r"\b([01]\d|2[0-3])([0-5]\d)(?=[\u0C80-\u0CFF])")


def is_kanglish_line(raw_line: str, en_line: str) -> bool:
    """Return True if Stage 2 emitted Romanized Kannada (Kanglish) instead of English translation."""
    if not en_line or len(en_line) < 25:
        return False
    hits = _KANGLISH_MARKER_RE.findall(en_line)
    return len(hits) >= 2


def _enforce_line_hhmm(src_line: str, out_line: str) -> str:
    """Ensure LLM output preserves the source line's leading `HHMM ` timestamp and never glues digits to Kannada."""
    cleaned = _HHMM_GLUED_KN_RE.sub(r"\1\2 ", out_line.strip())
    src_m = re.match(r"^\s*([01]\d|2[0-3])([0-5]\d)\b", src_line)
    if not src_m:
        return cleaned
    expected_hhmm = f"{src_m.group(1)}{src_m.group(2)}"
    out_m = re.match(r"^\s*([01]\d|2[0-3])([0-5]\d)\b(.*)$", cleaned)
    if out_m:
        got_hhmm = f"{out_m.group(1)}{out_m.group(2)}"
        rest = out_m.group(3).lstrip(" :.-")
        if got_hhmm != expected_hhmm:
            return f"{expected_hhmm} {rest}".strip()
        return f"{expected_hhmm} {rest}".strip() if rest else expected_hhmm
    # If LLM kept expected_hhmm mid-sentence (e.g. "At 0635, ..."), keep as-is; otherwise prepend it.
    if re.search(rf"\b{expected_hhmm}\b", cleaned):
        return cleaned
    return f"{expected_hhmm} {cleaned}".strip()


def _is_valid_spelling_polish(src_line: str, out_line: str) -> tuple[bool, str]:
    """Validate a Stage 3.5 Kannada spelling-polish output line against strict safety guardrails.

    Returns `(accepted, final_line)`. Rejects empty lines, English refusals, foreign scripts,
    and truncated/bloated hallucinations outside 60%-145% of the source length.
    """
    cand = _strip_alt_fallback(out_line).strip()
    if not cand:
        return False, src_line
    cand = _enforce_line_hhmm(src_line, cand)
    if is_english_refusal_line(src_line, cand):
        return False, src_line
    src_len = max(1, len(src_line.strip()))
    cand_len = len(cand)
    if src_len >= 20 and (cand_len < int(src_len * 0.60) or cand_len > int(src_len * 1.45)):
        return False, src_line
    return True, cand


def is_english_refusal_line(raw_line: str, cleaned_line: str) -> bool:
    """Return True if Stage 3 emitted an English refusal or foreign-script glitch (e.g. Hangul/CJK)."""
    # Reject stray foreign scripts (Hangul, CJK, Kana, Cyrillic, Arabic, Devanagari) from LLM glitches.
    for ch in cleaned_line:
        cp = ord(ch)
        if (
            0xAC00 <= cp <= 0xD7AF  # Hangul Syllables (e.g. '폰' in 'ಫೋನಿನ್')
            or 0x1100 <= cp <= 0x11FF  # Hangul Jamo
            or 0x3040 <= cp <= 0x30FF  # Hiragana / Katakana
            or 0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
            or 0x0400 <= cp <= 0x04FF  # Cyrillic
            or 0x0600 <= cp <= 0x06FF  # Arabic
            or 0x0900 <= cp <= 0x097F  # Devanagari
        ):
            return True

    raw_kn = sum(1 for ch in raw_line if "\u0C80" <= ch <= "\u0CFF")
    if raw_kn < 3:
        return False
    out_kn = sum(1 for ch in cleaned_line if "\u0C80" <= ch <= "\u0CFF")
    out_latin = sum(1 for ch in cleaned_line if ("A" <= ch <= "Z") or ("a" <= ch <= "z"))
    return out_latin >= 15 and out_latin > out_kn


# ---------------------------------------------------------------------------
# Stage 2, 3 & 4 Helpers: Chunking, Batched 4-bit LLM & Orchestration
# ---------------------------------------------------------------------------


def is_raw_kannada_transcript(path: Path) -> bool:
    """Return True for raw ASR Kannada .txt files, excluding combined/derived outputs and logs."""
    if not path.is_file() or path.suffix.lower() != ".txt":
        return False
    if path.name in {
        LOG_FILENAME,
        "pipeline_4stage_timing.txt",
        "pipeline_timing.txt",
        "transcription_timing_debug.txt",
        "clean_translate_timing.txt",
    }:
        return False
    if (
        path.name.endswith(COMBINED_SUFFIX)
        or path.stem.endswith("_clean_kannada")
        or path.stem.endswith("_english")
        or path.stem.endswith("_romanized")
    ):
        return False
    return True


def build_english_path(base_txt: Path) -> Path:
    stem = base_txt.stem
    if stem.endswith("_combined_kannada"):
        return base_txt.with_name(f"{stem[: -len('_kannada')]}_english.txt")
    return base_txt.with_name(f"{stem}_english.txt")


def build_clean_path(base_txt: Path) -> Path:
    stem = base_txt.stem
    if stem.endswith("_combined_kannada"):
        return base_txt.with_name(f"{stem[: -len('_kannada')]}_clean_kannada.txt")
    return base_txt.with_name(f"{stem}_clean_kannada.txt")


def build_romanized_path(base_txt: Path) -> Path:
    stem = base_txt.stem
    if stem.endswith("_combined_clean_kannada"):
        return base_txt.with_name(f"{stem[: -len('_clean_kannada')]}_romanized.txt")
    if stem.endswith("_combined_kannada"):
        return base_txt.with_name(f"{stem[: -len('_kannada')]}_romanized.txt")
    if stem.endswith("_clean_kannada"):
        stem = stem[: -len("_clean_kannada")]
    return base_txt.with_name(f"{stem}_romanized.txt")


# ---------------------------------------------------------------------------
# Stage 1.5: CPU Daily Pre-Merge (Option B — Deduplicate & ` || ALT: ` Reconcile)
# ---------------------------------------------------------------------------

_FILENAME_DATE_RE = re.compile(r"(?:^|_)(\d{2})(\d{2})(\d{2})_")
_HHMM_TOKEN_RE = re.compile(r"\b([01]\d|2[0-3])([0-5]\d)\b")
_PERIOD_WORDS_ALT = "|".join(re.escape(word) for words in KN_PERIOD_KEYWORDS.values() for word in words)
_SHARED_TITLE_CONNECTOR_RE = re.compile(
    rf"(?:(?:ಹಾಗೂ|ಹಾಗು|ಹಗು|ಮತ್ತು|ರಲ್ಲೂ)(?:\s+(?:ಮತ್ತೆ|ಮತ್ತು))?(?:\s+(?:ಈ\s+)?(?:{_PERIOD_WORDS_ALT}))?|"
    rf"(?:ಈ\s+)?(?:{_PERIOD_WORDS_ALT}))\s*[.,]?"
)
_INLINE_REBROADCAST_RE = re.compile(r"(?:ಮರು\s*ಪ್ರಸಾರ|ಮಲು\s*ಪ್ರಸಾರ)")


def _parse_file_date(filename: str) -> date | None:
    """Parse `DDMMYY` date prefix from a schedule filename (e.g. '021226_0600_...' -> 2026-12-02)."""
    m = _FILENAME_DATE_RE.search(filename)
    if not m:
        return None
    dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return date(2000 + yy, mm, dd)
    except ValueError:
        return None


def _format_ddmmyy(d: date) -> str:
    return f"{d.day:02d}{d.month:02d}{d.year % 100:02d}"


def _is_closing_clock_segment(segment: str) -> bool:
    """Return True if a normalized segment is a station-ID clock announcement or pure intro framing."""
    has_before = any(c in segment for c in KN_CLOCK_BEFORE_CUES)
    has_after = any(c in segment for c in KN_CLOCK_AFTER_CUES)
    if has_before and has_after:
        return True
    if any(c in segment for c in ("ಸೆಕೆಂಡುಗಳು", "ಸೆಕೆಂಡ್ರಿಗಳು")):
        return True
    if has_before and any(c in segment for c in KN_SCHEDULE_INTRO_CUES):
        return True
    return False


def _strip_alt_fallback(text: str) -> str:
    """Safety post-clean: if any line still contains ` || ALT: ` or bare ` || `, keep only the primary side."""
    out: list[str] = []
    for ln in text.splitlines():
        if ALT_SEPARATOR in ln:
            ln = ln.split(ALT_SEPARATOR, 1)[0].strip()
        elif " || " in ln:
            ln = ln.split(" || ", 1)[0].strip()
        elif "||" in ln:
            ln = ln.split("||", 1)[0].strip()
        out.append(ln)
    return "\n".join(out)


def _truncate_at_bulletin_end(line: str) -> tuple[str, bool]:
    """Truncate `line` before any mid-line closing or post-bulletin news cue.

    Returns `(trimmed_line, ended_here)`.
    """
    earliest: int | None = None
    for cue in (*KN_BULLETIN_CLOSING_CUES, *KN_POST_BULLETIN_STOP_CUES):
        pos = line.find(cue)
        if pos != -1 and (earliest is None or pos < earliest):
            earliest = pos
    if earliest is None:
        return line, False
    return line[:earliest].strip(" ,;:-"), True


def extract_dated_slots_from_raw(
    raw_path: Path,
    audio_dir: Path,
    station_config: dict[str, object] | None,
) -> list[dict[str, object]]:
    """Normalize a raw Stage 1 transcript on CPU and extract dated `(target_date, hhmm, text)` slots.

    - Uses `schedule.yaml` (`includes_next_day`, `covers`) to map next-day morning/afternoon
      slots inside evening bulletins (e.g. AIR_Mysuru 1800) to `file_date + 1 day`.
    - Drops pre-schedule stories/ads (before the schedule intro / first valid time) and closing
      clock-time announcements (`ಸಮಯ ... ಆಗುತ್ತಲಿದೆ`).
    - Attaches non-timestamp continuation lines (speaker, sponsor, interviewer) to the preceding slot.
    - Shares the title of a program announced at multiple times on the same line.
    """
    file_date = _parse_file_date(raw_path.name)
    if file_date is None:
        return []

    raw_text = raw_path.read_text(encoding="utf-8", errors="ignore").replace("\ufffd", "")
    bulletin_info = resolve_bulletin_info(raw_path, audio_dir, station_config)
    day_slots, _ = resolve_day_slots(raw_path, audio_dir, station_config)
    scrubbed = scrub_whisper_repetitions(raw_text)
    normalized = normalize_kannada_times_to_24h(
        scrubbed, filename=raw_path.name, bulletin_info=bulletin_info, day_slots=day_slots
    )

    includes_next_day = bool(bulletin_info.get("includes_next_day", False)) if bulletin_info else False
    # For unmatched files, the YAML can allow evening bulletins to use tomorrow cues.
    defaults = (station_config or {}).get("bulletin_defaults", {})
    evening_start = defaults.get("unmatched_evening_start_hour") if isinstance(defaults, dict) else None
    fn_match = FILENAME_BROADCAST_RE.search(raw_path.name)
    if bulletin_info is None and isinstance(evening_start, int) and fn_match:
        includes_next_day = int(fn_match.group(1)) >= evening_start

    lines = [ln.strip() for ln in normalized.splitlines() if ln.strip()]

    # Find where the actual schedule starts (skip pre-bulletin stories/ads if an intro cue exists
    # in the first half of the file, ignoring closing "ಇದುವರೆಗೆ / ಇದಾಗಿತ್ತು / ಈದಾಗಿದು / ಇವಿಷ್ಟು"
    # lines and never skipping past a line that already carries an HHMM schedule timestamp).
    _CLOSING_CUES = ("ಇದುವರೆಗೆ", "ಇದಾಗಿತ್ತು", "ಈದಾಗಿದು", "ಇವಿಷ್ಟು")
    start_idx = 0
    for idx, ln in enumerate(lines[: max(1, len(lines) // 2)]):
        if any(c in ln for c in _CLOSING_CUES) or _HHMM_TOKEN_RE.search(ln):
            continue
        if any(cue in ln for cue in KN_SCHEDULE_INTRO_CUES):
            start_idx = idx + 1
            break

    slots: list[dict[str, object]] = []
    # Late-night (22:00+) next-day bulletins (e.g. 23:00 Mysuru/Dharwad) announce ONLY tomorrow's schedule.
    fn_hour = int(fn_match.group(1)) if fn_match else None
    starts_next_day = bool(includes_next_day and fn_hour is not None and fn_hour >= 22)
    cur_date = file_date + timedelta(days=1) if starts_next_day else file_date
    switched_next_day = starts_next_day
    last_slot_mins: int | None = None
    continuation_count = 0
    stop_continuations = False
    bulletin_ended = False

    def _append_to_prev_slot(extra_text: str) -> None:
        nonlocal continuation_count, stop_continuations
        if not slots or stop_continuations or not extra_text.strip(" ."):
            return
        prev_txt = str(slots[-1]["text"]).rstrip(".")
        if len(prev_txt) >= MAX_SLOT_CHARS:
            stop_continuations = True
            return
        combined = f"{prev_txt} {extra_text.strip()}"
        if len(combined) > MAX_SLOT_CHARS:
            cut = combined[:MAX_SLOT_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:")
            combined = (cut or combined[:MAX_SLOT_CHARS]).rstrip(".") + "."
            stop_continuations = True
        elif not combined.endswith("."):
            combined = combined + "."
        slots[-1]["text"] = combined

    for line_idx in range(start_idx, len(lines)):
        if bulletin_ended:
            break
        ln = lines[line_idx]
        if _is_closing_clock_segment(ln):
            if len(slots) >= 3:
                stop_continuations = True
            continue

        # Detect transition into tomorrow morning inside next-day evening bulletins.
        if includes_next_day and not switched_next_day and any(c in ln for c in KN_TOMORROW_MORNING_CUES):
            if not any(k in ln for k in ("ನಾಳೆ ರಾತ್ರಿ", "ನಾಳೆ ಸಂಜೆ")):
                cur_date = file_date + timedelta(days=1)
                switched_next_day = True
                last_slot_mins = None

        # Truncate any mid-line closing cue or post-bulletin English/Sanskrit news tail.
        trimmed_ln, ended_here = _truncate_at_bulletin_end(ln)
        if ended_here:
            ln = trimmed_ln
            stop_continuations = True
            if len(slots) >= 3:
                bulletin_ended = True
            if not ln:
                continue

        matches = list(_HHMM_TOKEN_RE.finditer(ln))
        if not matches:
            # Continuation line (speaker, sponsor, interviewer) -> attach to the latest slot,
            # bounded so trailing news bulletins / songs in a 15-min WAV never bloat one slot.
            if slots and not stop_continuations:
                if any(c in ln for c in _CLOSING_CUES) and "ಕಾರ್ಯಕ್ರಮ" in ln:
                    stop_continuations = True
                    if len(slots) >= 3:
                        bulletin_ended = True
                    continue
                if continuation_count >= MAX_SLOT_CONTINUATION_LINES:
                    stop_continuations = True
                    continue
                _append_to_prev_slot(ln)
                continuation_count += 1
            continue

        continuation_count = 0
        stop_continuations = False

        # Handle text before the first HHMM on this line:
        # - If this is a post-title slot (single HHMM with empty trailing text, e.g. "ಸಿತಾರ್ ವಾದನ 0835."),
        #   canonicalize it to "0835 ಸಿತಾರ್ ವಾದನ.".
        # - Otherwise, if we already have a previous slot, `leading` is the wrapped tail of the
        #   previous slot (speaker/sponsor/credit) -> attach it to `slots[-1]`.
        leading = ln[: matches[0].start()].strip()
        segment_ends = [m.start() for m in matches[1:]] + [len(ln)]
        titles = [ln[m.end():end].strip() for m, end in zip(matches, segment_ends)]

        is_post_title_single = (
            len(matches) == 1
            and bool(leading)
            and not titles[0].strip(" .")
            and not any(cue in leading for cue in KN_SCHEDULE_INTRO_CUES)
            and not _is_closing_clock_segment(leading)
        )
        if is_post_title_single:
            titles[0] = leading
            leading = ""
        elif leading and slots and not any(cue in leading for cue in KN_SCHEDULE_INTRO_CUES):
            if not _is_closing_clock_segment(leading):
                _append_to_prev_slot(leading)
            leading = ""

        # When a time is followed only by a conjunction and/or time-of-day cue, the cue
        # introduces the next time. Both slots use its title. Work backwards so a
        # chain of joined times can share the final title without crossing ASR lines.
        for idx in range(len(titles) - 2, -1, -1):
            next_title = titles[idx + 1]
            # ASR may end the line immediately after the last announced time.
            # Its following continuation supplies the title to both slots, while
            # the normal continuation logic still attaches it to the final slot.
            if (
                idx + 1 == len(titles) - 1
                and not next_title.strip(" .")
                and line_idx + 1 < len(lines)
            ):
                continuation = lines[line_idx + 1]
                if not _HHMM_TOKEN_RE.search(continuation) and not _is_closing_clock_segment(continuation):
                    next_title = continuation
            if (
                _SHARED_TITLE_CONNECTOR_RE.fullmatch(titles[idx])
                and next_title.strip(" .")
                and not _SHARED_TITLE_CONNECTOR_RE.fullmatch(next_title)
                and not _is_closing_clock_segment(ln[matches[idx + 1].start():segment_ends[idx + 1]])
            ):
                titles[idx] = next_title

        for m_idx, m in enumerate(matches):
            hhmm = f"{m.group(1)}{m.group(2)}"
            slot_mins = int(m.group(1)) * 60 + int(m.group(2))

            # Guard against inline rebroadcast mentions (e.g. "... ಮರುಪ್ರಸಾರ ಸಂಜೆ 1810")
            # creating a stub slot that steals the next program's continuation lines.
            before_this = ln[max(0, m.start() - 35) : m.start()]
            is_inline_rebroadcast = bool(_INLINE_REBROADCAST_RE.search(before_this))
            if is_inline_rebroadcast and slots:
                prev_slot = slots[-1]
                prev_hhmm = str(prev_slot["hhmm"])
                prev_text = str(prev_slot["text"])
                # Strip the trailing "ಮರುಪ್ರಸಾರ ಸಂಜೆ" phrase from the copied title.
                clean_prev_body = _INLINE_REBROADCAST_RE.split(prev_text, 1)[0].strip(" .")
                if clean_prev_body.startswith(prev_hhmm):
                    clean_prev_body = clean_prev_body[len(prev_hhmm) :].strip()
                if clean_prev_body:
                    slots.append({
                        "station_dir": raw_path.parent,
                        "target_date": _format_ddmmyy(cur_date),
                        "source_date": _format_ddmmyy(file_date),
                        "source_file": raw_path.name,
                        "hhmm": hhmm,
                        "slot_mins": slot_mins,
                        "text": f"{hhmm} {clean_prev_body}.",
                    })
                    stop_continuations = True
                continue

            body = f"{hhmm} {titles[m_idx]}".strip()
            if m_idx == 0 and leading and len(leading) <= 90:
                # Avoid carrying noisy intro phrases onto the first time slot.
                if not any(cue in leading for cue in KN_SCHEDULE_INTRO_CUES):
                    body = f"{leading} {body}"

            if _is_closing_clock_segment(body):
                continue

            # Drop empty/stub-only segments (e.g. "0745 .", "1440 ರಾತ್ರಿ.")
            stripped_title = titles[m_idx].strip(" .")
            if not stripped_title or _SHARED_TITLE_CONNECTOR_RE.fullmatch(stripped_title):
                # Keep only if next line is a non-timestamp continuation that can supply the title.
                has_next_cont = (
                    m_idx == len(matches) - 1
                    and line_idx + 1 < len(lines)
                    and not _HHMM_TOKEN_RE.search(lines[line_idx + 1])
                    and not _is_closing_clock_segment(lines[line_idx + 1])
                )
                if not has_next_cont:
                    continue

            # Detect implicit wrap from late evening (>=1800) to morning (<1200) on next-day bulletins.
            if (
                includes_next_day
                and not switched_next_day
                and last_slot_mins is not None
                and last_slot_mins >= 18 * 60
                and slot_mins < 12 * 60
            ):
                cur_date = file_date + timedelta(days=1)
                switched_next_day = True

            last_slot_mins = slot_mins
            if not body.endswith("."):
                body = body + "."

            slots.append({
                "station_dir": raw_path.parent,
                "target_date": _format_ddmmyy(cur_date),
                "source_date": _format_ddmmyy(file_date),
                "source_file": raw_path.name,
                "hhmm": hhmm,
                "slot_mins": slot_mins,
                "text": body,
            })

        if ended_here:
            stop_continuations = True

    return slots


def _candidate_quality_score(
    cand: dict[str, object],
    stopwords: set[str],
    expected_slot_cfg: dict[str, object] | None = None,
) -> tuple[int, int, int, int]:
    """Score a raw slot candidate (higher is better): YAML title match > same-day > fewer stopwords > length."""
    text = str(cand["text"])
    yaml_match = 1 if (isinstance(expected_slot_cfg, dict) and _text_matches_slot_info(text, expected_slot_cfg)) else 0
    same_day = 1 if cand["source_date"] == cand["target_date"] else 0
    words = KANNADA_WORD_RE.findall(text)
    stop_hits = sum(1 for w in words if w in stopwords)
    return (yaml_match, same_day, -stop_hits, min(len(text), MAX_SLOT_CHARS))


def _merge_slot_candidates_option_b(
    candidates: list[dict[str, object]],
    stopwords: set[str],
    similarity_threshold: float = MERGE_ALT_SIMILARITY_THRESHOLD,
    expected_slot_cfg: dict[str, object] | None = None,
) -> tuple[str, bool]:
    """Merge 1+ raw candidates for the same `(station, date, hhmm)` using Option B.

    Returns `(merged_line, had_alt)`:
    - Single candidate or near-identical duplicates (`ratio >= similarity_threshold`): returns best line.
    - Meaningfully different variants (`ratio < similarity_threshold`): returns `best || ALT: second_best`.
    """
    ranked = sorted(
        candidates,
        key=lambda c: _candidate_quality_score(c, stopwords, expected_slot_cfg=expected_slot_cfg),
        reverse=True,
    )
    best_text = str(ranked[0]["text"]).strip()
    if len(ranked) == 1:
        return best_text, False

    best_norm = " ".join(KANNADA_WORD_RE.findall(best_text))
    for alt in ranked[1:]:
        alt_text = str(alt["text"]).strip()
        alt_norm = " ".join(KANNADA_WORD_RE.findall(alt_text))
        if not alt_norm:
            continue
        # Drop tiny stub ALT fragments (e.g. "1810 ಆರು ನ." / "2030 ಹಿಂದಿ.") that add no
        # useful details and only inflate Stage 2/3 prompt lengths.
        if len(alt_norm) < 20 or (best_norm and len(alt_norm) < int(0.35 * len(best_norm))):
            continue
        ratio = SequenceMatcher(None, best_norm, alt_norm).ratio()
        if ratio < similarity_threshold:
            return f"{best_text}{ALT_SEPARATOR}{alt_text}", True

    return best_text, False


def build_daily_combined_files(
    audio_dir: Path,
    station_config: dict[str, object] | None,
    stopwords: set[str],
    logger: logging.Logger,
    only_dates: set[str] | None = None,
) -> list[Path]:
    """Stage 1.5: Combine raw Stage 1 bulletins into 1 `<DDMMYY>_combined_kannada.txt` per (station, date).

    Tracks contributing source filenames in `<station_dir>/.combined_manifest.json`:
    - Unchanged source sets and merged text preserve existing Stage 2/3/4 outputs.
    - If the source set or merged text changes, rebuilds `<DDMMYY>_combined_kannada.txt` and removes
      stale derived `*_combined_{english,clean_kannada,romanized}.txt` so Stages 2-4 refresh cleanly.
    - When `only_dates` is provided (e.g. `{"041226", "051226"}`), ignores target dates outside
      that set so cross-batch next-day slots (e.g. `041226_1800` mentioning `051226`) don't waste
      GPU translating a partial day that a later batch will overwrite.
    """
    raw_files = sorted(p for p in audio_dir.rglob("*.txt") if is_raw_kannada_transcript(p))
    logger.info("--- Stage 1.5: CPU Daily Pre-Merge (Option B) across %d raw file(s) ---", len(raw_files))

    # Group slots by (station_dir, target_date_ddmmyy) -> hhmm -> list[slot_dict]
    grouped: dict[tuple[Path, str], dict[str, list[dict[str, object]]]] = defaultdict(lambda: defaultdict(list))
    sources_by_day: dict[tuple[Path, str], set[str]] = defaultdict(set)

    for raw_path in raw_files:
        try:
            slots = extract_dated_slots_from_raw(raw_path, audio_dir, station_config)
        except Exception as exc:
            logger.warning("[merge-skip] Could not parse %s: %s", raw_path.name, exc)
            continue
        for s in slots:
            target_dd = str(s["target_date"])
            if only_dates is not None and target_dd not in only_dates:
                continue
            key = (Path(s["station_dir"]), target_dd)
            grouped[key][str(s["hhmm"])].append(s)
            sources_by_day[key].add(str(s["source_file"]))

    # Load per-station manifests
    manifests: dict[Path, dict[str, list[str]]] = {}
    station_dirs = sorted({st_dir for st_dir, _ in grouped.keys()})
    for st_dir in station_dirs:
        m_path = st_dir / COMBINED_MANIFEST_FILENAME
        if m_path.is_file():
            try:
                loaded = json.loads(m_path.read_text(encoding="utf-8"))
                manifests[st_dir] = loaded if isinstance(loaded, dict) else {}
            except Exception:
                manifests[st_dir] = {}
        else:
            manifests[st_dir] = {}

    combined_paths: list[Path] = []
    built_count = 0
    reused_count = 0
    total_alt_lines = 0

    for (st_dir, ddmm), slots_by_hhmm in sorted(grouped.items(), key=lambda item: (str(item[0][0]), item[0][1])):
        out_path = st_dir / f"{ddmm}{COMBINED_SUFFIX}"
        src_list = sorted(sources_by_day[(st_dir, ddmm)])
        prev_sources = manifests[st_dir].get(out_path.name)

        day_slots_for_out, _ = resolve_day_slots(out_path, audio_dir, station_config)
        merged_lines: list[str] = []
        alt_here = 0
        for hhmm in sorted(slots_by_hhmm.keys()):
            merged_ln, had_alt = _merge_slot_candidates_option_b(
                slots_by_hhmm[hhmm],
                stopwords,
                expected_slot_cfg=day_slots_for_out.get(hhmm),
            )
            merged_lines.append(merged_ln)
            if had_alt:
                alt_here += 1

        if not merged_lines:
            continue

        merged_text = "\n".join(merged_lines) + "\n"
        combined_exists = out_path.is_file()
        if combined_exists and prev_sources == src_list and out_path.read_text(encoding="utf-8") == merged_text:
            reused_count += 1
            combined_paths.append(out_path)
            continue

        out_path.write_text(merged_text, encoding="utf-8")
        manifests[st_dir][out_path.name] = src_list
        built_count += 1
        total_alt_lines += alt_here

        # Existing derivatives were generated from the earlier merged text or source set.
        if combined_exists or (prev_sources is not None and prev_sources != src_list):
            for stale in (build_english_path(out_path), build_clean_path(out_path), build_romanized_path(out_path)):
                if stale.is_file():
                    try:
                        stale.unlink()
                    except Exception:
                        pass

        logger.info(
            "[merge-day] %s | sources=%d | slots=%d | alt_reconcile=%d",
            format_rel_path(out_path, audio_dir),
            len(src_list),
            len(merged_lines),
            alt_here,
        )
        combined_paths.append(out_path)

    for st_dir, manifest in manifests.items():
        try:
            (st_dir / COMBINED_MANIFEST_FILENAME).write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        except Exception as exc:
            logger.warning("Could not write manifest in %s: %s", st_dir, exc)

    logger.info(
        "Stage 1.5 complete: %d daily combined file(s) (%d built/updated, %d unchanged, %d ALT slots) from %d raw file(s).",
        len(combined_paths),
        built_count,
        reused_count,
        total_alt_lines,
        len(raw_files),
    )
    return combined_paths


def chunk_lines(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Group non-empty lines into chunks of at most `max_chars` without splitting mid-line."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    chunks: list[str] = []
    cur_lines: list[str] = []
    cur_len = 0

    for line in lines:
        if len(line) > max_chars:
            if cur_lines:
                chunks.append("\n".join(cur_lines))
                cur_lines, cur_len = [], 0
            for i in range(0, len(line), max_chars):
                chunks.append(line[i : i + max_chars])
            continue

        added = len(line) + (1 if cur_lines else 0)
        if cur_len + added <= max_chars:
            cur_lines.append(line)
            cur_len += added
        else:
            chunks.append("\n".join(cur_lines))
            cur_lines, cur_len = [line], len(line)

    if cur_lines:
        chunks.append("\n".join(cur_lines))
    return chunks


def chunk_paired_lines(
    raw_text: str,
    english_text: str,
    max_chars: int = MAX_CHUNK_CHARS,
) -> list[tuple[str, str]]:
    """Chunk raw Kannada and English in lockstep by line index for Stage 3 dual-input refinement.

    If line counts differ slightly between raw Kannada and English, falls back to slicing
    English proportionally so every raw chunk still receives its matching English context.
    """
    raw_lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]
    en_lines = [ln.strip() for ln in english_text.splitlines() if ln.strip()]
    if not raw_lines:
        return []

    # Group raw lines into chunks and pair with corresponding English lines.
    pairs: list[tuple[str, str]] = []
    cur_raw: list[str] = []
    cur_en: list[str] = []
    cur_len = 0
    total_raw = len(raw_lines)
    total_en = len(en_lines)

    for idx, r_line in enumerate(raw_lines):
        # Map raw line index to English line index (1:1 when line counts match).
        if total_en == total_raw:
            e_line = en_lines[idx]
        elif total_en > 0:
            en_idx = min(total_en - 1, int(idx * total_en / total_raw))
            e_line = en_lines[en_idx]
        else:
            e_line = ""

        added = len(r_line) + (1 if cur_raw else 0)
        if cur_raw and cur_len + added > max_chars:
            pairs.append(("\n".join(cur_raw), "\n".join(cur_en)))
            cur_raw, cur_en, cur_len = [r_line], [e_line], len(r_line)
        else:
            cur_raw.append(r_line)
            cur_en.append(e_line)
            cur_len += added

    if cur_raw:
        pairs.append(("\n".join(cur_raw), "\n".join(cur_en)))
    return pairs


def detect_gpu_profile(requested_model_id: str = LLM_MODEL_ID) -> dict[str, object]:
    """Auto-tune precision, model choice, quantization, and batch sizes for A100, L4, or T4 GPUs.

    Separates the vLLM model/quantization from the `transformers` fallback model because modern
    vLLM builds removed `quantization="bitsandbytes"` support:
    - A100 / >=38 GB VRAM: native bfloat16 `google/gemma-2-9b-it` with vLLM CUDA graphs.
    - L4 / >=22 GB VRAM: vLLM dynamic FP8 (`quantization="fp8"`) on `google/gemma-2-9b-it`
      (native Ada Lovelace FP8 W8A8, ~10 GB weights + generous KV cache), falling back to
      4-bit `unsloth/gemma-2-9b-it-bnb-4bit` on `transformers` if vLLM is unavailable.
    - T4 / <22 GB VRAM: skips vLLM (no native FP8 on Turing SM 7.5) and loads pre-quantized
      4-bit `unsloth/gemma-2-9b-it-bnb-4bit` directly via `transformers`.
    """
    assert torch.cuda.is_available(), "Select a GPU runtime (A100 / L4 / T4) in Colab first."
    props = torch.cuda.get_device_properties(0)
    gpu_name = props.name
    vram_gb = props.total_memory / (1024 ** 3)
    bf16_ok = torch.cuda.is_bf16_supported()

    if vram_gb >= 70.0:
        tier = "A100-80GB"
        torch_dtype = torch.bfloat16 if bf16_ok else torch.float16
        vllm_dtype = "bfloat16" if bf16_ok else "float16"
        default_vllm_model: str | None = "google/gemma-2-9b-it"
        default_vllm_quant: str | None = None
        vllm_mem_util = VLLM_GPU_MEM_UTIL
        default_transformers_model = "google/gemma-2-9b-it"
        use_4bit = False
        enforce_eager = False
        asr_batch, asr_file_group, llm_batch, file_group = 64, 16, 48, 24
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    elif vram_gb >= 38.0:
        tier = "A100-40GB"
        torch_dtype = torch.bfloat16 if bf16_ok else torch.float16
        vllm_dtype = "bfloat16" if bf16_ok else "float16"
        default_vllm_model = "google/gemma-2-9b-it"
        default_vllm_quant = None
        vllm_mem_util = VLLM_GPU_MEM_UTIL
        default_transformers_model = "google/gemma-2-9b-it"
        use_4bit = False
        enforce_eager = False  # Enable CUDA graphs on 40+ GB VRAM for peak vLLM tok/s
        asr_batch, asr_file_group, llm_batch, file_group = 48, 12, 32, 16
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    elif vram_gb >= 22.0:
        tier = "L4/24GB"
        torch_dtype = torch.bfloat16 if bf16_ok else torch.float16
        vllm_dtype = "bfloat16" if bf16_ok else "float16"
        # L4 (Ada Lovelace, SM 8.9) runs vLLM FP8 natively while avoiding bitsandbytes errors;
        # use 0.85 utilization so vLLM stays inside post-Whisper free VRAM (~20.08/22.03 GiB),
        # and fall back cleanly to 4-bit transformers if vLLM is unavailable.
        default_vllm_model = "google/gemma-2-9b-it"
        default_vllm_quant = "fp8_per_tensor"
        vllm_mem_util = VLLM_GPU_MEM_UTIL_L4
        default_transformers_model = "unsloth/gemma-2-9b-it-bnb-4bit"
        use_4bit = True
        enforce_eager = True
        # L4 (24 GB VRAM) handles 48 fp16 Whisper windows per batch comfortably without OOM.
        asr_batch, asr_file_group, llm_batch, file_group = 48, 10, 20, 12
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    else:
        tier = "T4/16GB"
        torch_dtype = torch.float16
        vllm_dtype = "float16"
        default_vllm_model = None
        default_vllm_quant = None
        vllm_mem_util = VLLM_GPU_MEM_UTIL
        default_transformers_model = "unsloth/gemma-2-9b-it-bnb-4bit"
        use_4bit = True
        enforce_eager = True
        asr_batch, asr_file_group, llm_batch, file_group = (
            ASR_BATCH_SIZE,
            ASR_FILE_GROUP_SIZE,
            LLM_BATCH_SIZE,
            LLM_FILE_GROUP_SIZE,
        )

    if requested_model_id == "auto":
        vllm_model = default_vllm_model
        vllm_quant = default_vllm_quant
        transformers_model = default_transformers_model
    else:
        req_lower = requested_model_id.lower()
        transformers_model = requested_model_id
        if "4bit" in req_lower or "bnb" in req_lower:
            # Modern vLLM removed bitsandbytes quantization; skip vLLM startup waste for bnb models.
            vllm_model = None
            vllm_quant = None
            use_4bit = True
        else:
            vllm_model = requested_model_id
            # Pre-quantized FP8/AWQ checkpoints self-describe quantization in config.json.
            if any(tag in req_lower for tag in ("fp8", "awq", "gptq", "int8", "int4")):
                vllm_quant = None
            elif 22.0 <= vram_gb < 38.0:
                vllm_quant = "fp8_per_tensor"
            else:
                vllm_quant = None

    resolved_model = vllm_model or transformers_model

    return {
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "tier": tier,
        "torch_dtype": torch_dtype,
        "vllm_dtype": vllm_dtype,
        "model_id": resolved_model,
        "vllm_model_id": vllm_model,
        "vllm_quantization": vllm_quant,
        "vllm_gpu_memory_utilization": vllm_mem_util,
        "transformers_model_id": transformers_model,
        "use_4bit": use_4bit,
        "enforce_eager": enforce_eager,
        "asr_batch_size": asr_batch,
        "asr_file_group_size": asr_file_group,
        "llm_batch_size": llm_batch,
        "file_group_size": file_group,
    }


def load_t4_llm(
    model_id: str = LLM_MODEL_ID,
    backend: str = LLM_BACKEND,
    logger: logging.Logger | None = None,
    gpu_profile: dict[str, object] | None = None,
) -> tuple[object, object, float, str]:
    """Load the LLM onto GPU using vLLM (A100 native bf16 / L4 FP8) or `transformers` (4-bit).

    When `backend="auto"`, tries `vllm` first whenever the GPU profile provides a vLLM-compatible
    model (`vllm_model_id`), and falls back cleanly to `transformers` (`transformers_model_id`)
    with eager/SDPA attention + length-sorted GPU batching if `vllm` is unavailable or unsupported.
    """
    assert torch.cuda.is_available(), "Select a GPU runtime (A100 / L4 / T4) in Colab first."
    profile = gpu_profile or detect_gpu_profile(model_id)
    vllm_model = profile.get("vllm_model_id")
    vllm_quant = profile.get("vllm_quantization")
    vllm_mem_util = float(profile.get("vllm_gpu_memory_utilization", VLLM_GPU_MEM_UTIL))
    transformers_model = str(profile.get("transformers_model_id") or profile["model_id"])
    torch_dtype = profile["torch_dtype"]
    vllm_dtype = str(profile["vllm_dtype"])
    use_4bit = bool(profile["use_4bit"])
    enforce_eager = bool(profile["enforce_eager"])

    try:
        import hf_transfer  # noqa: F401
        os.environ.setdefault("HF_HUB_ENABLE_HF_TRANSFER", "1")
    except Exception:
        pass

    hf_token = get_hf_token()
    if hf_token:
        os.environ.setdefault("HF_TOKEN", hf_token)

    is_prequantized = "4bit" in transformers_model.lower()
    want_vllm = backend in ("auto", "vllm")

    # 1. Try vLLM first only when a vLLM-compatible model is configured (skips bnb/T4 cleanly).
    if want_vllm and vllm_model:
        try:
            from vllm import LLM as VllmEngine

            torch.cuda.synchronize()
            load_start = time.perf_counter()
            vllm_kwargs: dict[str, object] = {
                "model": str(vllm_model),
                "dtype": vllm_dtype,
                "max_model_len": VLLM_MAX_MODEL_LEN,
                "gpu_memory_utilization": vllm_mem_util,
                "enforce_eager": enforce_eager,
                "trust_remote_code": False,
            }
            if vllm_quant:
                vllm_kwargs["quantization"] = str(vllm_quant)
            try:
                engine = VllmEngine(**vllm_kwargs)
            except Exception as quant_exc:
                err_msg = str(quant_exc).lower()
                if (
                    str(vllm_quant or "") == "fp8_per_tensor"
                    and ("fp8_per_tensor" in err_msg or "quantization" in err_msg)
                ):
                    if logger is not None:
                        logger.info(
                            "vLLM rejected quantization=%s; retrying with legacy quantization='fp8'.",
                            vllm_quant,
                        )
                    vllm_kwargs["quantization"] = "fp8"
                    engine = VllmEngine(**vllm_kwargs)
                else:
                    raise
            tokenizer = engine.get_tokenizer()
            torch.cuda.synchronize()
            return tokenizer, engine, time.perf_counter() - load_start, "vllm"
        except Exception as exc:
            if backend == "vllm":
                raise
            if logger is not None:
                detail = " | ".join(ln.strip() for ln in str(exc).splitlines()[:3] if ln.strip())
                logger.info(
                    "vLLM unavailable (%s: %s); falling back to transformers (%s) + length-sorted batching.",
                    type(exc).__name__,
                    detail[:220],
                    transformers_model,
                )
    elif want_vllm and not vllm_model:
        if backend == "vllm":
            raise RuntimeError(
                f"vLLM backend requested, but model {transformers_model!r} on tier "
                f"{profile.get('tier')} requires bitsandbytes/transformers."
            )
        if logger is not None:
            logger.info(
                "Skipping vLLM on %s (%s uses 4-bit bitsandbytes); loading transformers directly.",
                profile.get("tier"),
                transformers_model,
            )

    # 2. Fallback: Hugging Face transformers + length-sorted batching.
    torch.cuda.synchronize()
    load_start = time.perf_counter()

    tokenizer = AutoTokenizer.from_pretrained(transformers_model, token=hf_token)
    # Left-padding is required for batched decoder-only generation so all prompts align at the end.
    tokenizer.padding_side = "left"
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    load_kwargs: dict[str, object] = {
        "device_map": "auto",
        "dtype": torch_dtype,
        "token": hf_token,
    }
    # Gemma-2 uses attention logit soft-capping and requires eager attention in transformers.
    if "gemma-2" in transformers_model.lower():
        load_kwargs["attn_implementation"] = "eager"
    else:
        load_kwargs["attn_implementation"] = "sdpa"
    if use_4bit and not is_prequantized:
        load_kwargs["quantization_config"] = BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch_dtype,
        )

    model = AutoModelForCausalLM.from_pretrained(transformers_model, **load_kwargs)
    # Clear default generation_config.max_length so passing max_new_tokens doesn't spam warnings.
    if getattr(model, "generation_config", None) is not None:
        model.generation_config.max_length = None
    model.eval()

    torch.cuda.synchronize()
    return tokenizer, model, time.perf_counter() - load_start, "transformers"


def _generate_batch_raw(
    tokenizer: object,
    model: object,
    user_contents: list[str],
    batch_size: int = LLM_BATCH_SIZE,
    max_new_tokens: int | None = None,
    content_token_estimates: list[int] | None = None,
    logger: logging.Logger | None = None,
) -> tuple[list[str], float]:
    """Run user prompts through vLLM (continuous batching) or transformers (length-sorted batches).

    - On **vLLM**: dispatches all prompts in a single continuous-batched GPU call with per-prompt
      `SamplingParams(temperature=0.0, max_tokens=...)` (zero padding waste).
    - On **transformers**: sorts prompts by character length before slicing into `batch_size` GPU
      batches so short prompts never waste compute waiting on long ones, then restores original order.
    """
    if not user_contents:
        return [], 0.0

    # Format every chunk via the model's chat template (single 'user' role works on Gemma-2 & Qwen).
    formatted_prompts = [
        tokenizer.apply_chat_template(
            [{"role": "user", "content": content}],
            tokenize=False,
            add_generation_prompt=True,
        )
        for content in user_contents
    ]

    # Fast path: vLLM continuous batching.
    if type(model).__name__ == "LLM" and hasattr(model, "get_tokenizer"):
        from vllm import SamplingParams

        per_prompt_params: list[SamplingParams] = []
        for idx in range(len(formatted_prompts)):
            if max_new_tokens is not None:
                tok_cap = max_new_tokens
            elif content_token_estimates is not None:
                tok_cap = min(MAX_NEW_TOKENS, max(96, content_token_estimates[idx] + 96))
            else:
                tok_cap = MAX_NEW_TOKENS
            per_prompt_params.append(SamplingParams(temperature=0.0, max_tokens=tok_cap))

        torch.cuda.synchronize()
        start_ts = time.perf_counter()
        vllm_outs = model.generate(formatted_prompts, per_prompt_params, use_tqdm=False)
        torch.cuda.synchronize()
        outputs_list = [
            (req.outputs[0].text.strip() if req.outputs else "")
            for req in vllm_outs
        ]
        return outputs_list, time.perf_counter() - start_ts

    # Fallback path: transformers with length-sorted left-padded batching + automatic OOM halving.
    sorted_indices = sorted(range(len(formatted_prompts)), key=lambda i: len(formatted_prompts[i]))
    restored_outputs: list[str] = [""] * len(formatted_prompts)

    torch.cuda.synchronize()
    start_ts = time.perf_counter()

    cur_bs = max(1, batch_size)
    pos = 0
    batch_num = 0
    total_prompts = len(sorted_indices)
    while pos < total_prompts:
        idx_slice = sorted_indices[pos : pos + cur_bs]
        batch = [formatted_prompts[i] for i in idx_slice]

        if max_new_tokens is not None:
            batch_max_new = max_new_tokens
        elif content_token_estimates is not None:
            est_slice = [content_token_estimates[i] for i in idx_slice]
            batch_max_new = min(MAX_NEW_TOKENS, max(96, max(est_slice) + 96))
        else:
            batch_max_new = MAX_NEW_TOKENS

        inputs = None
        gen_out = None
        sub_start = time.perf_counter()
        try:
            inputs = tokenizer(batch, return_tensors="pt", padding=True).to(model.device)
            prompt_len = inputs["input_ids"].shape[1]
            est_total_batches = batch_num + (total_prompts - pos + cur_bs - 1) // cur_bs
            batch_label = f"{batch_num + 1}/{est_total_batches} (bs={len(idx_slice)})"
            if logger is not None:
                logger.debug(
                    "[BATCH-> ] %s | prompt=%d tok | max_new=%d",
                    batch_label,
                    prompt_len,
                    batch_max_new,
                )
            llm_streamer = _GenerationHeartbeatStreamer(
                logger=logger,
                label=batch_label,
                max_new_tokens=batch_max_new,
                skip_first_prompt=True,
            )
            with torch.no_grad():
                gen_out = model.generate(
                    **inputs,
                    max_new_tokens=batch_max_new,
                    do_sample=False,
                    pad_token_id=tokenizer.pad_token_id,
                    streamer=llm_streamer,
                )
            # Because padding_side="left", newly generated tokens start at index `prompt_len` for all rows.
            decoded_batch = tokenizer.batch_decode(gen_out[:, prompt_len:], skip_special_tokens=True)
            for orig_idx, decoded in zip(idx_slice, decoded_batch):
                restored_outputs[orig_idx] = decoded.strip()
            pos += len(idx_slice)
            batch_num += 1
            if logger is not None:
                rem_batches = (total_prompts - pos + cur_bs - 1) // cur_bs
                logger.debug(
                    "[BATCH   ] %d/%d (bs=%d, chunks=%d/%d) | %s",
                    batch_num,
                    batch_num + rem_batches,
                    len(idx_slice),
                    pos,
                    total_prompts,
                    format_duration(time.perf_counter() - sub_start),
                )
        except torch.cuda.OutOfMemoryError:
            # Release tensor refs via None (not `del`) so the `finally` block never raises UnboundLocalError.
            inputs = None
            gen_out = None
            gc.collect()
            torch.cuda.empty_cache()
            if cur_bs == 1:
                raise
            old_bs = cur_bs
            # Step 3 -> 2 -> 1 cleanly instead of jumping straight from 3 to 1.
            cur_bs = 2 if cur_bs == 3 else max(1, cur_bs // 2)
            if logger is not None:
                logger.debug("[BATCH   ] OOM at bs=%d -> retrying with bs=%d", old_bs, cur_bs)
            continue
        finally:
            inputs = None
            gen_out = None
            torch.cuda.empty_cache()

    torch.cuda.synchronize()
    return restored_outputs, time.perf_counter() - start_ts


def _estimate_output_tokens(lines: list[str], is_kannada_output: bool) -> int:
    """Estimate a safe upper bound on output tokens for a chunk of lines."""
    total_chars = sum(len(ln) + 6 for ln in lines)
    # Kannada UTF-8 text uses ~1.1-1.3 tokens/char in Gemma-2; English/Romanized uses ~0.5-0.7.
    factor = 1.35 if is_kannada_output else 0.85
    return min(MAX_NEW_TOKENS, max(96, int(total_chars * factor) + 64))


def run_llm_lines_aligned(
    tokenizer: AutoTokenizer,
    model: AutoModelForCausalLM,
    chunk_line_groups: list[list[str]],
    prompt_builder: Callable[[list[str]], str] | None = None,
    batch_size: int = LLM_BATCH_SIZE,
    normalize_numbers: bool = False,
    require_kannada: bool = False,
    chunk_contexts: list[str] | None = None,
    logger: logging.Logger | None = None,
    *,
    prompt_header: str | None = None,
) -> tuple[list[list[str]], float]:
    """Run chunked `[L1]..[Lk]` prompts with strict 1-to-1 line alignment and refusal guards.

    Returns `(resolved_lines_per_chunk, total_gpu_seconds)` so callers can batch chunks across
    multiple files in one GPU pass and slice results cleanly back to each file.
    """
    if not chunk_line_groups:
        return [], 0.0
    if prompt_header is None and prompt_builder is None:
        raise ValueError("Provide either prompt_header or prompt_builder.")

    def _with_ctx(lines: list[str], ctx: str) -> str:
        # Static instructions MUST sit at token 0 before per-chunk <bulletin_context> /
        # <known_slots> / <glossary> blocks so vLLM Automatic Prefix Caching reuses the
        # instruction KV cache across every chunk instead of recomputing it per request.
        if prompt_header is not None:
            return (
                f"{prompt_header}\n\n"
                + (f"{ctx}\n\n" if ctx else "")
                + f"<kannada_text>\n{format_numbered_lines(lines)}\n</kannada_text>"
            )
        assert prompt_builder is not None
        base = prompt_builder(lines)
        if not ctx:
            return base
        if "<kannada_text>" in base:
            return base.replace("<kannada_text>", f"{ctx}\n\n<kannada_text>", 1)
        return f"{ctx}\n\n{base}"

    ctxs = chunk_contexts if (chunk_contexts is not None and len(chunk_contexts) == len(chunk_line_groups)) else [""] * len(chunk_line_groups)
    prompts = [_with_ctx(lines, ctx) for lines, ctx in zip(chunk_line_groups, ctxs)]
    tok_estimates = [_estimate_output_tokens(lines, is_kannada_output=require_kannada) for lines in chunk_line_groups]
    raw_outputs, total_sec = _generate_batch_raw(
        tokenizer, model, prompts, batch_size=batch_size, content_token_estimates=tok_estimates, logger=logger
    )

    # Collect parsed lines per chunk and queue any missing/refused lines for single-line retry.
    resolved_chunks: list[list[str | None]] = []
    retry_coords: list[tuple[int, int, str, str]] = []

    for c_idx, (in_lines, raw_out, ctx) in enumerate(zip(chunk_line_groups, raw_outputs, ctxs)):
        parsed = parse_numbered_lines(raw_out, len(in_lines))
        chunk_res: list[str | None] = []
        for l_idx, src_line in enumerate(in_lines):
            candidate = parsed.get(l_idx + 1, "").strip()
            if candidate and normalize_numbers:
                candidate = normalize_english_numbers(candidate)
            if candidate:
                candidate = _enforce_line_hhmm(src_line, candidate)
            is_bad_en = (not require_kannada) and normalize_numbers and is_kanglish_line(src_line, candidate)
            if not candidate or (require_kannada and is_english_refusal_line(src_line, candidate)) or is_bad_en:
                chunk_res.append(None)
                retry_coords.append((c_idx, l_idx, src_line, ctx))
            else:
                chunk_res.append(candidate)
        resolved_chunks.append(chunk_res)

    # Single-line batched retry with a tight token cap for any dropped or refused lines.
    if retry_coords:
        if logger is not None:
            logger.info(
                "[retry-align] Retrying %d missing/refused line(s) individually.",
                len(retry_coords),
            )
        retry_prompts = [_with_ctx([src_line], ctx) for _, _, src_line, ctx in retry_coords]
        retry_estimates = [
            min(320, _estimate_output_tokens([src_line], is_kannada_output=require_kannada))
            for _, _, src_line, _ in retry_coords
        ]
        retry_outs, retry_sec = _generate_batch_raw(
            tokenizer, model, retry_prompts, batch_size=batch_size, content_token_estimates=retry_estimates, logger=logger
        )
        total_sec += retry_sec
        for (c_idx, l_idx, src_line, _), r_out in zip(retry_coords, retry_outs):
            parsed_one = parse_numbered_lines(r_out, 1)
            candidate = parsed_one.get(1, "").strip()
            if not candidate:
                first_ln = next((ln.strip() for ln in r_out.splitlines() if ln.strip()), "")
                m_tag = _LINE_TAG_RE.match(first_ln)
                candidate = m_tag.group(2).strip() if m_tag else first_ln
            if candidate and normalize_numbers:
                candidate = normalize_english_numbers(candidate)
            if candidate:
                candidate = _enforce_line_hhmm(src_line, candidate)
            if not candidate or (require_kannada and is_english_refusal_line(src_line, candidate)):
                resolved_chunks[c_idx][l_idx] = src_line
            else:
                resolved_chunks[c_idx][l_idx] = candidate

    final_chunks = [[ln for ln in chunk if ln is not None] for chunk in resolved_chunks]
    return final_chunks, total_sec


def run_llm_dual_aligned(
    tokenizer: AutoTokenizer,
    model: AutoModelForCausalLM,
    paired_chunks: list[tuple[list[str], list[str]]],
    dual_prompt_header: str,
    solo_prompt_header: str,
    batch_size: int = LLM_BATCH_SIZE,
    chunk_contexts: list[str] | None = None,
    logger: logging.Logger | None = None,
) -> tuple[list[list[str]], float]:
    """Run Stage 3 dual-input (`<raw_kannada>` + `<english_reference>`) with strict 1-to-1 guards.

    Returns `(resolved_lines_per_chunk, total_gpu_seconds)` for cross-file batching.
    """
    if not paired_chunks:
        return [], 0.0

    ctxs = chunk_contexts if (chunk_contexts is not None and len(chunk_contexts) == len(paired_chunks)) else [""] * len(paired_chunks)
    # Place static dual_prompt_header before per-chunk ctx so vLLM Automatic Prefix Caching
    # caches the full instruction + base-glossary prefix across every dual chunk in Stage 3.
    prompts = [
        f"{dual_prompt_header}\n\n"
        + (f"{ctx}\n\n" if ctx else "")
        + f"<raw_kannada>\n{format_numbered_lines(r_lines)}\n</raw_kannada>\n\n"
        + f"<english_reference>\n{format_numbered_lines(e_lines)}\n</english_reference>"
        for (r_lines, e_lines), ctx in zip(paired_chunks, ctxs)
    ]
    tok_estimates = [_estimate_output_tokens(r_lines, is_kannada_output=True) for r_lines, _ in paired_chunks]
    raw_outputs, total_sec = _generate_batch_raw(
        tokenizer, model, prompts, batch_size=batch_size, content_token_estimates=tok_estimates, logger=logger
    )

    resolved_chunks: list[list[str | None]] = []
    retry_coords: list[tuple[int, int, str, str]] = []

    for c_idx, ((r_lines, e_lines), raw_out) in enumerate(zip(paired_chunks, raw_outputs)):
        parsed = parse_numbered_lines(raw_out, len(r_lines))
        chunk_res: list[str | None] = []
        for l_idx, (r_line, e_line) in enumerate(zip(r_lines, e_lines)):
            candidate = parsed.get(l_idx + 1, "").strip()
            if candidate:
                candidate = _enforce_line_hhmm(r_line, candidate)
            if not candidate or is_english_refusal_line(r_line, candidate):
                chunk_res.append(None)
                retry_coords.append((c_idx, l_idx, r_line, e_line))
            else:
                chunk_res.append(candidate)
        resolved_chunks.append(chunk_res)

    # Single-line solo retry with tight token cap for any dropped or refused lines.
    if retry_coords:
        if logger is not None:
            logger.info(
                "[retry-s3] Retrying %d missing/refused line(s) individually.",
                len(retry_coords),
            )
        retry_prompts = [
            f"{solo_prompt_header}\n\n<kannada_text>\n[L1] {r_line}\n</kannada_text>"
            for _, _, r_line, _ in retry_coords
        ]
        retry_estimates = [
            min(320, _estimate_output_tokens([r_line], is_kannada_output=True))
            for _, _, r_line, _ in retry_coords
        ]
        retry_outs, retry_sec = _generate_batch_raw(
            tokenizer, model, retry_prompts, batch_size=batch_size, content_token_estimates=retry_estimates, logger=logger
        )
        total_sec += retry_sec
        for (c_idx, l_idx, r_line, _), r_out in zip(retry_coords, retry_outs):
            parsed_one = parse_numbered_lines(r_out, 1)
            candidate = parsed_one.get(1, "").strip()
            if not candidate:
                first_ln = next((ln.strip() for ln in r_out.splitlines() if ln.strip()), "")
                m_tag = _LINE_TAG_RE.match(first_ln)
                candidate = m_tag.group(2).strip() if m_tag else first_ln
            if candidate:
                candidate = _enforce_line_hhmm(r_line, candidate)
            if not candidate or is_english_refusal_line(r_line, candidate):
                resolved_chunks[c_idx][l_idx] = r_line
            else:
                resolved_chunks[c_idx][l_idx] = candidate

    final_chunks = [[ln for ln in chunk if ln is not None] for chunk in resolved_chunks]
    return final_chunks, total_sec


def run_stages_2_3_4_llm(
    audio_dir: Path,
    logger: logging.Logger,
    llm_model_id: str = LLM_MODEL_ID,
    glossary_path: Path | None = None,
    station_config_path: Path | None = None,
    glossary_min_frequency: int = GLOSSARY_MIN_FREQUENCY,
    glossary_top_n: int | None = GLOSSARY_TOP_N,
    update_glossary_on_run: bool = UPDATE_GLOSSARY_ON_RUN,
    run_stage4_romanize: bool = RUN_STAGE4_ROMANIZE,
    stage4_romanize_mode: str = STAGE4_ROMANIZE_MODE,
    run_stage35_spelling_polish: bool = True,
    llm_backend: str = LLM_BACKEND,
    file_group_size: int | None = None,
    llm_batch_size: int | None = None,
    gpu_profile: dict[str, object] | None = None,
    pipeline_start_ts: float | None = None,
    only_dates: set[str] | None = None,
) -> dict[str, float | int]:
    """Stages 2, 3 & 4: English -> Dual-Input Refined Kannada (+24h times) -> Romanized.

    Uses GPU-aware sizing (A100 native bf16 + large batches, L4/T4 4-bit), vLLM continuous
    batching (or transformers with SDPA + length-sorted batching), per-station bulletin context
    from `schedule.yaml`, known slots from `station_config.json`, and instant CPU Stage 4.
    """
    start_ref = pipeline_start_ts if pipeline_start_ts is not None else time.perf_counter()
    profile = gpu_profile or detect_gpu_profile(llm_model_id)
    resolved_model_id = str(profile["model_id"])
    active_llm_batch = llm_batch_size if llm_batch_size is not None else int(profile["llm_batch_size"])
    active_file_group = file_group_size if file_group_size is not None else int(profile["file_group_size"])
    logger.info(
        "--- Stages 2, 3 & 4: English -> Refined Kannada -> Romanized (%s, backend=%s, rom=%s/%s) ---",
        resolved_model_id,
        llm_backend,
        run_stage4_romanize,
        stage4_romanize_mode,
    )
    resolved_glossary_path = glossary_path if glossary_path is not None else (audio_dir / GLOSSARY_FILENAME)
    glossary_str, glossary_counts, glossary_manual, glossary_stopwords, glossary_files_scanned = load_glossary_from_json(
        resolved_glossary_path, top_n=glossary_top_n, logger=logger
    )
    load_transcript_rules(audio_dir / TRANSCRIPT_RULES_FILENAME, logger=logger)
    kn_spelling_rules = load_kannada_spelling_map(audio_dir / KANNADA_SPELLING_FILENAME, logger=logger)
    resolved_station_cfg_path = (
        station_config_path if station_config_path is not None else (audio_dir / STATION_CONFIG_FILENAME)
    )
    station_config = load_station_config(
        resolved_station_cfg_path,
        logger=logger,
        schedule_path=audio_dir / CAPTURE_SCHEDULE_FILENAME,
        regular_programs_path=audio_dir / REGULAR_PROGRAMS_FILENAME,
    )
    station_roman_overrides = collect_station_roman_overrides(station_config)
    # Build compact per-chunk glossary lists instead of injecting all ~200 terms into every chunk.
    # Auto-seed with Kannada words from regular_programs.yaml / station_config so recurring show
    # titles are always recognized in Stage 3 without duplicating them in glossary.json.
    _, station_kn_words = collect_station_kannada_terms(station_config)
    all_glossary_terms = list(
        dict.fromkeys([t.strip() for t in glossary_str.split(",") if t.strip()] + station_kn_words)
    )
    top_auto_terms = [
        w for w, _ in sorted(glossary_counts.items(), key=lambda kv: kv[1], reverse=True)[:25]
    ]
    core_glossary_terms = list(dict.fromkeys([*top_auto_terms, *glossary_manual[:15]]))
    refine_dual_prompt = build_refine_dual_prompt("")
    refine_solo_prompt = build_refine_solo_prompt("")
    newly_refined_texts: list[str] = []

    # Stage 1.5: Merge overlapping station bulletins per (station, target_date) on CPU (Option B).
    raw_files = build_daily_combined_files(
        audio_dir=audio_dir,
        station_config=station_config,
        stopwords=glossary_stopwords,
        logger=logger,
        only_dates=only_dates,
    )
    raw_set = set(raw_files)

    # Also discover standalone *_combined_clean_kannada.txt files whose combined raw .txt is absent.
    standalone_clean: list[Path] = []
    for p in sorted(audio_dir.rglob("*_combined_clean_kannada.txt")):
        if not p.is_file():
            continue
        base_raw = p.with_name(f"{p.stem[: -len('_clean_kannada')]}_kannada.txt")
        if base_raw not in raw_set:
            standalone_clean.append(p)

    logger.info(
        "Stages 2-4 discovered %d daily combined .txt and %d standalone clean .txt file(s).",
        len(raw_files),
        len(standalone_clean),
    )

    # Work item: (raw_path_or_None, en_path, clean_path, rom_path, need_en, need_clean, need_rom)
    work_items: list[tuple[Path | None, Path, Path, Path, bool, bool, bool]] = []
    skip_en = 0
    skip_clean = 0
    skip_rom = 0

    for raw_path in raw_files:
        rel_raw = format_rel_path(raw_path, audio_dir)
        en_path = build_english_path(raw_path)
        clean_path = build_clean_path(raw_path)
        rom_path = build_romanized_path(raw_path)

        need_en = not en_path.exists()
        need_clean = not clean_path.exists()
        # If Stage 3 still needs to generate clean_path, always regenerate rom_path too
        # so any stale/dirty Romanized file from a prior failed run is automatically healed.
        need_rom = run_stage4_romanize and (need_clean or (not rom_path.exists()))

        if not need_en:
            skip_en += 1
            logger.info("[skip-en] %s -> %s already exists", rel_raw, en_path.name)
        if not need_clean:
            skip_clean += 1
            logger.info("[skip-clean] %s -> %s already exists", rel_raw, clean_path.name)
        if not run_stage4_romanize:
            skip_rom += 1
        elif not need_rom:
            skip_rom += 1
            logger.info("[skip-rom] %s -> %s already exists", rel_raw, rom_path.name)

        if need_en or need_clean or need_rom:
            work_items.append((raw_path, en_path, clean_path, rom_path, need_en, need_clean, need_rom))

    for clean_path in standalone_clean:
        rel_clean = format_rel_path(clean_path, audio_dir)
        base_stem = clean_path.stem[: -len("_clean_kannada")]
        en_path = clean_path.with_name(f"{base_stem}_english.txt")
        rom_path = build_romanized_path(clean_path)
        skip_clean += 1
        need_en = not en_path.exists()
        need_rom = run_stage4_romanize and (not rom_path.exists())
        if not need_en:
            skip_en += 1
            logger.info("[skip-en] %s -> %s already exists", rel_clean, en_path.name)
        if not run_stage4_romanize:
            skip_rom += 1
        elif not need_rom:
            skip_rom += 1
            logger.info("[skip-rom] %s -> %s already exists", rel_clean, rom_path.name)
        if need_en or need_rom:
            work_items.append((None, en_path, clean_path, rom_path, need_en, False, need_rom))

    if not work_items:
        logger.info(
            "Stages 2-4: all files already processed (skip_en=%d, skip_clean=%d, skip_rom=%d).",
            skip_en, skip_clean, skip_rom,
        )
        return {
            "en_done": 0, "en_skip": skip_en,
            "clean_done": 0, "clean_skip": skip_clean,
            "rom_done": 0, "rom_skip": skip_rom,
            "failed": 0, "load_sec": 0.0, "en_sec": 0.0, "clean_sec": 0.0, "rom_sec": 0.0,
        }

    en_done = clean_done = rom_done = failed = 0
    load_sec = en_sec = clean_sec = rom_sec = 0.0
    tokenizer = None
    model = None
    active_backend = "none"

    try:
        total_llm_files = len(work_items)
        total_need_en = sum(1 for item in work_items if item[4])
        total_need_clean = sum(1 for item in work_items if item[5])
        total_need_rom = sum(1 for item in work_items if item[6])
        need_gpu_llm = (total_need_en > 0) or (total_need_clean > 0) or (
            total_need_rom > 0 and stage4_romanize_mode == "llm"
        )

        if need_gpu_llm:
            logger.info(
                "Loading LLM %s (backend=%s, tier=%s, dtype=%s, vllm_quant=%s, fallback=%s, batch=%d, file_group=%d) for %d pending file(s)...",
                resolved_model_id,
                llm_backend,
                profile["tier"],
                profile["vllm_dtype"],
                profile.get("vllm_quantization") or "none",
                profile.get("transformers_model_id") or resolved_model_id,
                active_llm_batch,
                active_file_group,
                len(work_items),
            )
            tokenizer, model, load_sec, active_backend = load_t4_llm(
                resolved_model_id, backend=llm_backend, logger=logger, gpu_profile=profile
            )
            logger.info("Loaded LLM (%s) in %.2fs", active_backend, load_sec)
        else:
            logger.info("Skipping GPU LLM load (only CPU Stage 4 Romanization pending).")

        # Process pending files in cross-file groups so GPU batches stay saturated.
        for g_start in range(0, total_llm_files, max(1, active_file_group)):
            group = work_items[g_start : g_start + max(1, active_file_group)]
            # Per-file mutable state inside this group.
            states: list[dict[str, object]] = []
            for offset, (raw_path, en_path, clean_path, rom_path, need_en, need_clean, need_rom) in enumerate(group):
                file_idx = g_start + offset + 1
                display_src = format_rel_path(raw_path or clean_path, audio_dir)
                raw_text: str | None = None
                en_text: str | None = None
                clean_text: str | None = None
                read_ok = True
                if raw_path is not None:
                    try:
                        raw_text = raw_path.read_text(encoding="utf-8")
                    except Exception as exc:
                        failed += 1
                        read_ok = False
                        logger.exception("[fail-read-raw] %s: %s", display_src, exc)
                if read_ok and not need_en and en_path.exists():
                    try:
                        en_text = en_path.read_text(encoding="utf-8")
                    except Exception as exc:
                        logger.warning("[warn-read-en] %s: %s", en_path.name, exc)
                if read_ok and not need_clean and clean_path.exists():
                    try:
                        clean_text = clean_path.read_text(encoding="utf-8")
                    except Exception as exc:
                        logger.warning("[warn-read-clean] %s: %s", clean_path.name, exc)
                bulletin_info = resolve_bulletin_info(raw_path or clean_path, audio_dir, station_config)
                day_slots, _ = resolve_day_slots(raw_path or clean_path, audio_dir, station_config)
                bulletin_hint = str(bulletin_info["prompt_hint"]) if bulletin_info else ""
                states.append({
                    "file_idx": file_idx,
                    "display_src": display_src,
                    "raw_path": raw_path,
                    "en_path": en_path,
                    "clean_path": clean_path,
                    "rom_path": rom_path,
                    "need_en": need_en and read_ok,
                    "need_clean": need_clean and read_ok and (raw_text is not None),
                    "need_rom": need_rom and read_ok,
                    "raw_text": raw_text,
                    "en_text": en_text,
                    "clean_text": clean_text,
                    "bulletin_info": bulletin_info,
                    "day_slots": day_slots,
                    "bulletin_hint": bulletin_hint,
                    "en_sec": 0.0,
                    "clean_sec": 0.0,
                    "rom_sec": 0.0,
                })

            # ---------------------------------------------------------------
            # Stage 2 (cross-file batched): Combined Kannada -> Merged English (with static-slot bypass)
            # ---------------------------------------------------------------
            en_all_chunks: list[list[str]] = []
            en_all_ctxs: list[str] = []
            en_slices: list[tuple[dict[str, object], int, int, int, dict[int, str]]] = []
            for st in states:
                if not st["need_en"]:
                    continue
                try:
                    raw_t = st["raw_text"]
                    src_for_en = scrub_whisper_repetitions(
                        raw_t if isinstance(raw_t, str) else Path(st["clean_path"]).read_text(encoding="utf-8")
                    )
                    src_for_en = apply_kannada_spelling_map(src_for_en, kn_spelling_rules)
                    all_lines = [ln.strip() for ln in src_for_en.splitlines() if ln.strip()]
                    llm_lines, en_bypassed = split_static_slot_lines(
                        all_lines, st["day_slots"], field="en"  # type: ignore[arg-type]
                    )
                    if en_bypassed:
                        logger.info(
                            "[static-bypass-en] %s | %d/%d static slot(s) handled on CPU",
                            st["display_src"], len(en_bypassed), len(all_lines),
                        )
                    stage2_chunk_chars = (
                        MAX_CHUNK_CHARS_VLLM if active_backend == "vllm" else MAX_CHUNK_CHARS
                    )
                    file_chunks = [
                        [ln for ln in chunk.splitlines() if ln.strip()]
                        for chunk in chunk_lines("\n".join(llm_lines), max_chars=stage2_chunk_chars)
                    ] if llm_lines else []
                    logger.info("[stage2-en] %s", st["display_src"])
                    c0 = len(en_all_chunks)
                    en_all_chunks.extend(file_chunks)
                    for ch_lines in file_chunks:
                        parts = [
                            p
                            for p in (
                                str(st["bulletin_hint"]),
                                build_chunk_known_slots_block(ch_lines, st["day_slots"]),  # type: ignore[arg-type]
                            )
                            if p
                        ]
                        en_all_ctxs.append("\n".join(parts))
                    en_slices.append((st, c0, len(en_all_chunks), len(all_lines), en_bypassed))
                except Exception as exc:
                    failed += 1
                    logger.exception("[fail-en] %s (continuing to Stage 3): %s", st["display_src"], exc)

            if en_slices:
                try:
                    en_resolved, t_en_group = (
                        run_llm_lines_aligned(
                            tokenizer,
                            model,
                            en_all_chunks,
                            batch_size=active_llm_batch,
                            normalize_numbers=True,
                            require_kannada=False,
                            chunk_contexts=en_all_ctxs,
                            logger=logger,
                            prompt_header=TRANSLATE_EN_PROMPT,
                        )
                        if en_all_chunks
                        else ([], 0.0)
                    )
                    en_sec += t_en_group
                    total_en_chunks = max(1, len(en_all_chunks))
                    for st, c0, c1, total_ln, en_bypassed in en_slices:
                        try:
                            llm_flat = [ln for ch in en_resolved[c0:c1] for ln in ch]
                            merged_en = merge_bypassed_lines(total_ln, llm_flat, en_bypassed)
                            en_text = _strip_alt_fallback("\n".join(merged_en))
                            Path(st["en_path"]).write_text(en_text, encoding="utf-8")
                            st["en_text"] = en_text
                            en_done += 1
                            est_sec = t_en_group * (c1 - c0) / total_en_chunks
                            st["en_sec"] = est_sec
                            logger.info(
                                "[done-en] %s | time=%.2fs -> %s",
                                st["display_src"], est_sec, Path(st["en_path"]).name,
                            )
                            logger.debug(
                                "[S2/4 EN ] %d/%d | %s | tot=%s | done=%d/%d pend=%d fail=%d\n-> %s",
                                st["file_idx"], total_llm_files,
                                format_duration(est_sec),
                                format_duration(time.perf_counter() - start_ref),
                                en_done, total_need_en, total_need_en - en_done, failed, st["display_src"],
                            )
                        except Exception as exc:
                            failed += 1
                            logger.exception("[fail-en-write] %s: %s", st["display_src"], exc)
                except Exception as exc:
                    failed += len(en_slices)
                    logger.exception("[fail-en-batch] Group %d: %s", g_start + 1, exc)

            # ---------------------------------------------------------------
            # Stage 3 (cross-file batched): Dual-Input (or Solo) -> Refined Kannada + 24h times
            # ---------------------------------------------------------------
            dual_all_chunks: list[tuple[list[str], list[str]]] = []
            dual_all_ctxs: list[str] = []
            dual_slices: list[tuple[dict[str, object], int, int, int, dict[int, str]]] = []
            solo_all_chunks: list[list[str]] = []
            solo_all_ctxs: list[str] = []
            solo_slices: list[tuple[dict[str, object], int, int, int, dict[int, str]]] = []

            for st in states:
                if not st["need_clean"] or not isinstance(st["raw_text"], str):
                    continue
                scrubbed_raw = scrub_whisper_repetitions(st["raw_text"])
                raw_lines_all = [ln.strip() for ln in scrubbed_raw.splitlines() if ln.strip()]
                llm_raw_lines, kn_bypassed = split_static_slot_lines(
                    raw_lines_all, st["day_slots"], field="kn"  # type: ignore[arg-type]
                )
                if kn_bypassed:
                    logger.info(
                        "[static-bypass-kn] %s | %d/%d static slot(s) handled on CPU",
                        st["display_src"], len(kn_bypassed), len(raw_lines_all),
                    )
                if isinstance(st["en_text"], str) and st["en_text"].strip():
                    logger.info("[stage3-refine-dual] %s", st["display_src"])
                    en_lines_all = [ln.strip() for ln in st["en_text"].splitlines() if ln.strip()]
                    llm_en_lines = [
                        en_lines_all[i] if i < len(en_lines_all) else ""
                        for i in range(len(raw_lines_all))
                        if i not in kn_bypassed
                    ]
                    if active_backend == "vllm":
                        dual_chunk_chars = MAX_DUAL_CHUNK_CHARS_VLLM
                    elif profile["tier"] == "T4/16GB":
                        dual_chunk_chars = MAX_DUAL_CHUNK_CHARS
                    else:
                        dual_chunk_chars = MAX_CHUNK_CHARS
                    paired = [
                        (
                            [ln for ln in r_chunk.splitlines() if ln.strip()],
                            [ln for ln in e_chunk.splitlines() if ln.strip()],
                        )
                        for r_chunk, e_chunk in chunk_paired_lines(
                            "\n".join(llm_raw_lines),
                            "\n".join(llm_en_lines),
                            max_chars=dual_chunk_chars,
                        )
                    ] if llm_raw_lines else []
                    c0 = len(dual_all_chunks)
                    dual_all_chunks.extend(paired)
                    for r_lines_ch, _ in paired:
                        parts = [
                            p
                            for p in (
                                str(st["bulletin_hint"]),
                                build_chunk_known_slots_block(r_lines_ch, st["day_slots"]),  # type: ignore[arg-type]
                                build_chunk_glossary_block(
                                    r_lines_ch,
                                    all_glossary_terms,
                                    core_terms=core_glossary_terms,
                                ),
                            )
                            if p
                        ]
                        dual_all_ctxs.append("\n".join(parts))
                    dual_slices.append((st, c0, len(dual_all_chunks), len(raw_lines_all), kn_bypassed))
                else:
                    logger.info("[stage3-refine-solo] %s (no English reference available)", st["display_src"])
                    solo_chunk_chars = (
                        MAX_CHUNK_CHARS_VLLM if active_backend == "vllm" else MAX_CHUNK_CHARS
                    )
                    solo = [
                        [ln for ln in chunk.splitlines() if ln.strip()]
                        for chunk in chunk_lines("\n".join(llm_raw_lines), max_chars=solo_chunk_chars)
                    ] if llm_raw_lines else []
                    c0 = len(solo_all_chunks)
                    solo_all_chunks.extend(solo)
                    for s_lines_ch in solo:
                        parts = [
                            p
                            for p in (
                                str(st["bulletin_hint"]),
                                build_chunk_known_slots_block(s_lines_ch, st["day_slots"]),  # type: ignore[arg-type]
                                build_chunk_glossary_block(
                                    s_lines_ch,
                                    all_glossary_terms,
                                    core_terms=core_glossary_terms,
                                ),
                            )
                            if p
                        ]
                        solo_all_ctxs.append("\n".join(parts))
                    solo_slices.append((st, c0, len(solo_all_chunks), len(raw_lines_all), kn_bypassed))

            if dual_slices:
                try:
                    # Dual-input prompts are ~2x longer: start T4 at bs=2 (avoids bs=3 eager-attn OOM
                    # and stays faster than bs=1 on medium chunks); L4/A100 use half of active_llm_batch.
                    dual_batch = (
                        min(2, active_llm_batch)
                        if profile["tier"] == "T4/16GB"
                        else max(1, active_llm_batch // 2)
                    )
                    dual_resolved, t_dual_group = (
                        run_llm_dual_aligned(
                            tokenizer,
                            model,
                            dual_all_chunks,
                            dual_prompt_header=refine_dual_prompt,
                            solo_prompt_header=refine_solo_prompt,
                            batch_size=dual_batch,
                            chunk_contexts=dual_all_ctxs,
                            logger=logger,
                        )
                        if dual_all_chunks
                        else ([], 0.0)
                    )
                    clean_sec += t_dual_group
                    total_dual_chunks = max(1, len(dual_all_chunks))
                    for st, c0, c1, total_ln, kn_bypassed in dual_slices:
                        try:
                            llm_flat = [ln for ch in dual_resolved[c0:c1] for ln in ch]
                            merged_kn = merge_bypassed_lines(total_ln, llm_flat, kn_bypassed)
                            clean_text = _strip_alt_fallback("\n".join(merged_kn))
                            clean_text = apply_kannada_spelling_map(clean_text, kn_spelling_rules)
                            src_name = Path(st["raw_path"] or st["clean_path"]).name
                            if not src_name.endswith(COMBINED_SUFFIX):
                                clean_text = normalize_kannada_times_to_24h(
                                    clean_text,
                                    filename=src_name,
                                    bulletin_info=st["bulletin_info"],  # type: ignore[arg-type]
                                    day_slots=st["day_slots"],  # type: ignore[arg-type]
                                )
                            Path(st["clean_path"]).write_text(clean_text, encoding="utf-8")
                            st["clean_text"] = clean_text
                            newly_refined_texts.append(clean_text)
                            clean_done += 1
                            est_sec = t_dual_group * (c1 - c0) / total_dual_chunks
                            st["clean_sec"] = est_sec
                            logger.info(
                                "[done-clean] %s | time=%.2fs -> %s",
                                st["display_src"], est_sec, Path(st["clean_path"]).name,
                            )
                            logger.debug(
                                "[S3/4 CLN] %d/%d | %s | tot=%s | done=%d/%d pend=%d fail=%d\n-> %s",
                                st["file_idx"], total_llm_files,
                                format_duration(est_sec),
                                format_duration(time.perf_counter() - start_ref),
                                clean_done, total_need_clean, total_need_clean - clean_done, failed, st["display_src"],
                            )
                        except Exception as exc:
                            failed += 1
                            logger.exception("[fail-clean-write] %s: %s", st["display_src"], exc)
                except Exception as exc:
                    failed += len(dual_slices)
                    logger.exception("[fail-clean-dual-batch] Group %d: %s", g_start + 1, exc)

            if solo_slices:
                try:
                    solo_resolved, t_solo_group = (
                        run_llm_lines_aligned(
                            tokenizer,
                            model,
                            solo_all_chunks,
                            batch_size=active_llm_batch,
                            normalize_numbers=False,
                            require_kannada=True,
                            chunk_contexts=solo_all_ctxs,
                            logger=logger,
                            prompt_header=refine_solo_prompt,
                        )
                        if solo_all_chunks
                        else ([], 0.0)
                    )
                    clean_sec += t_solo_group
                    total_solo_chunks = max(1, len(solo_all_chunks))
                    for st, c0, c1, total_ln, kn_bypassed in solo_slices:
                        try:
                            llm_flat = [ln for ch in solo_resolved[c0:c1] for ln in ch]
                            merged_kn = merge_bypassed_lines(total_ln, llm_flat, kn_bypassed)
                            clean_text = _strip_alt_fallback("\n".join(merged_kn))
                            clean_text = apply_kannada_spelling_map(clean_text, kn_spelling_rules)
                            src_name = Path(st["raw_path"] or st["clean_path"]).name
                            if not src_name.endswith(COMBINED_SUFFIX):
                                clean_text = normalize_kannada_times_to_24h(
                                    clean_text,
                                    filename=src_name,
                                    bulletin_info=st["bulletin_info"],  # type: ignore[arg-type]
                                    day_slots=st["day_slots"],  # type: ignore[arg-type]
                                )
                            Path(st["clean_path"]).write_text(clean_text, encoding="utf-8")
                            st["clean_text"] = clean_text
                            newly_refined_texts.append(clean_text)
                            clean_done += 1
                            est_sec = t_solo_group * (c1 - c0) / total_solo_chunks
                            st["clean_sec"] = est_sec
                            logger.info(
                                "[done-clean] %s | time=%.2fs -> %s",
                                st["display_src"], est_sec, Path(st["clean_path"]).name,
                            )
                            logger.debug(
                                "[S3/4 CLN] %d/%d | %s | tot=%s | done=%d/%d pend=%d fail=%d\n-> %s",
                                st["file_idx"], total_llm_files,
                                format_duration(est_sec),
                                format_duration(time.perf_counter() - start_ref),
                                clean_done, total_need_clean, total_need_clean - clean_done, failed, st["display_src"],
                            )
                        except Exception as exc:
                            failed += 1
                            logger.exception("[fail-clean-solo-write] %s: %s", st["display_src"], exc)
                except Exception as exc:
                    failed += len(solo_slices)
                    logger.exception("[fail-clean-solo-batch] Group %d: %s", g_start + 1, exc)

            # ---------------------------------------------------------------
            # Stage 3.5 (cross-file batched): Focused Kannada Spelling & Spacing Polish
            # Reuses the already-loaded GPU LLM with strict HHMM + length + script guardrails.
            # ---------------------------------------------------------------
            if run_stage35_spelling_polish and need_gpu_llm and model is not None:
                polish_prompt = build_kannada_spelling_polish_prompt()
                polish_all_chunks: list[list[str]] = []
                polish_all_ctxs: list[str] = []
                polish_slices: list[tuple[dict[str, object], int, int, list[str]]] = []
                polish_chunk_chars = (
                    MAX_CHUNK_CHARS_VLLM if active_backend == "vllm" else MAX_CHUNK_CHARS
                )
                for st in states:
                    if not st["need_clean"] or not isinstance(st["clean_text"], str) or not st["clean_text"].strip():
                        continue
                    src_lines = [ln.strip() for ln in st["clean_text"].splitlines() if ln.strip()]
                    if not src_lines:
                        continue
                    file_chunks = [
                        [ln for ln in ch.splitlines() if ln.strip()]
                        for ch in chunk_lines("\n".join(src_lines), max_chars=polish_chunk_chars)
                    ]
                    c0 = len(polish_all_chunks)
                    polish_all_chunks.extend(file_chunks)
                    for ch_lines in file_chunks:
                        parts = [
                            p
                            for p in (
                                build_chunk_known_slots_block(ch_lines, st["day_slots"]),  # type: ignore[arg-type]
                                build_chunk_glossary_block(
                                    ch_lines,
                                    all_glossary_terms,
                                    core_terms=core_glossary_terms,
                                ),
                            )
                            if p
                        ]
                        polish_all_ctxs.append("\n".join(parts))
                    polish_slices.append((st, c0, len(polish_all_chunks), src_lines))

                if polish_slices and polish_all_chunks:
                    try:
                        logger.info(
                            "[stage3.5-polish] starting %d daily transcript(s), %d chunk(s)",
                            len(polish_slices),
                            len(polish_all_chunks),
                        )
                        polish_resolved, t_polish_group = run_llm_lines_aligned(
                            tokenizer,
                            model,
                            polish_all_chunks,
                            batch_size=active_llm_batch,
                            normalize_numbers=False,
                            require_kannada=True,
                            chunk_contexts=polish_all_ctxs,
                            logger=logger,
                            prompt_header=polish_prompt,
                        )
                        clean_sec += t_polish_group
                        total_polish_chunks = max(1, len(polish_all_chunks))
                        for st, c0, c1, src_lines in polish_slices:
                            try:
                                cand_flat = [ln for ch in polish_resolved[c0:c1] for ln in ch]
                                final_lines: list[str] = []
                                improved = 0
                                for idx_ln, src_ln in enumerate(src_lines):
                                    raw_cand = cand_flat[idx_ln] if idx_ln < len(cand_flat) else src_ln
                                    ok, checked = _is_valid_spelling_polish(src_ln, raw_cand)
                                    checked = apply_kannada_spelling_map(checked, kn_spelling_rules)
                                    if ok and checked != src_ln:
                                        improved += 1
                                    final_lines.append(checked)
                                polished_text = "\n".join(final_lines)
                                Path(st["clean_path"]).write_text(polished_text, encoding="utf-8")
                                st["clean_text"] = polished_text
                                est_sec = t_polish_group * (c1 - c0) / total_polish_chunks
                                logger.info(
                                    "[done-polish] %s | time=%.2fs | lines_improved=%d/%d -> %s",
                                    st["display_src"],
                                    est_sec,
                                    improved,
                                    len(src_lines),
                                    Path(st["clean_path"]).name,
                                )
                            except Exception as exc:
                                logger.warning("[warn-polish] %s: %s", st["display_src"], exc)
                    except Exception as exc:
                        logger.warning("[warn-polish-batch] Group %d: %s", g_start + 1, exc)

            # ---------------------------------------------------------------
            # Stage 4: Refined Kannada -> Romanized (CPU fast path or LLM)
            # Never fall back to raw *_combined_kannada.txt when Stage 3 failed,
            # so dirty `|| ALT:` text is never written to *_combined_romanized.txt.
            # ---------------------------------------------------------------
            if stage4_romanize_mode == "cpu":
                for st in states:
                    if not st["need_rom"]:
                        continue
                    src_for_rom = st["clean_text"] if isinstance(st["clean_text"], str) else None
                    if not (isinstance(src_for_rom, str) and src_for_rom.strip()):
                        logger.warning(
                            "[skip-rom-no-clean] %s: Stage 3 clean Kannada missing; skipping Romanized output",
                            st["display_src"],
                        )
                        continue
                    try:
                        logger.info("[stage4-romanize-cpu] %s", st["display_src"])
                        t0_rom = time.perf_counter()
                        rom_text = romanize_kannada_cpu(
                            _strip_alt_fallback(src_for_rom),
                            extra_overrides=station_roman_overrides,
                        )
                        Path(st["rom_path"]).write_text(rom_text, encoding="utf-8")
                        t_rom_file = time.perf_counter() - t0_rom
                        st["rom_sec"] = t_rom_file
                        rom_done += 1
                        rom_sec += t_rom_file
                        logger.info(
                            "[done-rom] %s | time=%.2fs -> %s",
                            st["display_src"], t_rom_file, Path(st["rom_path"]).name,
                        )
                        logger.debug(
                            "[S4/4 ROM] %d/%d | %s | tot=%s | done=%d/%d pend=%d fail=%d\n-> %s",
                            st["file_idx"], total_llm_files,
                            format_duration(t_rom_file),
                            format_duration(time.perf_counter() - start_ref),
                            rom_done, total_need_rom, total_need_rom - rom_done, failed, st["display_src"],
                        )
                    except Exception as exc:
                        failed += 1
                        logger.exception("[fail-rom-cpu] %s: %s", st["display_src"], exc)
            else:
                rom_all_chunks: list[list[str]] = []
                rom_slices: list[tuple[dict[str, object], int, int]] = []
                for st in states:
                    if not st["need_rom"]:
                        continue
                    src_for_rom = st["clean_text"] if isinstance(st["clean_text"], str) else None
                    if not (isinstance(src_for_rom, str) and src_for_rom.strip()):
                        logger.warning(
                            "[skip-rom-no-clean] %s: Stage 3 clean Kannada missing; skipping Romanized output",
                            st["display_src"],
                        )
                        continue
                    logger.info("[stage4-romanize] %s", st["display_src"])
                    file_chunks = [
                        [ln for ln in chunk.splitlines() if ln.strip()]
                        for chunk in chunk_lines(_strip_alt_fallback(src_for_rom))
                    ]
                    if file_chunks:
                        c0 = len(rom_all_chunks)
                        rom_all_chunks.extend(file_chunks)
                        rom_slices.append((st, c0, len(rom_all_chunks)))

                if rom_all_chunks:
                    try:
                        rom_resolved, t_rom_group = run_llm_lines_aligned(
                            tokenizer,
                            model,
                            rom_all_chunks,
                            batch_size=active_llm_batch,
                            normalize_numbers=False,
                            require_kannada=False,
                            logger=logger,
                            prompt_header=ROMANIZE_PROMPT,
                        )
                        rom_sec += t_rom_group
                        total_rom_chunks = max(1, len(rom_all_chunks))
                        for st, c0, c1 in rom_slices:
                            try:
                                rom_text = "\n".join(ln for ch in rom_resolved[c0:c1] for ln in ch)
                                Path(st["rom_path"]).write_text(rom_text, encoding="utf-8")
                                rom_done += 1
                                est_sec = t_rom_group * (c1 - c0) / total_rom_chunks
                                st["rom_sec"] = est_sec
                                logger.info(
                                    "[done-rom] %s | time=%.2fs -> %s",
                                    st["display_src"], est_sec, Path(st["rom_path"]).name,
                                )
                                logger.debug(
                                    "[S4/4 ROM] %d/%d | %s | tot=%s | done=%d/%d pend=%d fail=%d\n-> %s",
                                    st["file_idx"], total_llm_files,
                                    format_duration(est_sec),
                                    format_duration(time.perf_counter() - start_ref),
                                    rom_done, total_need_rom, total_need_rom - rom_done, failed, st["display_src"],
                                )
                            except Exception as exc:
                                failed += 1
                                logger.exception("[fail-rom-write] %s: %s", st["display_src"], exc)
                    except Exception as exc:
                        failed += len(rom_slices)
                        logger.exception("[fail-rom-batch] Group %d: %s", g_start + 1, exc)

            # Console-only per-file timing breakdown + cumulative stage totals after each group.
            elapsed_now = format_duration(time.perf_counter() - start_ref)
            for st in states:
                f_en = float(st["en_sec"])
                f_cln = float(st["clean_sec"])
                f_rom = float(st["rom_sec"])
                f_tot = f_en + f_cln + f_rom
                if f_tot > 0:
                    logger.debug(
                        "[FILE OK ] %d/%d | file=%s (E=%s C=%s R=%s) | tot=%s\n-> %s",
                        st["file_idx"],
                        total_llm_files,
                        format_duration(f_tot),
                        format_duration(f_en),
                        format_duration(f_cln),
                        format_duration(f_rom),
                        elapsed_now,
                        st["display_src"],
                    )
            last_idx = int(states[-1]["file_idx"])
            logger.debug(
                "[PROGRESS] %d/%d pend=%d | E=%d(%s) C=%d(%s) R=%d(%s) | tot=%s fail=%d",
                last_idx,
                total_llm_files,
                total_llm_files - last_idx,
                en_done, format_duration(en_sec),
                clean_done, format_duration(clean_sec),
                rom_done, format_duration(rom_sec),
                elapsed_now,
                failed,
            )
    except Exception as exc:
        logger.exception("[fail-llm-load] Could not load %s: %s", llm_model_id, exc)
        failed += len(work_items)
    finally:
        free_gpu_memory(model, tokenizer)
        logger.debug("Freed GPU memory after Stages 2-4 LLM.")

    # Auto-update glossary.json on Google Drive if Stage 3 produced new refined transcripts.
    if update_glossary_on_run and newly_refined_texts:
        update_glossary_json(
            glossary_path=resolved_glossary_path,
            refined_texts=newly_refined_texts,
            word_counts=glossary_counts,
            manual_words=glossary_manual,
            stopwords=glossary_stopwords,
            prev_files_scanned=glossary_files_scanned,
            min_frequency=glossary_min_frequency,
            top_n=glossary_top_n,
            logger=logger,
        )

    return {
        "en_done": en_done, "en_skip": skip_en,
        "clean_done": clean_done, "clean_skip": skip_clean,
        "rom_done": rom_done, "rom_skip": skip_rom,
        "failed": failed, "load_sec": load_sec, "en_sec": en_sec, "clean_sec": clean_sec, "rom_sec": rom_sec,
    }


# ---------------------------------------------------------------------------
# Main 4-Stage Pipeline Runner
# ---------------------------------------------------------------------------


def run_4stage_pipeline_t4(
    audio_dir: Path = AUDIO_DIR,
    asr_model_id: str = ASR_MODEL_ID,
    llm_model_id: str = LLM_MODEL_ID,
    delete_wav_on_success: bool = DELETE_WAV_ON_SUCCESS,
    glossary_path: Path | None = None,
    station_config_path: Path | None = None,
    glossary_min_frequency: int = GLOSSARY_MIN_FREQUENCY,
    glossary_top_n: int | None = GLOSSARY_TOP_N,
    update_glossary_on_run: bool = UPDATE_GLOSSARY_ON_RUN,
    run_stage4_romanize: bool = RUN_STAGE4_ROMANIZE,
    stage4_romanize_mode: str = STAGE4_ROMANIZE_MODE,
    run_stage35_spelling_polish: bool = True,
    llm_backend: str = LLM_BACKEND,
    file_group_size: int | None = None,
    llm_batch_size: int | None = None,
    only_dates: set[str] | None = None,
) -> None:
    """Run all 4 stages recursively across `audio_dir` (auto-tuned for A100 / L4 / T4)."""
    if not audio_dir.is_dir():
        parent = audio_dir.parent
        hint = ""
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir() if p.is_dir())
            hint = f" Available folders in {parent}: {siblings}"
        raise FileNotFoundError(f"Audio directory not found: {audio_dir}.{hint}")

    pipeline_start_ts = time.perf_counter()
    logger = configure_logger(audio_dir / LOG_FILENAME)
    logger.info("=" * 80)
    logger.info("Starting 4-stage Kannada FM pipeline in: %s", audio_dir)

    # Fail fast before loading Whisper or LLM if HF_TOKEN is missing.
    if not get_hf_token():
        msg = (
            "HF_TOKEN is not available. Add HF_TOKEN in Google Colab Secrets "
            "(or set the HF_TOKEN environment variable) before running the pipeline."
        )
        logger.error(msg)
        raise RuntimeError(msg)

    # Fail fast before loading Whisper or Gemma if glossary.json is missing or invalid.
    resolved_glossary_path = glossary_path if glossary_path is not None else (audio_dir / GLOSSARY_FILENAME)
    load_glossary_from_json(resolved_glossary_path, top_n=glossary_top_n, logger=logger)

    # Auto-detect GPU tier (A100 -> native bf16; L4 -> vLLM FP8 w/ 4-bit fallback; T4 -> 4-bit).
    gpu_profile = detect_gpu_profile(llm_model_id)
    logger.info(
        "GPU profile: %s (%.1f GB, %s) | model=%s (vllm_quant=%s, 4bit=%s) | asr_batch=%d asr_group=%d llm_batch=%d file_group=%d",
        gpu_profile["gpu_name"],
        float(gpu_profile["vram_gb"]),
        gpu_profile["vllm_dtype"],
        gpu_profile["model_id"],
        gpu_profile.get("vllm_quantization") or "none",
        gpu_profile["use_4bit"],
        int(gpu_profile["asr_batch_size"]),
        int(gpu_profile["asr_file_group_size"]),
        llm_batch_size if llm_batch_size is not None else int(gpu_profile["llm_batch_size"]),
        file_group_size if file_group_size is not None else int(gpu_profile["file_group_size"]),
    )

    s1 = run_stage1_asr(
        audio_dir=audio_dir,
        logger=logger,
        asr_model_id=asr_model_id,
        delete_wav_on_success=delete_wav_on_success,
        pipeline_start_ts=pipeline_start_ts,
        asr_batch_size=int(gpu_profile["asr_batch_size"]),
        asr_file_group_size=int(gpu_profile["asr_file_group_size"]),
    )
    s234 = run_stages_2_3_4_llm(
        audio_dir=audio_dir,
        logger=logger,
        llm_model_id=llm_model_id,
        glossary_path=glossary_path,
        station_config_path=station_config_path,
        glossary_min_frequency=glossary_min_frequency,
        glossary_top_n=glossary_top_n,
        update_glossary_on_run=update_glossary_on_run,
        run_stage4_romanize=run_stage4_romanize,
        stage4_romanize_mode=stage4_romanize_mode,
        run_stage35_spelling_polish=run_stage35_spelling_polish,
        llm_backend=llm_backend,
        file_group_size=file_group_size,
        llm_batch_size=llm_batch_size,
        gpu_profile=gpu_profile,
        pipeline_start_ts=pipeline_start_ts,
        only_dates=only_dates,
    )

    any_work = (
        s1["done"] > 0
        or s234["en_done"] > 0
        or s234["clean_done"] > 0
        or s234["rom_done"] > 0
    )
    if any_work:
        total_conv = (
            float(s1["conv_sec"])
            + float(s234["en_sec"])
            + float(s234["clean_sec"])
            + float(s234["rom_sec"])
        )
        total_load = float(s1["load_sec"]) + float(s234["load_sec"])
        logger.info(
            "FINAL SUMMARY | ASR(done=%d, skip=%d, fail=%d, del=%d, time=%.2fs) | "
            "En(done=%d, skip=%d, time=%.2fs) | Clean(done=%d, skip=%d, time=%.2fs) | "
            "Rom(done=%d, skip=%d, time=%.2fs) | LLM_fail=%d | load=%.2fs | total_conversion=%.2fs",
            s1["done"], s1["skipped"], s1["failed"], s1["deleted"], s1["conv_sec"],
            s234["en_done"], s234["en_skip"], s234["en_sec"],
            s234["clean_done"], s234["clean_skip"], s234["clean_sec"],
            s234["rom_done"], s234["rom_skip"], s234["rom_sec"],
            s234["failed"], total_load, total_conv,
        )
    else:
        logger.info(
            "FINAL SUMMARY | All files skipped (asr_skip=%d, en_skip=%d, clean_skip=%d, rom_skip=%d)",
            s1["skipped"], s234["en_skip"], s234["clean_skip"], s234["rom_skip"],
        )


run_daily_merged_pipeline = run_4stage_pipeline_t4


if __name__ == "__main__":
    import argparse

    cli_parser = argparse.ArgumentParser(
        description="Run the 4-stage Daily-Merged Kannada FM schedule pipeline (Drive or local /content/work)."
    )
    cli_parser.add_argument(
        "--audio-dir",
        type=Path,
        default=Path(os.environ.get("TARANGA_AUDIO_DIR", str(AUDIO_DIR))),
        help="Root directory containing <station>/*.wav and/or .txt files (default: TARANGA_AUDIO_DIR or AUDIO_DIR).",
    )
    cli_parser.add_argument(
        "--glossary",
        type=Path,
        default=None,
        help="Optional explicit path to glossary.json (default: <audio-dir>/glossary.json).",
    )
    cli_parser.add_argument(
        "--station-config",
        type=Path,
        default=None,
        help="Optional explicit path to station_config.json (default: <audio-dir>/station_config.json).",
    )
    cli_parser.add_argument(
        "--no-drive",
        action="store_true",
        help="Skip Google Drive mount even if running inside Colab (always skipped when audio-dir is not under /content/drive).",
    )
    cli_parser.add_argument(
        "--no-delete-wav",
        action="store_true",
        help="Keep .wav files on disk after Stage 1 ASR instead of deleting them.",
    )
    cli_parser.add_argument(
        "--only-dates",
        default=None,
        help="Optional comma-separated DDMMYY list restricting Stage 1.5/2/3/4 output dates.",
    )
    cli_parser.add_argument(
        "--file-group-size",
        type=int,
        default=None,
        help="Number of daily transcript files processed through Stages 2-4 before checkpointing outputs.",
    )
    cli_parser.add_argument(
        "--no-spelling-polish",
        action="store_true",
        help="Skip Stage 3.5 focused Kannada spelling/spacing polish pass.",
    )
    cli_args = cli_parser.parse_args()

    resolved_audio_dir = cli_args.audio_dir
    needs_drive = (not cli_args.no_drive) and str(resolved_audio_dir).startswith("/content/drive")
    if needs_drive:
        from google.colab import drive

        if not Path("/content/drive/MyDrive").exists():
            drive.mount("/content/drive")

    parsed_only_dates: set[str] | None = None
    if cli_args.only_dates:
        parsed_only_dates = {
            tok.strip() for tok in str(cli_args.only_dates).split(",") if tok.strip()
        } or None

    run_4stage_pipeline_t4(
        audio_dir=resolved_audio_dir,
        glossary_path=cli_args.glossary,
        station_config_path=cli_args.station_config,
        delete_wav_on_success=not cli_args.no_delete_wav,
        run_stage35_spelling_polish=not cli_args.no_spelling_polish,
        file_group_size=cli_args.file_group_size,
        only_dates=parsed_only_dates,
    )
