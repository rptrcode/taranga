# ತರಂಗ (Taranga) — Kannada Radio Schedule Transcription, Organization & Web Guide

End-to-end toolkit for organizing Kannada FM radio recordings, transcribing/refining/translating/romanizing broadcast schedules on Google Colab (T4 GPU), extracting structured multi-station schedules with archive MP3 coverage, and browsing/playing them in a local web UI.

---

## Screenshots

### Schedule Browser — Light Mode (`KN + EN` Bilingual View & Archive Coverage)
![Taranga Schedule Browser — Light Mode](docs/screenshots/schedule-light.png)

### Schedule Browser — Dark Mode (`AIR Mysuru` Multi-Station View)
![Taranga Schedule Browser — Dark Mode](docs/screenshots/schedule-dark.png)

### Topic Tags & Inline Tagging (`SQLite Tag Store`)
![Taranga Topic Tags View](docs/screenshots/tags-view.png)

---

## Documentation by Component

| Component | Documentation | What It Covers |
| :--- | :--- | :--- |
| **Colab T4/L4/A100 Scripts & Notebooks** | [colab/README.md](colab/README.md) | Daily-merged Option B pipeline (`collab_daily_merged_pipeline.ipynb`) + per-bulletin 4-stage backup (`collab_4stage_pipeline.ipynb`), Silero VAD, Whisper, auto-tuned A100/L4/T4 Gemma-2, `glossary.json`, `station_config.json`, instant CPU Romanizer, and IST 100-col console logs. |
| **ತರಂಗ (Taranga) CLI (`taranga`)** | [taranga/README.md](taranga/README.md) | Pulling completed previous-day archives from OCI Ampere (`pull`), organizing raw MP3 archives, 16 kHz WAV conversion, incremental Kannada/English/Romanized schedule extraction (`extract-schedule` with `.extract_cache.json`, `--force`, `--recheck-archive`, daily-merged `DDMMYY_combined_*` support, parallel large-batch parsing, and incremental archive MP3 matching), `status` cache reporting, slot learning (`learn-slots`), and local glossary building (`build-glossary`). |
| **Web UI & FastAPI Server** | [web/README.md](web/README.md) | FastAPI + Uvicorn backend (`taranga server`) with selective GZip compression, SQLite tagging & settings API (`/api/tags*`, `/api/settings`), `web/index.html` schedule browser with `KN + EN` / `All` / `KN` / `EN` / `Rom` language toggle, pre-indexed debounced search, paginated rendering, and detachable MP3 queue player with auto-seek. |

---

## Quick Setup

Copy the example config files before running any CLI commands (personal `config.json` and `schedule.json` are git-ignored):

```bash
cp config.example.json config.json
cp schedule.example.json schedule.json
```

---

## End-to-End Workflow Overview

1. **Organize & convert audio locally** ([taranga/README.md](taranga/README.md)):
   - Organize raw FM MP3 chunks and convert schedule recordings to 16 kHz mono `.wav`.
   - Optionally build `glossary.json` from existing transcripts (`taranga build-glossary --input fm_schedules --min-frequency 50 --output glossary.json`) and upload it to Google Drive.
2. **Transcribe, translate, refine & romanize on Colab T4/L4/A100** ([colab/README.md](colab/README.md)):
   - Run [`colab/collab_daily_merged_pipeline.ipynb`](colab/collab_daily_merged_pipeline.ipynb) (or the per-bulletin backup [`colab/collab_4stage_pipeline.ipynb`](colab/collab_4stage_pipeline.ipynb)).
3. **Extract structured schedules & match MP3 archive** ([taranga/README.md](taranga/README.md)):
   ```bash
   PYTHONPATH=taranga .venv/bin/python -m taranga extract-schedule \
     --config config.json \
     --input fm_schedules \
     --output-web-dir web/data \
     --archive-dir /path/to/fm_archive
   ```
4. **Browse schedules & play archived MP3s** ([web/README.md](web/README.md)):
   ```bash
   taranga server start
   # Open http://localhost:8069 (or: .venv/bin/python web/serve.py --port 8000)
   ```

---

## Root Files

- [`config.example.json`](config.example.json) — Example unified configuration template (paths, remote pull settings, and Kannada time-token/period mappings). Copy to `config.json` and customize.
- [`schedule.example.json`](schedule.example.json) — Example per-station broadcast schedule template. Copy to `schedule.json` and customize.
- [`glossary.json`](glossary.json) — Kannada radio glossary (`"manual_words"` + `"glossary": {"word": count}` ≥ 50 + `"stopwords"`) for Google Drive upload.
- [`station_config.json`](station_config.json) — Per-station bulletin schedule config (`covers`, `includes_next_day`, `has_repeat_broadcasts`) for Google Drive upload.
- [`check_overlap.py`](check_overlap.py) — Read-only diagnostic utility to inspect simultaneous broadcast overlaps between two stations.

---

## Future Enhancements

### Cross-Station Archive Deduplication (`dedup`)

Simultaneously broadcast radio programs (e.g., statewide relays aired at the same time across `AIR_Mysuru`, `AIR_Dharwad`, etc.) currently result in separate MP3 recordings per station. Because independent stream captures rarely produce byte-identical MP3 files (due to buffer jitter, slight start-time offsets, or encoder differences), deduplication should use time-windowed acoustic matching rather than raw file hashing alone.

**Proposed Design:**

1. **Per-Day, Same-Time-Window Bucketing ($O(N)$ comparisons):**
   - Scan one day folder (`DDMMYY_Weekday`) at a time (e.g., via a daily `--date` / `--yesterday` run).
   - Within that day, only compare `SourceChunk`s across different stations whose `[start_sec, end_sec]` windows overlap within a small tolerance (e.g., ±60s), avoiding $O(N^2)$ comparisons across unrelated times or dates.
2. **Two-Stage Matching:**
   - **Pre-filter:** Check duration similarity (and exact SHA-256 fast-path if byte-identical).
   - **Acoustic comparison:** Use Chromaprint (`fpcalc`) or FFmpeg-decoded low-rate mono PCM cross-correlation across small shift offsets (e.g., ±15s), verifying similarity at multiple points (start, middle, end) so partial relays (shared news + local ads) are not falsely merged.
3. **Single-Copy Storage & Multi-Station References:**
   - **Filesystem links (zero breaking changes):** Keep one canonical MP3 (e.g., in `_shared/<DDMMYY>/` or a primary station) and replace duplicates with hardlinks or relative symlinks inside `fm_archive`—compatible with `scanner.py`, `schedule_extractor.py`, and `web/serve.py` (`target.resolve()`).
   - **Manifest-based references (optional):** Record `{canonical_path, duplicates, similarity_score, offset_sec}` in a `dedup_manifest.json` for idempotent daily runs, auditability, and optional direct `_shared/` path resolution in `web/data/*.json`.
4. **Safe CLI Integration:**
   - Expose as `taranga dedup` with `--dry-run` by default and `--apply` to execute, and ignore `_shared/` in `scanner.py` alongside `organized/`.

*(Completed: **OCI Ampere → Ubuntu Verified Move & Cleanup** is now integrated as `taranga pull` — see [taranga/README.md](taranga/README.md).)*
