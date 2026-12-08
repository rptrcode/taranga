# Google Colab T4 Transcription, Cleanup, Translation & Romanization

Scripts and standalone notebooks designed to run on a **Google Colab T4 GPU (16 GB VRAM)** with Google Drive mounted at `/content/drive`.

> **Recommended entry points**:
> - **Daily-Merged (New, Option B — cuts GPU cost ~50%–65% on multi-bulletin stations)**: [`collab_daily_merged_pipeline.ipynb`](collab_daily_merged_pipeline.ipynb) / [`collab_daily_merged_pipeline.py`](collab_daily_merged_pipeline.py)
> - **Per-Bulletin 4-Stage (Backup)**: [`collab_4stage_pipeline.ipynb`](collab_4stage_pipeline.ipynb) (A100 copy: [`collab_4stage_pipeline_a100.ipynb`](collab_4stage_pipeline_a100.ipynb), v1 snapshot: [`collab_4stage_pipeline_v1.ipynb`](collab_4stage_pipeline_v1.ipynb), script: [`collab_4stage_pipeline.py`](collab_4stage_pipeline.py))

---

## 1. `collab_4stage_pipeline.py` & `collab_4stage_pipeline.ipynb` (Recommended)

End-to-end, fault-isolated 4-stage pipeline running recursively across `AUDIO_DIR` (default: `/content/drive/MyDrive/kannada_audio/fm_schedules/`) on Google Drive:

1. **Stage 1 — WAV → Raw Kannada (`<stem>_vaani_medium_kannada.txt`)**:
   - Scans `AUDIO_DIR` recursively for `.wav` files and skips any with existing outputs (no timing logged).
   - Loads Silero VAD (`snakers4/silero-vad`, `trust_repo=True`) once and caches only integer `(start, end)` sample offsets for memory-safe streaming.
   - Runs batched fp16 `ARTPARK-IISc/whisper-medium-vaani-kannada`, formats each pause-separated segment onto its own line ending with `.`, deletes each `.wav` on verified success (`DELETE_WAV_ON_SUCCESS = True`), and frees GPU VRAM.
   - In **`collab_daily_merged_pipeline`** (`.py` & `.ipynb`), Stage 1 additionally uses **single-pass parallel Silero VAD** (per-thread private ~2 MB RNN models across `min(4, os.cpu_count())` CPU workers overlapped with Whisper Group `G+1` prefetch, eliminating upfront VAD wait and double Drive reads), **cross-file mega-batching** (`ASR_FILE_GROUP_SIZE = 6` on T4, auto-scaling to `10`/`12`/`16` on L4/A100), **duration-sorted Whisper batching** (`ASR_BATCH_SIZE = 16` on T4, `32` on L4, `48` on A100-40GB, `64` on A100-80GB, with automatic OOM halving), and **background `soundfile` WAV + CPU mel-feature prefetching** (`ThreadPoolExecutor`).
2. **Stage 2 — Raw Kannada → English (`<stem>_english.txt`)**:
   - Auto-tunes for the attached Colab GPU (`detect_gpu_profile`):
     - **A100 80 GB (≥ 70 GB VRAM)**: native `bfloat16` `google/gemma-2-9b-it`, `asr_batch=48`, `llm_batch=48`, `file_group=24`.
     - **A100 40 GB (≥ 38 GB VRAM)**: native `bfloat16` `google/gemma-2-9b-it` (no 4-bit overhead, TF32, vLLM CUDA graphs, `VLLM_GPU_MEM_UTIL=0.92`, `asr_batch=32`, `llm_batch=32`, `file_group=16`).
     - **L4 (24 GB VRAM)**: `unsloth/gemma-2-9b-it-bnb-4bit` (`bfloat16` compute, `asr_batch=24`, `llm_batch=20`, `file_group=12`).
     - **T4 (16 GB VRAM)**: `unsloth/gemma-2-9b-it-bnb-4bit` (`float16`, `asr_batch=16` in `collab_daily_merged_pipeline`, `llm_batch=6`, `file_group=4` for ~10-min Drive checkpoints, Stage 3 dual-input uses `MAX_DUAL_CHUNK_CHARS=950` and starts at `bs=2` with automatic `3→2→1` OOM step-down + `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` + `HF_HUB_ENABLE_HF_TRANSFER=1`).
     - Uses `MAX_CHUNK_CHARS=1400` for Stage 2 (`MAX_NEW_TOKENS=1280`) and drops tiny stub `|| ALT:` fragments (`< 20` chars or `< 35%` of primary length) in Stage 1.5 to reduce prompt bloat.
   - Uses `LLM_BACKEND = "auto"` (**vLLM** continuous batching + PagedAttention when installed, falling back automatically to `transformers` with SDPA + **length-sorted** left-padded GPU batching), dynamic per-batch `max_new_tokens`, pre-LLM Whisper repetition scrubbing (`scrub_whisper_repetitions`), and numbered `[L1]..[Lk]` line-alignment guards (`run_llm_lines_aligned`).
   - Runs English first because LLMs resolve noisy Kannada context most accurately into English, formatting schedule times as 4-digit numbers (`0635`, `1830`).
3. **Stage 3 — Dual-Input Refined Kannada + 24h Times (`<stem>_clean_kannada.txt`)**:
   - Feeds numbered `<raw_kannada>` + `<english_reference>` chunks (`run_llm_dual_aligned`, Option A tightened prompt: preserves valid Kannada words without English loanword leakage, never paraphrases, never refuses pre-bulletin stories/ads, and retries/falls back on any dropped or English-refused line), optional per-station `<bulletin_context>` + weekday `<known_slots>` loaded from `AUDIO_DIR / "station_config.json"` (matching station folder + nearest bulletin `HHMM` + daily `regular_slots` & `weekly_slots[weekday]`; in `collab_daily_merged_pipeline.py`, `static: true` slots with canonical `kn`+`en` also bypass the GPU LLM on CPU and feed Stage 4 Romanizer overrides), plus the live Kannada glossary and stopwords loaded directly from `AUDIO_DIR / "glossary.json"` on Google Drive (built locally via `taranga build-glossary`; zero hardcoded glossary/stopword lists in the Colab script). The pipeline validates `glossary.json` upfront and stops immediately with `FileNotFoundError` / `ValueError` if it is missing, invalid, or empty.
   - Runs deterministic 24-hour time normalization (`normalize_kannada_times_to_24h`: converts Kannada digits `೦-೯` → `0-9`, resets period to morning at schedule intros after pre-bulletin promos and at evening-to-tomorrow-morning transitions like `ಇನ್ನು ನಾಳೆ` / `ನಾಳೆ ಬೆಳ...`, scopes inline rebroadcast times including `ಮಲು ಪ್ರಸಾರ` so they don't shift later morning slots by +12h, anchors closing clock-time lines like `ಸಮಯ ... ಆಗುತ್ತಲಿದೆ` to the filename's bulletin hour, and normalizes ASR hour/minute variants to plain 4-digit `HHMM`).
   - When `UPDATE_GLOSSARY_ON_RUN = True`, merges word frequencies from newly refined transcripts back into `glossary.json` on Google Drive (`"manual_words": [...]` preserved untouched, `"glossary": {"word": count}` filtered by `"stopwords"` and pruned to `>= GLOSSARY_MIN_FREQUENCY` / default `50`).
4. **Stage 4 — Refined Kannada → Romanized (`<stem>_romanized.txt`)**:
   - Enabled by default (`RUN_STAGE4_ROMANIZE = True`) using `STAGE4_ROMANIZE_MODE = "cpu"` (`romanize_kannada_cpu` — deterministic phonetic transliterator + AIR English loanword overrides, runs in **< 0.05s/file** with zero GPU time and 100% exact line alignment; switchable to `"llm"` if desired).
5. **Fault-Isolation & Logging**:
   - Every stage is isolated: if Stage 1 fails or is already done, Stages 2–4 still run; if Stage 2 fails on a file, Stage 3 falls back to raw-only cleanup; in `collab_daily_merged_pipeline`, Stage 4 requires Stage 3's `*_combined_clean_kannada.txt` (never writing a raw `|| ALT:` fallback) and automatically regenerates `*_combined_romanized.txt` whenever Stage 3 runs.
   - `INFO+` progress and final summary timings are saved full-width (with IST `UTC+05:30` timestamps) to `AUDIO_DIR / "pipeline_4stage_timing.txt"`.
   - `DEBUG+INFO` logs on the Colab console use `Console100Formatter` (IST `UTC+05:30` timestamps, strictly ≤ 100 chars/line) and print live `[BATCH-> ]` start lines, 30s `[HEARTBT ]` token-progress heartbeats (`tok`, `tok/s`, reserved VRAM via `_GenerationHeartbeatStreamer` in `collab_daily_merged_pipeline`), `[BATCH   ]` completion lines, `[S1/4 ASR]`, `[S2/4 EN ]`, `[S3/4 CLN]`, `[S4/4 ROM]`, per-file `[FILE OK ]` (`file=... (E=... C=... R=...)`), and cumulative `[PROGRESS]` lines with per-stage durations, total elapsed time (`tot=...`), and the complete relative file path on the next indented line (`-> <path>`, never printing transcripts/translations or timings for skipped files).

### Colab Prerequisites
1. Select **Runtime → Change runtime type → T4 GPU**.
2. Add your Hugging Face Read token under **Colab Secrets** as `HF_TOKEN` (required — the pipeline fails fast at startup if `HF_TOKEN` is missing, avoiding unauthenticated HF Hub throttling and gated-model errors).
3. Install dependencies and run:
   ```python
   !pip install -q torch torchaudio transformers librosa soundfile accelerate bitsandbytes hf_transfer
   !python colab/collab_4stage_pipeline.py
   ```

---

## 2. `collab_full_pipeline.py` & `collab_full_pipeline.ipynb`

3-stage predecessor (`WAV → Raw Kannada → Clean Kannada (+24h times) → English`) without the Stage 4 Romanization pass or dual-input Stage 2→3 ordering.

---

## 3. `collab_latest_script.py`

Standalone **ASR-only** recursive Colab T4 script (`WAV → Raw Kannada`) using Silero VAD offset caching, batched fp16 `ARTPARK-IISc/whisper-medium-vaani-kannada`, dual Drive/console logging (`transcription_timing_debug.txt`), and automatic `.wav` deletion on verified success.

---

## 4. `collab_clean_and_translate.py`

Standalone **LLM-only** 2-stage script (`Raw Kannada → Clean Kannada → English`) using 4-bit `google/gemma-2-9b-it` over already-transcribed `.txt` files.

---

## 5. `kannada_to_text_separate_lines.py`

Dual-model Whisper benchmarking script comparing `ARTPARK-IISc/whisper-medium-vaani-kannada` (`vaani_medium`) and `vasista22/whisper-kannada-small` (`vasista_small`) on identical Silero VAD pause-separated segments with `torch.cuda.synchronize()` load & inference timings.

---

## 6. Legacy / Utility Colab Scripts

- **`collab_script.py` / `collab_script.ipynb`**: Simple batch Whisper ASR (`vasista22/whisper-kannada-small`) across a directory.
- **`collab_script_en.py`**: Standalone 4-bit `Qwen/Qwen2.5-7B-Instruct` Kannada → English translator for a single file.
- **`collab_pipeline.py`**: Combined CLI script running `collab_script.py` + `collab_script_en.py`.
- **`../run_colab_cli_pipeline.py`**: Local CLI orchestrator automating `rclone` upload → `google-colab-cli` T4 run (`colab new --gpu T4` / `drivemount` / `exec` / `stop`) → `rclone` download → local `extract-schedule`.
