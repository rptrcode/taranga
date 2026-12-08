"""End-to-end 4-stage Colab T4 pipeline for Kannada FM radio schedules.

Stages (run recursively across `AUDIO_DIR` and all nested subdirectories):
1. Stage 1 — WAV -> Raw Kannada (`<stem>_<ASR_LABEL>_kannada.txt`)
   - Silero VAD pause-based segmentation (caches integer sample offsets for low RAM).
   - Batched fp16 Whisper inference (`ARTPARK-IISc/whisper-medium-vaani-kannada`).
   - Deletes each `.wav` immediately after its `.txt` is written & verified (`DELETE_WAV_ON_SUCCESS`).
   - Frees GPU VRAM completely before loading the LLM.
2. Stage 2 — Raw Kannada -> English (`<stem>_english.txt`)
   - Loads `google/gemma-2-9b-it` once in 4-bit NF4 (~6.5 GB VRAM on T4).
   - Runs English translation FIRST because LLMs resolve noisy Kannada context most
     accurately when mapping into English (outputs 4-digit schedule times like 0635, 1830).
3. Stage 3 — Dual-Input Refinement: Raw Kannada + English -> Refined Kannada (`<stem>_clean_kannada.txt`)
   - Feeds BOTH raw Kannada and the accurate English translation (plus an AIR Kannada
     radio glossary) into Gemma-2 so ASR typos are fixed while preserving authentic
     Kannada show titles (e.g. 'ವನಿತಾ ವಿಹಾರ', 'ಸವಿ ನೆನಪು', 'ಸಾಧಕರ ಸೋಪಾನ').
   - Runs a deterministic 24-hour time normalizer (`ಏಳು ಗಂಟೆ ನಲವತ್ತೈದು` -> `0745` / `1945`).
4. Stage 4 — Refined Kannada -> Romanized English Letters (`<stem>_romanized.txt`)
   - Transliterates refined Kannada into plain ASCII English letters without diacritics
     (e.g. 'ನಮಸ್ಕಾರ' -> 'namaskara', 'ಸಂಗೀತ' -> 'sangeetha', 'ಡಾಕ್ಟರ್' -> 'doctor').

Fault Isolation, Skip & Logging Behavior:
- Any stage whose output `.txt` already exists is skipped without logging conversion timing.
- Every stage is fault-isolated: if Stage 1 fails or is already done, Stages 2-4 still run;
  if Stage 2 fails on a file, Stage 3 falls back to raw-only Kannada cleanup; if Stage 3
  fails, Stage 4 falls back to raw Kannada.
- `INFO+` progress & per-file/total conversion timings are saved to `AUDIO_DIR / LOG_FILENAME`.
- `DEBUG+INFO` logs are printed to the Colab console; transcripts/translations are never printed.

Prerequisites in Colab (T4 GPU):
    !pip install -q torch torchaudio transformers librosa soundfile accelerate bitsandbytes
    # Accept license at https://huggingface.co/google/gemma-2-9b-it and add Colab Secret "HF_TOKEN"
"""

from collections import Counter
from datetime import datetime, timedelta, timezone
import gc
import json
import logging
import os

# Reduce PyTorch CUDA memory fragmentation on 16 GB T4 GPUs (must be set before importing torch).
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
from pathlib import Path
import re
import sys
import textwrap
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
from transformers import (
    AutoModelForCausalLM,
    AutoTokenizer,
    BitsAndBytesConfig,
    WhisperForConditionalGeneration,
    WhisperProcessor,
)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Stage 1 (ASR) model settings
ASR_LABEL = "vaani_medium"
ASR_MODEL_ID = "ARTPARK-IISc/whisper-medium-vaani-kannada"

# Stage 2, 3 & 4 LLM settings
# "auto" selects the fastest model for the detected GPU:
#   - A100 / >=38 GB VRAM: native bfloat16 "google/gemma-2-9b-it" (no 4-bit overhead, vLLM CUDA graphs)
#   - L4 / T4 (<38 GB VRAM): pre-quantized 4-bit "unsloth/gemma-2-9b-it-bnb-4bit" (~6 GB download)
# Or set explicitly to e.g. "google/gemma-2-9b-it", "google/gemma-3-12b-it", "Qwen/Qwen2.5-7B-Instruct".
LLM_MODEL_ID = "auto"

# Root Google Drive directory containing .wav / .txt files (scanned recursively).
AUDIO_DIR = Path("/content/drive/MyDrive/kannada_audio/fm_schedules/")
LOG_FILENAME = "pipeline_4stage_timing.txt"
CONSOLE_MAX_WIDTH = 100       # Maximum character width per line on the Colab console

# Dynamic glossary & station bulletin config JSONs (upload both to AUDIO_DIR on Google Drive)
GLOSSARY_FILENAME = "glossary.json"           # Required: Kannada glossary, manual_words & stopwords
STATION_CONFIG_FILENAME = "station_config.json"  # Optional: per-station bulletin periods & repeat rules
GLOSSARY_MIN_FREQUENCY = 50           # Minimum cumulative word occurrences required for glossary
GLOSSARY_TOP_N = 100                  # Optional max cap on glossary terms injected into Stage 3
GLOSSARY_MIN_LENGTH = 3               # Minimum Kannada character length when counting new words
UPDATE_GLOSSARY_ON_RUN = True         # Update glossary.json on Drive with newly refined transcripts

# Stage 1 (VAD + Whisper) parameters
SAMPLE_RATE = 16000
MIN_PAUSE_SEC = 0.5           # Minimum silence gap to split speech into a new line
MAX_SEGMENT_SEC = 28.0        # Safety cap for long continuous speech within Whisper's 30s window
MIN_SEGMENT_SEC = 0.4         # Ignore ultra-short VAD blips that rarely contain valid speech
ASR_BATCH_SIZE = 8            # Base T4 batch size (auto-scales to 16 on L4, 32 on A100)
FULL_STOP = "."               # Sentence terminator appended to each line (or "।" for danda)
DELETE_WAV_ON_SUCCESS = True  # Delete source .wav once its raw Kannada .txt is written & verified

# Stage 2, 3 & 4 (LLM) parameters
LLM_BACKEND = "auto"          # "auto" (uses vLLM if installed, else transformers), "vllm", or "transformers"
VLLM_GPU_MEM_UTIL = 0.92      # Fraction of GPU VRAM reserved for vLLM KV cache + weights
VLLM_MAX_MODEL_LEN = 4096     # Max context length for vLLM (keeps KV cache compact)
LLM_BATCH_SIZE = 6            # Base T4 batch size (auto-scales: L4=20, A100-40G=32, A100-80G=48)
LLM_FILE_GROUP_SIZE = 6       # Base T4 files/group (auto-scales: L4=12, A100-40G=16, A100-80G=24)
RUN_STAGE4_ROMANIZE = True    # Set False to skip Stage 4 Romanized output completely
STAGE4_ROMANIZE_MODE = "cpu"  # "cpu" (instant phonetic + loanword map, <0.05s/file) or "llm"
MAX_CHUNK_CHARS = 1400        # Max characters per LLM chunk (fewer repeated prompt+glossary headers)
MAX_NEW_TOKENS = 1280         # Hard upper cap on generated tokens per chunk (dynamic cap used per batch)
KANNADA_DIGITS = str.maketrans("೦೧೨೩೪೫೬೭೮೯", "0123456789")

# Stage 2 prompt: Raw Kannada -> accurate English (runs first to anchor meaning).
TRANSLATE_EN_PROMPT = """You are a precise Kannada-to-English translator for Akashvani (All India Radio) Kannada radio broadcasts.
The input inside <kannada_text> has numbered lines ([L1], [L2], ...) from speech-to-text (Whisper ASR) and may include pre-bulletin stories, ads, greetings, or schedule announcements with minor ASR spelling typos (e.g. 'ಆಕರ್ಷವಾಣಿ' = 'Akashvani', 'ಚಿತ್ರಿಗೇತಗಳು' = 'film songs', 'ರಂಶಕ್ಕೆ' = 'minutes').
Translate EVERY numbered line into clear, natural English.
STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, or add lines.
2. NEVER refuse or add commentary, even if a line is a story, ad, or noisy ASR fragment.
3. Preserve all program names, artist/speaker names, places, and schedule details.
4. NUMBER / TIME FORMAT RULE: Write times and schedule numbers as plain 4-digit numbers with NO colon (for example: 0635, 1030, 1130, 1830). Do not use colons like 11:30.
5. Output ONLY the numbered English lines ([L1] ...)."""


# Dynamic prompt builders so Stage 3 reads all Kannada glossary terms from Drive glossary.json
# (zero hardcoded Kannada word lists in this script).
def build_refine_dual_prompt(glossary_str: str) -> str:
    """Build Stage 3 dual-input refinement prompt embedding the Drive glossary (if present)."""
    glossary_block = (
        f"\nCommon Akashvani Kannada spellings to prefer when applicable:\n{glossary_str}\n"
        if glossary_str.strip()
        else ""
    )
    return f"""You are an expert Kannada proofreader refining an Akashvani (All India Radio) Kannada broadcast transcript.
You are given BOTH numbered inputs ([L1], [L2], ...):
- <raw_kannada>: the original Whisper speech-to-text Kannada (may contain pre-bulletin stories, ads, greetings, or schedule lines with ASR spelling typos)
- <english_reference>: an English translation of the same numbered lines (use ONLY to disambiguate garbled ASR typos)
{glossary_block}
STRICT RULES:
1. Preserve EVERY [L1], [L2], ... tag on its own line in exact 1-to-1 order. Do NOT merge, split, skip, duplicate, or add lines.
2. Fix ONLY obvious Whisper ASR spelling and spacing errors in Kannada (e.g. 'ಆಕರ್ಷವಾಣಿ' -> 'ಆಕಾಶವಾಣಿ', 'ಚಿತ್ರಿಗೇತಗಳು' -> 'ಚಿತ್ರಗೀತೆಗಳು', 'ಪ್ರಾರ್ಶಿತ' -> 'ಪ್ರಾಯೋಜಿತ', 'ರಂಶಕ್ಕೆ'/'ನಮಷೆಗೆ' -> 'ನಿಮಿಷಕ್ಕೆ', 'ಹೃದಿಯ' -> 'ಹೃದಯ').
3. NEVER replace a valid Kannada word with an English loanword from <english_reference> (e.g. keep 'ಪ್ರತಿಭಾವಂತ', do NOT turn it into 'ತಾಲೆಂಟೆಡ್').
4. NEVER paraphrase, rewrite meaning, or add quotation marks. Preserve authentic Kannada show titles, person names, places, and spoken times from <raw_kannada>.
5. NEVER refuse or reply in English, even if a line is a story, advertisement, greeting, or noisy fragment — always output cleaned Kannada.
6. Output ONLY the numbered refined Kannada lines ([L1] ...)."""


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
2. Fix ONLY obvious speech-to-text spelling and spacing errors in Kannada.
3. NEVER paraphrase, add quotation marks, refuse, or reply in English — even for stories, ads, or noisy fragments.
4. Output ONLY the numbered corrected Kannada lines ([L1] ...)."""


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
) -> dict[str, object]:
    """Load optional per-station bulletin config from `station_config.json` on Google Drive.

    Maps each station folder (e.g. `AIR_Mysuru`, `AIR_Dharwad`) and bulletin time (`0600`,
    `1230`, `1800`) to its covered periods (`morning`, `afternoon`, `evening`, `next_day_morning`),
    `includes_next_day`, and `has_repeat_broadcasts` flags. If the file is absent, returns an
    empty config so filename-based defaults continue to work seamlessly.
    """
    if config_path is None or not config_path.is_file():
        logger.info(
            "No station_config.json found at %s; using filename-based bulletin defaults.",
            config_path,
        )
        return {"defaults": {}, "stations": {}}

    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except Exception as exc:
        msg = f"Failed to parse station_config.json at {config_path}: {exc}"
        logger.error(msg)
        raise ValueError(msg) from exc

    if not isinstance(data, dict):
        msg = f"Invalid station_config.json at {config_path}: expected a JSON object."
        logger.error(msg)
        raise ValueError(msg)

    stations = data.get("stations", {})
    if not isinstance(stations, dict):
        stations = {}
    logger.info(
        "Loaded station_config.json (%d station(s)) from %s",
        len(stations),
        config_path,
    )
    return data


def resolve_bulletin_info(
    file_path: Path,
    audio_dir: Path,
    station_config: dict[str, object] | None,
) -> dict[str, object] | None:
    """Resolve station + bulletin metadata for `file_path` using `station_config.json`.

    Matches the station folder name case-insensitively against `station_config["stations"]`
    and picks the nearest configured bulletin key within `tolerance_minutes` (default 20 min)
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

    defaults = station_config.get("defaults", {})
    if not isinstance(defaults, dict):
        defaults = {}
    tolerance_min = int(defaults.get("tolerance_minutes", 20))

    fn_match = FILENAME_BROADCAST_RE.search(file_path.name)
    file_hhmm = f"{fn_match.group(1)}{fn_match.group(2)}" if fn_match else ""
    file_mins = (int(fn_match.group(1)) * 60 + int(fn_match.group(2))) if fn_match else None

    bulletins = matched_station_cfg.get("bulletins", {})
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


def romanize_kannada_cpu(text: str) -> str:
    """Fast, deterministic CPU transliteration of Kannada text into plain ASCII Kanglish.

    Preserves exact line-by-line structure, 4-digit 24h times, and punctuation in <0.05s/file.
    """
    import unicodedata

    text = unicodedata.normalize("NFC", text).translate(KANNADA_DIGITS)
    out_lines: list[str] = []
    for line in text.splitlines():
        rom = _KN_WORD_TOKEN_RE.sub(lambda m: _romanize_kannada_word(m.group(0)), line)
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
    """Resolve HF_TOKEN from environment variables or Colab Secrets (required for gated Gemma)."""
    token = os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_HUB_TOKEN")
    if token:
        return token
    try:
        from google.colab import userdata

        return userdata.get("HF_TOKEN")
    except Exception:
        return None


# ---------------------------------------------------------------------------
# Stage 1: Recursive WAV -> Raw Kannada Transcript (Silero VAD + Whisper)
# ---------------------------------------------------------------------------


def build_raw_kannada_path(wav_path: Path, label: str = ASR_LABEL) -> Path:
    """Build the Stage 1 raw Kannada transcript path alongside the source WAV."""
    return wav_path.with_name(f"{wav_path.stem}_{label}_kannada.txt")


def load_silero_vad() -> tuple[torch.nn.Module, Callable]:
    """Load Silero VAD once per run to detect speech pauses."""
    vad_model, utils = torch.hub.load(
        repo_or_dir="snakers4/silero-vad",
        model="silero_vad",
        force_reload=False,
        onnx=False,
        trust_repo=True,
    )
    return vad_model, utils[0]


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
) -> tuple[WhisperProcessor, WhisperForConditionalGeneration, float]:
    """Load the Whisper model onto T4 GPU in fp16 and measure GPU load time."""
    assert torch.cuda.is_available(), "Select a GPU (T4) runtime in Colab first."
    device = "cuda"
    dtype = torch.float16

    torch.cuda.synchronize()
    load_start = time.perf_counter()

    processor = WhisperProcessor.from_pretrained(model_id)
    model = WhisperForConditionalGeneration.from_pretrained(model_id, torch_dtype=dtype).to(device)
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


def transcribe_segments_batched(
    segments: list[np.ndarray],
    processor: WhisperProcessor,
    model: WhisperForConditionalGeneration,
    fullstop: str = FULL_STOP,
    batch_size: int = ASR_BATCH_SIZE,
) -> tuple[str, int, float]:
    """Transcribe pre-segmented audio in GPU batches and return (text, line_count, seconds)."""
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
            # no_speech_threshold=None prevents a transformers fallback UnboundLocalError.
            pred_ids = model.generate(
                input_features,
                condition_on_prev_tokens=False,
                no_speech_threshold=None,
            )

        for raw_text in processor.batch_decode(pred_ids, skip_special_tokens=True):
            line = format_line_with_fullstop(raw_text, fullstop=fullstop)
            if line:
                lines.append(line)

    torch.cuda.synchronize()
    return "\n".join(lines), len(lines), time.perf_counter() - infer_start


def run_stage1_asr(
    audio_dir: Path,
    logger: logging.Logger,
    asr_model_id: str = ASR_MODEL_ID,
    asr_label: str = ASR_LABEL,
    delete_wav_on_success: bool = DELETE_WAV_ON_SUCCESS,
    pipeline_start_ts: float | None = None,
    asr_batch_size: int = ASR_BATCH_SIZE,
) -> dict[str, float | int]:
    """Stage 1: Recursively convert all pending .wav files to pause-separated Kannada .txt."""
    start_ref = pipeline_start_ts if pipeline_start_ts is not None else time.perf_counter()
    logger.info("--- Stage 1: WAV -> Raw Kannada ASR (%s, batch=%d) ---", asr_model_id, asr_batch_size)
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

    # Load Silero VAD once; isolate VAD errors so Stage 2-4 still run on existing .txt files.
    logger.debug("Loading Silero VAD for %d pending .wav file(s)...", len(pending_wavs))
    try:
        vad_model, get_speech_timestamps = load_silero_vad()
    except Exception as exc:
        logger.exception("[fail-vad-load] Could not load Silero VAD: %s", exc)
        return {"done": 0, "skipped": skipped, "failed": len(pending_wavs), "deleted": 0, "load_sec": 0.0, "conv_sec": 0.0}

    ranges_by_wav: dict[Path, list[tuple[int, int]]] = {}
    valid_pending: list[Path] = []
    failed = 0

    for wav_path in pending_wavs:
        rel_wav = format_rel_path(wav_path, audio_dir)
        seg_start = time.perf_counter()
        try:
            audio, _ = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
            audio = np.asarray(audio, dtype=np.float32)
            ranges = get_pause_separated_ranges(audio, vad_model, get_speech_timestamps)
            ranges_by_wav[wav_path] = ranges
            valid_pending.append(wav_path)
            logger.debug(
                "VAD %s (%.1fs) -> %d segments in %.2fs",
                rel_wav,
                len(audio) / SAMPLE_RATE,
                len(ranges),
                time.perf_counter() - seg_start,
            )
            del audio
        except Exception as exc:
            failed += 1
            logger.exception("[fail-vad] %s: %s", rel_wav, exc)

    del vad_model
    gc.collect()

    if not valid_pending:
        return {"done": 0, "skipped": skipped, "failed": failed, "deleted": 0, "load_sec": 0.0, "conv_sec": 0.0}

    done = 0
    deleted = 0
    load_sec = 0.0
    conv_sec = 0.0
    processor = None
    model = None

    try:
        logger.info("Loading ASR model %s for %d pending file(s)...", asr_model_id, len(valid_pending))
        processor, model, load_sec = load_whisper_model_t4(asr_model_id)
        logger.info("Loaded ASR model in %.2fs", load_sec)

        total_asr = len(valid_pending)
        for idx, wav_path in enumerate(valid_pending, 1):
            rel_wav = format_rel_path(wav_path, audio_dir)
            out_path = build_raw_kannada_path(wav_path, asr_label)
            segment_ranges = ranges_by_wav[wav_path]
            logger.info("[asr] (%d/%d) %s | segments=%d", idx, total_asr, rel_wav, len(segment_ranges))

            file_sec = 0.0
            try:
                audio, _ = librosa.load(wav_path, sr=SAMPLE_RATE, mono=True)
                audio = np.asarray(audio, dtype=np.float32)
                segments = [audio[s:e] for s, e in segment_ranges]

                transcript_text, line_count, file_sec = transcribe_segments_batched(
                    segments, processor, model, batch_size=asr_batch_size
                )
                del audio, segments

                out_path.write_text(transcript_text, encoding="utf-8")
                done += 1
                conv_sec += file_sec
                logger.info("[done-asr] %s | lines=%d | time=%.2fs -> %s", rel_wav, line_count, file_sec, out_path.name)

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
                idx,
                total_asr,
                format_duration(file_sec),
                format_duration(time.perf_counter() - start_ref),
                done,
                total_asr,
                total_asr - idx,
                failed,
                rel_wav,
            )
    except Exception as exc:
        logger.exception("[fail-asr-load] Could not load %s: %s", asr_model_id, exc)
        failed += len(valid_pending) - done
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
    "ನಾಲ್ಕು": 4, "ನಾಲ್ಕ": 4, "ನಾಲ್ಕಕ್ಕೆ": 4, "ನಾಲ್ಕೂ": 4, "4": 4,
    "ಐದು": 5, "ಐದ": 5, "ಐದಕ್ಕೆ": 5, "ಐದೂ": 5, "ಐತು": 5, "5": 5,
    "ಆರು": 6, "ಆರ": 6, "ಆರಕ್ಕೆ": 6, "ಆರೂ": 6, "ಅರು": 6, "ಅರ": 6, "ಅರವತ್ತು": 6, "ಆರ್ವೆ": 6, "ಸಂಜಾರು": 6, "6": 6,
    "ಏಳು": 7, "ಏಳ್": 7, "ಏಳ": 7, "ಏಳಕ್ಕೆ": 7, "ಏಳೂ": 7, "ಏಳುಗಡೆ": 7, "ಎಳು": 7, "ಎಳ": 7, "ಇಳು": 7, "ಎಪ್ಪತ್ತು": 7, "7": 7,
    "ಎಂಟು": 8, "ಎಂಟ": 8, "ಎಂಟಕ್ಕೆ": 8, "ಎಂಟೂ": 8, "8": 8,
    "ಒಂಬತ್ತು": 9, "ಒಂಬತ್ತ": 9, "ಒಂಬತ್ತಕ್ಕೆ": 9, "ಒಂಬತ್ತೂ": 9, "ಒಂಬತ್ತಿ": 9,
    "ಒಂಭತ್ತು": 9, "ಒಂಭತ್ತ": 9, "ಒಂಭತ್ತಕ್ಕೆ": 9, "ಒಂಬಹತ್ತು": 9, "9": 9,
    "ಹತ್ತು": 10, "ಹತ್ತ": 10, "ಹತ್ತಕ್ಕೆ": 10, "ಹತ್ತೂ": 10, "10": 10,
    "ಹನ್ನೊಂದು": 11, "ಹನ್ನೊಂದ": 11, "ಹನ್ನೊಂದಕ್ಕೆ": 11, "11": 11,
    "ಹನ್ನೆರಡು": 12, "ಹನ್ನೆರಡ": 12, "ಹನ್ನೆರಡಕ್ಕೆ": 12, "12": 12,
}

# Standard minute tokens (5-minute increments + common AIR ASR variants).
KN_MINUTE_TOKENS: dict[str, int] = {
    "ಐದು": 5, "ಐದ": 5, "ಐತು": 5, "ಆಯಿತು": 5, "ಇದು": 5, "ಮತ್ತೈದು": 5, "ಇದ್ರೂ": 5, "ಗಂಟೈದು": 5, "5": 5, "05": 5,
    "ಹತ್ತು": 10, "ಹತ್ತ": 10, "ಹತಕ್ಕೆ": 10, "ಹಾತು": 10, "10": 10,
    "ಹದಿನೈದು": 15, "ಹದಿನೈದಕ್ಕೆ": 15, "ಹದ್ನೈದು": 15, "ಹತ್ತು ಎದು": 15, "ಹತ್ತೈದು": 15, "15": 15,
    "ಇಪ್ಪತ್ತು": 20, "ಇಪ್ಪತ್ತ": 20, "ಇಪ್ಪತ್ತಕ್ಕೆ": 20, "20": 20,
    "ಇಪ್ಪತ್ತೈದು": 25, "ಇಪ್ಪತ್ತೈದಕ್ಕೆ": 25, "ಇಪ್ಪತ್ತು ಐದು": 25, "25": 25,
    "ಮೂವತ್ತು": 30, "ಮೂವತ್ತ್": 30, "ಮೂವತ್ತ": 30, "ಮೂವತ್ತಕ್ಕೆ": 30, "ಮೂವತು": 30, "ಮೂವತ್ಕೆ": 30,
    "ಮುವತ್ತು": 30, "ಮುವತ್ತ": 30, "ಮುವತ್ತ್": 30, "ಮುವತ್": 30, "ಮುವತ್ತಕ್ಕೆ": 30, "ಮಾವತಕ್ಕೆ": 30, "ಮೋತಕ್ಕೆ": 30, "30": 30,
    "ಮೂವತ್ತೊಂದು": 31, "ಮೂವತ್ತೆಂದು": 31, "31": 31,
    "ಮೂವತ್ತೈದು": 35, "ಮುವತ್ತೈದು": 35, "ಮೂವತ್ತು ಐದು": 35, "ಮುವತ್ತು ಐದು": 35,
    "ಮೂವತ್ತ್’ಐದು": 35, "ಮೂವತ್ತ್ ಐದು": 35, "ಮುವತ್ತ್ ಐದು": 35, "ಮೂವತ್ತೈದಕ್ಕೆ": 35, "ಮೂವತ್ತೈ": 35, "ಮೌತೈದಕ್ಕೆ": 35, "35": 35,
    "39": 39,
    "ನಲವತ್ತು": 40, "ನಲವತ್ತ": 40, "ನಲವತ್ತಕ್ಕೆ": 40, "ನಲ್ವತ್ತು": 40, "ನಲ್ವತ್ತ": 40, "ನಲ್ವತ್ತಕ್ಕೆ": 40, "ನೆಲವತ್ತು": 40, "40": 40,
    "ನಲವತ್ತೈದು": 45, "ನಲವತ್ತೈದಕ್ಕೆ": 45, "ನಲವತ್ತೈ": 45, "ನಲವತ್ತು ಐದು": 45, "ನಲ್ವತ್ತೈದು": 45, "ನಲ್ವತ್ತೈದಕ್ಕೆ": 45,
    "ನೆಲವತ್ತೈದು": 45, "ನೆಲವತ್ತೈದಕ್ಕೆ": 45, "ನೆಲ್ವತ್ತೈದು": 45, "ನವತ್ತೈದು": 45, "ನನವತ್ತೈದು": 45, "ರೆಲ್ಲವತ್ತೈದು": 45, "45": 45,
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
    "ಆರ್ವೆಐವತ್ತಕ್ಕೆ": (6, 50),
    "ಆರ್ವೈವತ್ತು": (6, 50),
    "ಮುರುಮೋತಕ್ಕೆ": (3, 30),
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
    "ಹಾಗೂ", "ಹಾಗು", "ಮತ್ತು", "ಮತ್ತೆ", "ಮರು ಪ್ರಸಾರ", "ಮರುಪ್ರಸಾರ", "ಮಲು ಪ್ರಸಾರ", "ಮಲುಪ್ರಸಾರ"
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
KN_CLOCK_BEFORE_CUES: tuple[str, ...] = ("ಸಮಯ",)
KN_CLOCK_AFTER_CUES: tuple[str, ...] = (
    "ಆಗುತ್ತಲಿದೆ", "ಆಗುತ್ತಿದೆ", "ಆಗಲಿದೆ", "ನಿಮಿಷವಾಗುತ್ತಲಿದೆ", "ನಿಮಿಷಗಳಾಗಲಿವೆ", "ನಿಮಿಷಕಳಾಗಲಿದೆ"
)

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

    # Includes standard 'ಗಂಟೆ/ಗಂಟೆಗೆ/ಗಂಟೆಯಿಂದ' plus Whisper doubled-consonant variants ('ಬಟ್ಟೆ', 'ಕಟ್ಟಿಗೆ', 'ಕಟ್ಟೆ', 'ಗಟ್ಟೆ', 'ಘಟಗೆ', 'ಗುಂಟೆ', 'ಗೂಂಟೆ').
    hour_marker = r"(?:[ಗಘಬಕ][ುೂ]?ಂ?(?:ಟ್)?ಟ(?:ೆಗಳಾಗಿ|ೆಗಳು|ೆಯಿಂದ|ೆಯವರೆಗೆ|ೆಗೆ|ೆ|ು|ಾ|ಿಗೆ)?|ಘಟಗೆ|ಕ್ಕೆ)"
    min_marker = (
        r"(?:(?:ನಿಮಿಷ|ನಿಮಷ್ಯ|ನಿಮಷ|ನಮಿಷ|ನಮಶ|ನಮಷ್ಯ|ನಮಷಾ|ನುಮಿಷ|ನುಮಷೆ|ನಿಮಷೆ|ನಮಷೆ|ತೀರಿಮಿಷ|ಮೂಮಷೆ|ಮೂಮಷ|ಮುಷು|ಮುಷೆ|ಮುಷ|ರೂಮಿಷ|ಮೂಮಿಷ|"
        r"ತುರಂಶ|ರಂಶಿ?|ರಿಂಶ|ರಿಮೆಶ|ರಿಮೆಷ್ಯ|ನಂಶ|ಮಂಷ|ಮಂಶ|ಎಂದು\s+ಮಿಷ|ಮಿಷ)"
        r"(?:ಕ್ಕೆ|ಕೆಯ|ಕೆ|ಕಿ|ೇಕಿ|ಿಗೆ|ದಿಂದ|ಗಳು|ದವರೆಗೆ|ವಾಗುತ್ತಲಿದೆ|ವಾಗುತ್ತಿದೆ|ವಾಗಲಿದೆ|ಗಳಾಗಲಿವೆ|ಕಳಾಗಲಿದೆ)?|ನೈಮ್\s*ಶಕ್ಕಿ|ಕ್ಕೆ|ಕೆ|ಗೆ)"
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
            hour_24 = 0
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
) -> str:
    """Replace spoken Kannada time expressions with plain 4-digit 24h times (e.g. 0745, 1945).

    Also converts Kannada digits (೦-೯ -> 0-9), uses per-station `bulletin_info` (from
    `station_config.json`, if available) to anchor the starting period and next-day morning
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

    # Override starting period & next-day behavior from station_config.json when configured.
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

        total_mins, hhmm = _resolve_24h_hhmm(hm[0], hm[1], explicit_period, last_main_minutes)
        if not is_rebroadcast and not is_clock_announcement:
            if explicit_period == "Morning":
                last_main_minutes = total_mins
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


def is_english_refusal_line(raw_line: str, cleaned_line: str) -> bool:
    """Return True if Stage 3 emitted an English refusal or foreign-script glitch (e.g. Hangul/CJK)."""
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
    """Return True for raw ASR Kannada .txt files, excluding derived outputs and logs."""
    if not path.is_file() or path.suffix.lower() != ".txt":
        return False
    if path.name in {
        LOG_FILENAME,
        "pipeline_timing.txt",
        "transcription_timing_debug.txt",
        "clean_translate_timing.txt",
    }:
        return False
    if (
        path.stem.endswith("_clean_kannada")
        or path.stem.endswith("_english")
        or path.stem.endswith("_romanized")
    ):
        return False
    return True


def build_english_path(raw_txt: Path) -> Path:
    return raw_txt.with_name(f"{raw_txt.stem}_english.txt")


def build_clean_path(raw_txt: Path) -> Path:
    return raw_txt.with_name(f"{raw_txt.stem}_clean_kannada.txt")


def build_romanized_path(base_txt: Path) -> Path:
    stem = base_txt.stem
    if stem.endswith("_clean_kannada"):
        stem = stem[: -len("_clean_kannada")]
    return base_txt.with_name(f"{stem}_romanized.txt")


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
    """Auto-tune precision, model choice, and batch sizes for A100, L4, or T4 GPUs.

    - A100 / >=38 GB VRAM: native bfloat16 (no 4-bit dequantization overhead), TF32 enabled,
      `google/gemma-2-9b-it`, vLLM CUDA graphs, `asr_batch=32`, `llm_batch=24`, `file_group=12`.
    - L4 / >=22 GB VRAM: bfloat16 compute, `unsloth/gemma-2-9b-it-bnb-4bit`, `asr_batch=16`,
      `llm_batch=16`, `file_group=8`.
    - T4 / <22 GB VRAM: float16 compute, `unsloth/gemma-2-9b-it-bnb-4bit`, `asr_batch=8`,
      `llm_batch=8`, `file_group=4`.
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
        default_model = "google/gemma-2-9b-it"
        use_4bit = False
        enforce_eager = False
        asr_batch, llm_batch, file_group = 48, 48, 24
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    elif vram_gb >= 38.0:
        tier = "A100-40GB"
        torch_dtype = torch.bfloat16 if bf16_ok else torch.float16
        vllm_dtype = "bfloat16" if bf16_ok else "float16"
        default_model = "google/gemma-2-9b-it"
        use_4bit = False
        enforce_eager = False  # Enable CUDA graphs on 40+ GB VRAM for peak vLLM tok/s
        asr_batch, llm_batch, file_group = 32, 32, 16
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    elif vram_gb >= 22.0:
        tier = "L4/24GB"
        torch_dtype = torch.bfloat16 if bf16_ok else torch.float16
        vllm_dtype = "bfloat16" if bf16_ok else "float16"
        default_model = "unsloth/gemma-2-9b-it-bnb-4bit"
        use_4bit = True
        enforce_eager = True
        asr_batch, llm_batch, file_group = 24, 20, 12
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
    else:
        tier = "T4/16GB"
        torch_dtype = torch.float16
        vllm_dtype = "float16"
        default_model = "unsloth/gemma-2-9b-it-bnb-4bit"
        use_4bit = True
        enforce_eager = True
        asr_batch, llm_batch, file_group = ASR_BATCH_SIZE, LLM_BATCH_SIZE, LLM_FILE_GROUP_SIZE

    resolved_model = default_model if requested_model_id == "auto" else requested_model_id
    if "4bit" in resolved_model.lower() or "bnb" in resolved_model.lower():
        use_4bit = True

    return {
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "tier": tier,
        "torch_dtype": torch_dtype,
        "vllm_dtype": vllm_dtype,
        "model_id": resolved_model,
        "use_4bit": use_4bit,
        "enforce_eager": enforce_eager,
        "asr_batch_size": asr_batch,
        "llm_batch_size": llm_batch,
        "file_group_size": file_group,
    }


def load_t4_llm(
    model_id: str = LLM_MODEL_ID,
    backend: str = LLM_BACKEND,
    logger: logging.Logger | None = None,
    gpu_profile: dict[str, object] | None = None,
) -> tuple[object, object, float, str]:
    """Load the LLM onto GPU (A100 native bf16, or L4/T4 4-bit) using vLLM or transformers.

    When `backend="auto"`, tries `vllm` first (3x-5x faster via continuous batching & PagedAttention;
    uses native bfloat16 + CUDA graphs on A100) and falls back cleanly to `transformers` with SDPA
    FlashAttention + length-sorted GPU batching if `vllm` is unavailable.
    """
    assert torch.cuda.is_available(), "Select a GPU runtime (A100 / L4 / T4) in Colab first."
    profile = gpu_profile or detect_gpu_profile(model_id)
    resolved_model = str(profile["model_id"])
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

    is_prequantized = "4bit" in resolved_model.lower()
    want_vllm = backend in ("auto", "vllm")

    # 1. Try vLLM first when requested (native bf16 + CUDA graphs on A100!).
    if want_vllm:
        try:
            from vllm import LLM as VllmEngine

            torch.cuda.synchronize()
            load_start = time.perf_counter()
            vllm_kwargs: dict[str, object] = {
                "model": resolved_model,
                "dtype": vllm_dtype,
                "max_model_len": VLLM_MAX_MODEL_LEN,
                "gpu_memory_utilization": VLLM_GPU_MEM_UTIL,
                "enforce_eager": enforce_eager,
                "trust_remote_code": False,
            }
            if use_4bit:
                vllm_kwargs["quantization"] = "bitsandbytes"
            engine = VllmEngine(**vllm_kwargs)
            tokenizer = engine.get_tokenizer()
            torch.cuda.synchronize()
            return tokenizer, engine, time.perf_counter() - load_start, "vllm"
        except Exception as exc:
            if backend == "vllm":
                raise
            if logger is not None:
                detail = " | ".join(ln.strip() for ln in str(exc).splitlines()[:3] if ln.strip())
                logger.info(
                    "vLLM unavailable (%s: %s); falling back to transformers + length-sorted batching.",
                    type(exc).__name__,
                    detail[:220],
                )

    # 2. Fallback: Hugging Face transformers + SDPA FlashAttention + length-sorted batching.
    torch.cuda.synchronize()
    load_start = time.perf_counter()

    tokenizer = AutoTokenizer.from_pretrained(resolved_model, token=hf_token)
    # Left-padding is required for batched decoder-only generation so all prompts align at the end.
    tokenizer.padding_side = "left"
    if tokenizer.pad_token_id is None:
        tokenizer.pad_token = tokenizer.eos_token

    load_kwargs: dict[str, object] = {
        "device_map": "auto",
        "torch_dtype": torch_dtype,
        "token": hf_token,
    }
    # Gemma-2 uses attention logit soft-capping and requires eager attention in transformers.
    if "gemma-2" in resolved_model.lower():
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

    model = AutoModelForCausalLM.from_pretrained(resolved_model, **load_kwargs)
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
            with torch.no_grad():
                gen_out = model.generate(
                    **inputs,
                    max_new_tokens=batch_max_new,
                    do_sample=False,
                    pad_token_id=tokenizer.pad_token_id,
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
            cur_bs = max(1, cur_bs // 2)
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
    prompt_builder: Callable[[list[str]], str],
    batch_size: int = LLM_BATCH_SIZE,
    normalize_numbers: bool = False,
    require_kannada: bool = False,
    chunk_contexts: list[str] | None = None,
    logger: logging.Logger | None = None,
) -> tuple[list[list[str]], float]:
    """Run chunked `[L1]..[Lk]` prompts with strict 1-to-1 line alignment and refusal guards.

    Returns `(resolved_lines_per_chunk, total_gpu_seconds)` so callers can batch chunks across
    multiple files in one GPU pass and slice results cleanly back to each file.
    """
    if not chunk_line_groups:
        return [], 0.0

    def _with_ctx(lines: list[str], ctx: str) -> str:
        base = prompt_builder(lines)
        return f"{ctx}\n\n{base}" if ctx else base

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
            if not candidate or (require_kannada and is_english_refusal_line(src_line, candidate)):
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
    prompts = [
        (f"{ctx}\n\n" if ctx else "")
        + f"{dual_prompt_header}\n\n"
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
    llm_backend: str = LLM_BACKEND,
    file_group_size: int | None = None,
    llm_batch_size: int | None = None,
    gpu_profile: dict[str, object] | None = None,
    pipeline_start_ts: float | None = None,
) -> dict[str, float | int]:
    """Stages 2, 3 & 4: English -> Dual-Input Refined Kannada (+24h times) -> Romanized.

    Uses GPU-aware sizing (A100 native bf16 + large batches, L4/T4 4-bit), vLLM continuous
    batching (or transformers with SDPA + length-sorted batching), per-station bulletin context
    from `station_config.json`, and instant CPU Stage 4.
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
    resolved_station_cfg_path = (
        station_config_path if station_config_path is not None else (audio_dir / STATION_CONFIG_FILENAME)
    )
    station_config = load_station_config(resolved_station_cfg_path, logger=logger)
    refine_dual_prompt = build_refine_dual_prompt(glossary_str)
    refine_solo_prompt = build_refine_solo_prompt(glossary_str)
    newly_refined_texts: list[str] = []

    raw_files = sorted(p for p in audio_dir.rglob("*.txt") if is_raw_kannada_transcript(p))
    raw_set = set(raw_files)

    # Also discover standalone *_clean_kannada.txt files whose raw .txt is no longer present
    # so Stage 4 (Romanized) can still process them.
    standalone_clean: list[Path] = []
    for p in sorted(audio_dir.rglob("*_clean_kannada.txt")):
        if not p.is_file():
            continue
        base_raw = p.with_name(f"{p.stem[: -len('_clean_kannada')]}.txt")
        if base_raw not in raw_set:
            standalone_clean.append(p)

    logger.info(
        "Stages 2-4 discovered %d raw .txt and %d standalone clean .txt file(s).",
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
        need_rom = run_stage4_romanize and (not rom_path.exists())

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
                "Loading LLM %s (backend=%s, tier=%s, dtype=%s, 4bit=%s, batch=%d, file_group=%d) for %d pending file(s)...",
                resolved_model_id,
                llm_backend,
                profile["tier"],
                profile["vllm_dtype"],
                profile["use_4bit"],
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
                    "prompt_hint": str(bulletin_info["prompt_hint"]) if bulletin_info else "",
                    "en_sec": 0.0,
                    "clean_sec": 0.0,
                    "rom_sec": 0.0,
                })

            # ---------------------------------------------------------------
            # Stage 2 (cross-file batched): Raw (or standalone clean) Kannada -> English
            # ---------------------------------------------------------------
            en_all_chunks: list[list[str]] = []
            en_all_ctxs: list[str] = []
            en_slices: list[tuple[dict[str, object], int, int]] = []
            for st in states:
                if not st["need_en"]:
                    continue
                try:
                    raw_t = st["raw_text"]
                    src_for_en = scrub_whisper_repetitions(
                        raw_t if isinstance(raw_t, str) else Path(st["clean_path"]).read_text(encoding="utf-8")
                    )
                    file_chunks = [
                        [ln for ln in chunk.splitlines() if ln.strip()]
                        for chunk in chunk_lines(src_for_en)
                    ]
                    if file_chunks:
                        logger.info("[stage2-en] %s", st["display_src"])
                        c0 = len(en_all_chunks)
                        en_all_chunks.extend(file_chunks)
                        en_all_ctxs.extend([str(st["prompt_hint"])] * len(file_chunks))
                        en_slices.append((st, c0, len(en_all_chunks)))
                except Exception as exc:
                    failed += 1
                    logger.exception("[fail-en] %s (continuing to Stage 3): %s", st["display_src"], exc)

            if en_all_chunks:
                try:
                    en_resolved, t_en_group = run_llm_lines_aligned(
                        tokenizer,
                        model,
                        en_all_chunks,
                        prompt_builder=lambda lines: (
                            f"{TRANSLATE_EN_PROMPT}\n\n"
                            f"<kannada_text>\n{format_numbered_lines(lines)}\n</kannada_text>"
                        ),
                        batch_size=active_llm_batch,
                        normalize_numbers=True,
                        require_kannada=False,
                        chunk_contexts=en_all_ctxs,
                        logger=logger,
                    )
                    en_sec += t_en_group
                    total_en_chunks = max(1, len(en_all_chunks))
                    for st, c0, c1 in en_slices:
                        try:
                            en_text = "\n".join(ln for ch in en_resolved[c0:c1] for ln in ch)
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
            dual_slices: list[tuple[dict[str, object], int, int]] = []
            solo_all_chunks: list[list[str]] = []
            solo_all_ctxs: list[str] = []
            solo_slices: list[tuple[dict[str, object], int, int]] = []

            for st in states:
                if not st["need_clean"] or not isinstance(st["raw_text"], str):
                    continue
                scrubbed_raw = scrub_whisper_repetitions(st["raw_text"])
                if isinstance(st["en_text"], str) and st["en_text"].strip():
                    logger.info("[stage3-refine-dual] %s", st["display_src"])
                    paired = [
                        (
                            [ln for ln in r_chunk.splitlines() if ln.strip()],
                            [ln for ln in e_chunk.splitlines() if ln.strip()],
                        )
                        for r_chunk, e_chunk in chunk_paired_lines(scrubbed_raw, st["en_text"])
                    ]
                    if paired:
                        c0 = len(dual_all_chunks)
                        dual_all_chunks.extend(paired)
                        dual_all_ctxs.extend([str(st["prompt_hint"])] * len(paired))
                        dual_slices.append((st, c0, len(dual_all_chunks)))
                else:
                    logger.info("[stage3-refine-solo] %s (no English reference available)", st["display_src"])
                    solo = [
                        [ln for ln in chunk.splitlines() if ln.strip()]
                        for chunk in chunk_lines(scrubbed_raw)
                    ]
                    if solo:
                        c0 = len(solo_all_chunks)
                        solo_all_chunks.extend(solo)
                        solo_all_ctxs.extend([str(st["prompt_hint"])] * len(solo))
                        solo_slices.append((st, c0, len(solo_all_chunks)))

            if dual_all_chunks:
                try:
                    dual_resolved, t_dual_group = run_llm_dual_aligned(
                        tokenizer,
                        model,
                        dual_all_chunks,
                        dual_prompt_header=refine_dual_prompt,
                        solo_prompt_header=refine_solo_prompt,
                        # Dual-input prompts are ~2x longer -> halve batch size to prevent eager-attn OOM.
                        batch_size=max(1, active_llm_batch // 2),
                        chunk_contexts=dual_all_ctxs,
                        logger=logger,
                    )
                    clean_sec += t_dual_group
                    total_dual_chunks = max(1, len(dual_all_chunks))
                    for st, c0, c1 in dual_slices:
                        try:
                            clean_text = "\n".join(ln for ch in dual_resolved[c0:c1] for ln in ch)
                            src_name = Path(st["raw_path"] or st["clean_path"]).name
                            clean_text = normalize_kannada_times_to_24h(
                                clean_text,
                                filename=src_name,
                                bulletin_info=st["bulletin_info"],  # type: ignore[arg-type]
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

            if solo_all_chunks:
                try:
                    solo_resolved, t_solo_group = run_llm_lines_aligned(
                        tokenizer,
                        model,
                        solo_all_chunks,
                        prompt_builder=lambda lines: (
                            f"{refine_solo_prompt}\n\n"
                            f"<kannada_text>\n{format_numbered_lines(lines)}\n</kannada_text>"
                        ),
                        batch_size=active_llm_batch,
                        normalize_numbers=False,
                        require_kannada=True,
                        chunk_contexts=solo_all_ctxs,
                        logger=logger,
                    )
                    clean_sec += t_solo_group
                    total_solo_chunks = max(1, len(solo_all_chunks))
                    for st, c0, c1 in solo_slices:
                        try:
                            clean_text = "\n".join(ln for ch in solo_resolved[c0:c1] for ln in ch)
                            src_name = Path(st["raw_path"] or st["clean_path"]).name
                            clean_text = normalize_kannada_times_to_24h(
                                clean_text,
                                filename=src_name,
                                bulletin_info=st["bulletin_info"],  # type: ignore[arg-type]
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
            # Stage 4: Refined (or fallback raw) Kannada -> Romanized (CPU fast path or LLM)
            # ---------------------------------------------------------------
            if stage4_romanize_mode == "cpu":
                for st in states:
                    if not st["need_rom"]:
                        continue
                    src_for_rom = st["clean_text"] if isinstance(st["clean_text"], str) else st["raw_text"]
                    if isinstance(src_for_rom, str) and src_for_rom.strip():
                        try:
                            logger.info("[stage4-romanize-cpu] %s", st["display_src"])
                            t0_rom = time.perf_counter()
                            rom_text = romanize_kannada_cpu(src_for_rom)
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
                    src_for_rom = st["clean_text"] if isinstance(st["clean_text"], str) else st["raw_text"]
                    if isinstance(src_for_rom, str) and src_for_rom.strip():
                        logger.info("[stage4-romanize] %s", st["display_src"])
                        file_chunks = [
                            [ln for ln in chunk.splitlines() if ln.strip()]
                            for chunk in chunk_lines(src_for_rom)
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
                            prompt_builder=lambda lines: (
                                f"{ROMANIZE_PROMPT}\n\n"
                                f"<kannada_text>\n{format_numbered_lines(lines)}\n</kannada_text>"
                            ),
                            batch_size=active_llm_batch,
                            normalize_numbers=False,
                            require_kannada=False,
                            logger=logger,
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
    llm_backend: str = LLM_BACKEND,
    file_group_size: int | None = None,
    llm_batch_size: int | None = None,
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

    # Auto-detect GPU tier (A100 -> native bf16 + large batches; L4/T4 -> 4-bit).
    gpu_profile = detect_gpu_profile(llm_model_id)
    logger.info(
        "GPU profile: %s (%.1f GB, %s) | model=%s (4bit=%s) | asr_batch=%d llm_batch=%d file_group=%d",
        gpu_profile["gpu_name"],
        float(gpu_profile["vram_gb"]),
        gpu_profile["vllm_dtype"],
        gpu_profile["model_id"],
        gpu_profile["use_4bit"],
        int(gpu_profile["asr_batch_size"]),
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
        llm_backend=llm_backend,
        file_group_size=file_group_size,
        llm_batch_size=llm_batch_size,
        gpu_profile=gpu_profile,
        pipeline_start_ts=pipeline_start_ts,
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


if __name__ == "__main__":
    from google.colab import drive

    if not Path("/content/drive/MyDrive").exists():
        drive.mount("/content/drive")
    run_4stage_pipeline_t4()
