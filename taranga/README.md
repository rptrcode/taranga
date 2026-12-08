# Taranga (Unified FM Radio Suite)

A Python CLI tool that combines:
1. **`organize`**: Organizes segmented FM radio MP3 recordings into per-program folders by cropping, splitting, merging, and renaming audio files based on a JSON broadcast schedule.
2. **`convert-wav`**: Batch-converts `.mp3` files into 16 kHz mono PCM `.wav` files (`*_16k.wav`) using **FFmpeg** (ready for Whisper / Silero VAD).
3. **`extract-schedule`**: Parses clean Kannada (`*_clean_kannada.txt` / `*_combined_clean_kannada.txt`), English (`*_english.txt`), and Romanized (`*_romanized.txt`) transcripts (ignoring raw Stage 1 transcripts and timing logs), supports daily-merged `DDMMYY_combined_*` filenames, resolves 24h timestamps and periods (including spoken English times, +12h AM/PM alignment, ±10m drift matching, and 1-to-1 line alignment), uses per-file incremental caching (`web/data/.extract_cache.json`) with incremental MP3 archive scanning (`--archive-dir`, `--recheck-archive`, `--force`), adaptive `ProcessPoolExecutor` parsing for large cold rebuilds (`>= 200` uncached files), prefix-bucketed regular-program detection, and exports `radio_schedule.json` or per-station `web/data/*.json` with `program: {kn, en, rom}`.
4. **`build-glossary`**: Scans Kannada `.txt` transcripts recursively across one or more `-i`/`--input` folders (deduplicated by filename), pulls canonical show titles from `--station-config` (`station_config.json` `regular_slots`/`weekly_slots`) into `"manual_words"`, and exports `glossary.json` using Option 2 format (`"manual_words": [...]` preserved across runs, `"glossary": {"word": count}` for non-stopword terms occurring ≥ `--min-frequency` / default `50`, and `"stopwords": [...]`) for Stage 3 refinement in Google Colab.
5. **`learn-slots`**: Auto-discovers daily `regular_slots` (`HHMM`) and weekday `weekly_slots` (`Monday..Sunday` + `HHMM`) from `*_clean_kannada.txt` transcripts across dates and merges them into `station_config.json` without overwriting manual edits.
6. **`pipeline`**: Runs `organize` → `convert-wav` → `extract-schedule` end-to-end from a single unified `config.json`.
7. **`pull`**: Pulls completed **previous-day** FM archive folders from the OCI Ampere capture server (`colorcode-vm:/data/hdd/code/scraper/fm_archive/`) to local Ubuntu via checksum-verified `rsync --remove-source-files`, strictly skipping today's active streaming directory and pruning empty remote folders only after transfer succeeds.

> **Why this exists:** Continuous radio recorders (such as FFmpeg segmenters) typically save audio in fixed-length chunks (e.g., 15-minute files like `0745_151126.mp3`). This tool maps your broadcast `program_schedule` onto those raw recordings and extracts each show cleanly—moving exact matches, splitting partial files while keeping the remainder, and merging multi-chunk shows.

---

## Features

- **Dry-run by default:** Previews every planned output file, source file modification, and potential conflict without touching disk. Pass `--apply` to execute.
- **Selective station processing:** Only processes stations that define a non-empty `"program_schedule"` in `schedule.json`; all other stations are left untouched. Use `--station` (or `organizer.stations` in `config.json`) to further restrict scanning and organizing to one or more specific stations without scanning other station directories.
- **Smart extraction strategies:**
  - **Whole move (`MOVE_WHOLE`):** Moves and renames a single source file directly with zero re-encoding when it matches the program window.
  - **Split & extract (`SPLIT_EXTRACT`):** Crops the scheduled program out of a longer recording and keeps the remaining audio in place, renamed to its new start time.
  - **Multi-file merge (`MERGE_MULTI`):** Crops slices across multiple consecutive source files and concatenates them seamlessly into one MP3.
  - **Missing audio (`SKIP_MISSING`):** Logs and skips days where no source audio exists for a scheduled slot.
- **Tiny-remainder & corrupt-file cleanup:** Drops unusable split tails shorter than `--min-remainder-sec` (default `5.0s`), deletes exhausted source files, and removes 0-byte or unreadable/header-only MP3 stubs during `--apply`.
- **FFmpeg clock-boundary continuity:** Automatically aligns consecutive segments when FFmpeg's `%H%M` minute-truncated filename spills a few seconds past a 15-minute boundary.
- **Flexible filename & subfolder scanning:** Supports `HHMM_DDMMYY.mp3`, `HHMM_DDMMYY_N.mp3`, `<station>_HHMM_DDMMYYYY.mp3`, `HH-MM-SS.mp3`, and `HHMM.mp3`, including files in nested subdirectories.
- **Safety checks:** Aborts `--apply` if any `ERROR`-level conflict is detected (e.g., overlapping `program_schedule` entries or midnight-crossing slots).

---

## Prerequisites

- **Python** `>= 3.10`
- **FFmpeg** and **FFprobe** installed and available on your `PATH`:
  ```bash
  # Ubuntu / Debian
  sudo apt install ffmpeg

  # macOS (Homebrew)
  brew install ffmpeg
  ```

---

## Installation

Clone the repository and install it in editable mode:

```bash
git clone <your-repo-url>
cd taranga
python -m venv .venv
source .venv/bin/activate
pip install -e .
```

This installs the `taranga` CLI command (you can also run `python -m taranga`).

### Global CLI Access (Without Activating `.venv`)

Because `.venv/bin/taranga` embeds the `.venv` Python interpreter in its shebang and auto-discovers the repository's `config.json` from any working directory, you can symlink it into `~/.local/bin` (or `/usr/local/bin` with `sudo`) and enable tab-completion:

```bash
# User-global install (no sudo; ~/.local/bin is on PATH on Ubuntu)
mkdir -p ~/.local/bin
ln -sf /home/sptr/code/scraper/kannada_translate_schedule/.venv/bin/taranga ~/.local/bin/taranga

# Enable persistent Bash tab-completion (subcommands, flags, directories, and --station names)
taranga completion bash --install
source ~/.bashrc
```

---

## Quick Start

You can run the organizer using either a **`config.json`** file or **CLI flags** (use `taranga` if installed, or `python -m taranga`).

### Option 1: Using Unified `config.json` (Recommended)

1. **Prepare `schedule.json`** (see [Schedule Format](#schedule-format) below).
2. **Create `config.json`** from the example template (`config.example.json` includes `organizer`, `wav_converter`, and `schedule_extractor` sections):
   ```bash
   cp config.example.json config.json
   ```
3. **Run individual subcommands or the full pipeline**:
   ```bash
   # 1. Organize archive (dry-run by default; pass --apply to execute)
   taranga organize
   taranga organize --apply

   # 2. Convert MP3s to 16 kHz mono WAVs via ffmpeg
   taranga convert-wav /path/to/mp3s -o /path/to/wavs --recursive

   # 3. Extract Kannada radio schedule from ASR transcripts
   taranga extract-schedule -i /path/to/transcripts

   # 4. Run all three steps end-to-end
   taranga pipeline --apply
   ```

### Option 2: Passing Paths & Options via CLI Flags

```bash
# Dry-run organize (safe preview)
taranga organize \
  --schedule ./schedule.json \
  --archive /path/to/fm_archive \
  --output /path/to/fm_archive/organized

# Apply changes with custom audio/matching options
taranga organize \
  --schedule ./schedule.json \
  --archive /path/to/fm_archive \
  --output /path/to/fm_archive/organized \
  --bitrate 192k \
  --tolerance-sec 2.0 \
  --min-remainder-sec 5.0 \
  --apply

# Use a custom config file and abort if any warnings exist
taranga organize --config /path/to/custom_config.json --strict-warnings --apply
```

---

## Expected Directory Layout

### Input Archive

Recordings are organized by date folder (`DDMMYY_Weekday` or `DDMMYY`) and station name:

```text
fm_archive/
├── 151126_Sunday/
│   ├── AIR_Mysuru/
│   │   ├── 0745_151126.mp3
│   │   └── 1800/
│   │       └── 1800_151126.mp3
│   └── AIR_Dharwad/          # Skipped if no program_schedule in schedule.json
│       └── 0745_151126.mp3
└── 161126_Monday/
    └── AIR_Mysuru/
        └── ...
```

### Output Structure

Organized programs are written under `<output>/<station>/<program_name>/<program_name>_<DDMMYY>_<HHMM>.mp3` (or `<HHMMSS>` when `program_time` includes non-zero start seconds; default `<output>` is `<archive>/organized`):

```text
fm_archive/
└── organized/
    └── AIR_Mysuru/
        ├── Kannada_Songs/
        │   ├── Kannada_Songs_151126_0745.mp3
        │   └── Kannada_Songs_161126_0745.mp3
        └── Program_Schedule/
            ├── Program_Schedule_151126_1800.mp3
            └── Program_Schedule_161126_1800.mp3
```

Meanwhile, in the original date folders:
- Whole-matched files (e.g., `0745_151126.mp3`) are moved to `organized/`.
- Partially used files (e.g., `1800_151126.mp3` after extracting `1800:1805`) are replaced in place with their remaining audio (e.g., `1805_151126.mp3`).
- Fully consumed or corrupt/0-byte files are removed.

---

## Schedule Format

Configure stations in `schedule.json`. Stations without `"program_schedule"` are skipped.

```json
{
  "streams": [
    {
      "name": "AIR_Mysuru",
      "pause_time": ["2315:0550", "0735:0830"],
      "program_schedule": [
        {
          "program_name": "Kannada_Songs",
          "program_time": "0745:0800"
        },
        {
          "program_name": "Program_Schedule",
          "program_time": ["060410:060700", "1705:1711"]
        }
      ]
    },
    {
      "name": "AIR_Dharwad",
      "pause_time": ["2315:0550"]
    }
  ]
}
```

- `program_time` accepts either a single time-range string or an array of time-range strings (e.g., `["060410:060700", "1705:1711"]`). When an array is provided, each entry is expanded into its own scheduled slot under `program_name` and written to `<program_name>_<DDMMYY>_<HHMM|HHMMSS>.mp3`.
- `program_time` & `pause_time` accept 24-hour `HHMM:HHMM` (e.g., `"0600:0634"`) or `HHMMSS:HHMMSS` with seconds (e.g., `"060030:063430"`).
- If a `program_schedule` entry overlaps a `pause_time` window, a `WARNING` is logged (useful when historical recordings may be missing or partial during scheduled pauses).
- Overlapping `program_schedule` entries on the same station raise an `ERROR` and block `--apply`.

---

## How It Works

```mermaid
flowchart TD
    A["CLI (cli.py)"] --> B["1. Parse & Validate schedule.json (schedule.py)"]
    B --> C["2. Scan Archive & Probe Durations via ffprobe (scanner.py)"]
    C --> D["3. Align Timeline & Build OrganizePlan (planner.py)"]
    D --> E["4. Print Report / Optional JSON Export (executor.py)"]
    E --> F{"--apply flag set?"}
    F -- No --> G["Done (Dry-run, no files changed)"]
    F -- Yes --> H{"Any ERROR conflicts?"}
    H -- Yes --> I["Abort with Exit Code 1"]
    H -- No --> J["Extract SPLIT_EXTRACT & MERGE_MULTI outputs via FFmpeg"]
    J --> K["Move whole files, split remainders, delete exhausted sources"]
    K --> L["Delete corrupt / 0-byte MP3s"]
```

### Execution Safety

1. **Extract before modifying:** All `SPLIT_EXTRACT` and `MERGE_MULTI` program files are rendered to temporary `.tmp.mp3` files and atomically moved into `organized/` *before* any source file is deleted or split.
2. **Atomic remainder splits:** When splitting a source file, remaining intervals are rendered to a temporary directory first; the original file is only unlinked after all remainders succeed.
3. **FFmpeg settings:** Cropped and merged segments are encoded with `libmp3lame` at `--bitrate` (default `192k`), `44100 Hz`, stereo (`2` channels) so multi-file concatenations have uniform stream parameters.

---

## Configuration (`config.json`)

Instead of passing paths and options on every command, copy `config.example.json` to `config.json`:

```bash
cp config.example.json config.json
```

`config.json` uses three top-level sections:

```json
{
  "organizer": {
    "archive_dir": "./fm_archive",
    "output_dir": "./fm_archive_organized",
    "schedule_path": "./schedule.json",
    "tolerance_sec": 2.0,
    "min_remainder_sec": 5.0,
    "bitrate": "192k",
    "sample_rate": 44100,
    "channels": 2,
    "allow_warnings": true,
    "json_report": null,
    "stations": []
  },
  "wav_converter": {
    "input_dir": "./fm_archive_organized",
    "output_dir": "./fm_archive_wav",
    "sample_rate": 16000,
    "channels": 1,
    "recursive": true
  },
  "remote_pull": {
    "ssh_host": "colorcode-vm",
    "remote_archive_dir": "/data/hdd/code/scraper/fm_archive",
    "local_archive_dir": null,
    "delete_remote": true,
    "normalize_weekday_dir": true,
    "verify_checksum": false,
    "bwlimit_kbps": null
  },
  "schedule_extractor": {
    "input_dir": "./fm_schedules_new",
    "input_file": "./kannada_5min_transcript.txt",
    "output_json": "./radio_schedule.json",
    "output_web_dir": "./web/data",
    "stations": {},
    "hour_tokens": {},
    "minute_tokens": {},
    "special_time_phrases": {},
    "hour_patterns": [],
    "minute_patterns": [],
    "period_keywords": {}
  }
}
```

- If `./config.json` exists in the current working directory, it is loaded automatically (or specify one with `--config <path>`).
- Relative paths inside `config.json` are resolved relative to the config file's directory.
- Any CLI flag overrides the corresponding value in `config.json`.

---

## CLI Reference

You can run any command with `taranga <subcommand>` (if installed) or `python -m taranga <subcommand>`.

### 1. `organize` — Organize FM Archive MP3s

Organizes segmented MP3 recordings into `<output>/<station>/<program_name>/` according to `schedule.json`.

```bash
# Dry-run using ./config.json (no files modified)
taranga organize

# Execute moves, splits, merges, and cleanup
taranga organize --apply

# Only scan and organize specific station(s) (skips all other station directories)
taranga organize --station AIR_Mysuru
taranga organize --station AIR_Mysuru AIR_Dharwad
taranga organize --station AIR_Mysuru --station AIR_Dharwad
taranga organize --station AIR_Mysuru,AIR_Dharwad

# Only scan specific date folder(s) or station-inside-date folder(s)
taranga organize --archive ./fm_archive --station AIR_Dharwad --dir 151126_Sunday
taranga organize --dir ./fm_archive/151126_Sunday/AIR_Dharwad

# Extract an ad-hoc time window across ALL date folders for a station (copy-only, no schedule.json edit needed)
taranga organize --station AIR_Mysuru --time 1200:1230 --program NoonShow --apply

# Override paths and audio settings via CLI
taranga organize \
  --schedule ./schedule.json \
  --archive ./fm_archive \
  --output ./fm_archive/organized \
  --bitrate 192k \
  --tolerance-sec 2.0 \
  --min-remainder-sec 5.0 \
  --json-report plan.json \
  --apply
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `--schedule <path>` | `./schedule.json` | Path to `schedule.json` (overrides config) |
| `--archive <path>` | `./fm_archive` | Path to source archive root directory (overrides config) |
| `--output <path>` | `<archive>/organized` | Destination output directory (overrides config) |
| `--apply` | `false` | Execute moves, splits, merges, and deletions (omit for dry-run) |
| `--tolerance-sec <float>` | `2.0` | Tolerance in seconds for matching whole files and ignoring tiny gaps |
| `--min-remainder-sec <float>` | `5.0` | Minimum remainder duration (seconds) to keep after splitting a source file |
| `--bitrate <str>` | `192k` | MP3 bitrate used when cropping or merging |
| `--sample-rate <int>` | `44100` | Output sample rate in Hz when cropping or merging |
| `--channels <int>` | `2` | Output audio channel count when cropping or merging |
| `--strict-warnings` | `false` | Abort `--apply` if any warning-level conflicts are present |
| `--json-report <path>` | `None` | Write the full plan and diagnostics to a JSON file |
| `--station <name...>` | `None` *(all scheduled)* | Only scan and organize the specified station(s). Accepts space-separated names, repeated `--station` flags, or comma-separated values (overrides `organizer.stations` in `config.json`) |
| `--dir <path...>` | `None` *(all dates)* | Only scan specific existing `DDMMYY[_Weekday]` date folder(s) or `<archive>/<DDMMYY[_Weekday]>/<station>` subdirectories; rejects random/non-matching directories |
| `--program <name>` | `None` *(all programs)* | Only extract the specified `program_name` (e.g., `Schedule`), or destination folder name when using `--time` (default: `Clip`) |
| `--time <HHMM:HHMM...>` | `None` | Extract ad-hoc time range(s) (e.g., `1200:1230` or `120000:123000`) for `--station` across all date folders (or `--dir`) without editing `schedule.json` |
| `--modify-sources` | `false` | Move, split, or delete original source MP3 files in the archive (by default, `organize --apply` is **copy-only** and leaves all original files untouched) |
| `--overwrite` | `false` | Overwrite existing output MP3 files (by default, already-extracted output files are skipped as `SKIP_EXISTING`) |

### 2. `convert-wav` — Convert MP3s to 16 kHz Mono WAV (FFmpeg)

Converts `.mp3` files to `*_16k.wav` (`pcm_s16le`) using FFmpeg, skipping files that already exist.

```bash
# Convert all MP3s in the current directory into ./wav/ (created automatically)
taranga convert-wav .

# Convert all MP3s in a folder to <input_dir>/wav
taranga convert-wav /path/to/mp3s

# Recursively convert organized station/program folders into a mirrored WAV tree
taranga convert-wav ./fm_archive_organized -o ./fm_archive_wav --recursive

# Use wav_converter settings from config.json
taranga convert-wav --config ./config.json
```

| Option | Default | Description |
|--------|---------|-------------|
| `input_dir` *(positional)* | `wav_converter.input_dir` | Directory containing `.mp3` files |
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `-o, --output-dir <path>` | `<input_dir>/wav` | Custom output directory for `*_16k.wav` files (created automatically; defaults to `<input_dir>/wav` when `input_dir` is passed without `-o`) |
| `--sample-rate <int>` | `16000` | Target WAV sample rate in Hz |
| `--channels <int>` | `1` | Target WAV channel count (`1` = mono) |
| `--recursive` | `false` | Recursively scan subdirectories and mirror relative paths |

### 3. `extract-schedule` — Extract Kannada Radio Schedule

Parses clean Kannada, English, and Romanized ASR transcript `.txt` files (single file, directory of `.txt` files, or multi-station subdirectories, scanned **recursively** for `.txt` files) and exports structured JSON schedules (`program: {kn, en, rom}`):

- **Refined transcripts only:** In multi-station/directory mode, extracts exclusively from `*_clean_kannada.txt` (including `DDMMYY_combined_clean_kannada.txt`), `*_english.txt`, and `*_romanized.txt`, skipping raw Stage 1 transcripts (`*_vaani_medium_kannada.txt`, `*_combined_kannada.txt`) and timing logs. Passing a single raw `.txt` file explicitly via `-i <file>` is still supported.
- **Trilingual merging:** Merges paired Kannada (`kn`), English (`en`), and Romanized (`rom`) transcripts by timestamp (exact, `+12h` AM/PM, `±10m` drift, and 1-to-1 line-count fallback) so all three scripts are stored in JSON and switchable in the web UI.
- **Per-file incremental cache (`.extract_cache.json`):** Stores `{size, mtime_ns, role, line_count, segments}` per active file alongside a `config_hash` of parser rules in `<output_web_dir>/.extract_cache.json`:
  - Unchanged stations (0 new/modified/deleted active files, matching `config_hash`, and existing `<station>.json`) are skipped completely without re-parsing or archive scanning.
  - Changed stations reuse cached segments for unchanged files, parse only new/modified files, and only scan `fm_archive` for newly added/modified dates (carrying over MP3 archive links for untouched historical dates).
  - Large cold rebuilds (`>= 200` uncached files) automatically parallelize parsing across CPU cores via `ProcessPoolExecutor`, while small/medium batches run sequentially to avoid spawn/GIL overhead.
  - Pass `--force` to ignore cache and rebuild everything from scratch, or `--recheck-archive` to refresh MP3 coverage for all dates without re-parsing unchanged transcripts.

```bash
# Extract using schedule_extractor settings in config.json (incremental by default)
taranga extract-schedule

# Force full rebuild ignoring .extract_cache.json
taranga extract-schedule --force

# Refresh MP3 archive coverage without re-parsing unchanged transcripts
taranga extract-schedule --recheck-archive

# Extract from a single transcript file with debug logging
taranga extract-schedule -i ./151126_060000_mysuru.txt -v

# Extract from a directory and override output paths
taranga extract-schedule \
  -i ./fm_schedules_new \
  --output-json ./out/radio_schedule.json \
  --output-web-dir ./out/web_data

# Extract only specific station(s) in multi-station mode (merges into existing stations.json)
taranga extract-schedule -i ./fm_schedules_new --station AIR_Mysuru
taranga extract-schedule -i ./fm_schedules_new --station AIR_Mysuru AIR_Dharwad
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `-i, --input <path>` | `config.input_dir` / `input_file` | Path to a `.txt` file, `.txt` directory, or multi-station root directory |
| `--output-json <path>` | `./radio_schedule.json` | Output JSON path (single/directory mode) |
| `--output-web-dir <path>` | `./web/data` | Output directory for per-station JSONs, `stations.json`, and `.extract_cache.json` (multi-station mode) |
| `--archive-dir <path>` | `organizer.archive_dir` | Path to `fm_archive` directory to check MP3 presence for scheduled programs |
| `--station <name...>` | `None` *(all stations)* | Only process the specified station subdirectory(ies) in multi-station mode and merge updates into existing `stations.json`. Accepts space-separated names, repeated `--station` flags, or comma-separated values |
| `--force` | `false` | Ignore `.extract_cache.json` and re-parse all selected stations + re-scan all archive dates from scratch |
| `--recheck-archive` | `false` | Re-scan MP3 archive coverage across all dates even when transcripts have not changed |
| `--timestamps-only` | `true` | Capture timestamps and Kannada segments without translation |
| `--translate` | `false` | Retained for CLI compatibility (translation currently disabled) |
| `-v, --verbose` | `false` | Enable detailed debug logging |

### 4. `pipeline` — End-to-End Workflow

Runs `organize` → `convert-wav` → `extract-schedule` in sequence.

```bash
# Preview organize step + run available downstream steps
taranga pipeline

# Apply archive organization, convert organized MP3s to 16 kHz WAV, and extract schedules
taranga pipeline --apply

# Skip organize and only convert WAVs + extract schedules
taranga pipeline --skip-organize --wav-input ./organized --transcript-input ./FM_Schedules
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `--apply` | `false` | Apply archive organization changes (without `--apply`, `organize` runs as dry-run) |
| `--skip-organize` | `false` | Skip Step 1 (`organize`) |
| `--skip-wav` | `false` | Skip Step 2 (`convert-wav`) |
| `--skip-extract` | `false` | Skip Step 3 (`extract-schedule`) |
| `--schedule <path>` | from config | Override `schedule.json` path |
| `--archive <path>` | from config | Override source `fm_archive` directory |
| `--output <path>` | from config | Override organized MP3 output directory |
| `--wav-input <path>` | organized output | Override MP3 input directory for WAV conversion |
| `--wav-output <path>` | from config | Override WAV output directory |
| `--recursive-wav` | `true` *(when organize runs)* | Recursively convert MP3s across subdirectories |
| `--transcript-input <path>` | from config | Override transcript `.txt` file or directory |
| `--strict-warnings` | `false` | Abort `--apply` if warning-level conflicts exist in `organize` |
| `--json-report <path>` | `None` | Write full `organize` plan JSON report |
| `--station <name...>` | `None` *(all scheduled)* | Only process the specified station(s) in `organize` (Step 1) and `extract-schedule` (Step 3); accepts multiple names, repeated flags, or comma-separated values |
| `--dir <path...>` | `None` *(all dates)* | Only scan specific existing `DDMMYY[_Weekday]` date folder(s) or `<archive>/<DDMMYY[_Weekday]>/<station>` subdirectories in Step 1 (`organize`) |
| `-v, --verbose` | `false` | Enable debug logging for schedule extraction |

### 5. `daily` — Daily Organize, Convert & Collect WAVs

Automates the daily workflow **non-destructively** across **all missing archive days** (default when no directories are passed) or **explicit date folders** (`DDMMYY[_Weekday]`), running multiple days in parallel (`ThreadPoolExecutor`) with a **60-second heartbeat log** (`[daily heartbeat]`):

1. **Auto-discovery & schedule skip (default when no `day` is passed):** Scans the entire `archive_dir` for valid `DDMMYY[_Weekday]` folders and compares each `(day, station)` against existing `web/data/<station>.json` schedules (`output_web_dir`). Any `(day, station)` that already has schedule slots is skipped (unless `--force` is passed).
2. Runs `organize --dir <day> --program <program> --copy-only` restricted to only the missing station(s) for each day while **retaining all original source MP3 files unchanged**.
3. Converts only that day's extracted `--program` MP3s (`*_<DDMMYY>_*.mp3`) directly to 16 kHz mono WAVs (`*_16k.wav`) inside `<archive>/../fm_schedules/_wav/<station>/` (thread-safe across parallel days).
4. Prints a **Final Status: Folders Needing Colab Script** summary listing every station WAV folder path, WAV count, and date tags ready for Colab (`collab_daily_merged_pipeline.ipynb`).

```bash
# Default: scan entire archive vs web/data/*.json and preview all missing days/stations (dry-run)
taranga daily

# Default with --apply: process all missing (day, station) folders in parallel + show Colab-ready folders
taranga daily --apply

# Process specific day folders in parallel (still skips already-covered stations unless --force is passed)
taranga daily 041226_Friday 051226_Saturday 061226_Sunday --workers 4 --apply

# Force re-conversion of an already-covered day
taranga daily 041226_Friday --force --apply

# Filter to specific station(s) or a different program folder
taranga daily --station AIR_Mysuru --program Schedule --apply
```

| Option | Default | Description |
|--------|---------|-------------|
| `day` *(positional, 0+)* | auto-scan entire `archive_dir` | Optional date folder names (`011226_Tuesday 021226_Wednesday`) or full paths; omit to auto-detect all missing `(day, station)` pairs against `web/data/*.json` |
| `--workers <N>` | `min(4, cpu_count)` | Max parallel day workers when multiple directories are processed (`1` = sequential) |
| `--force` | `false` | Re-organize and convert WAVs even if `web/data/<station>.json` already has schedule data for that day |
| `--schedule-data-dir <path>` | config `output_web_dir` (`web/data`) | Directory with per-station schedule JSONs used to skip already-covered days |
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `--schedule <path>` | from config | Override `schedule.json` path |
| `--archive <path>` | from `day` parent or config | Override source `fm_archive` root directory |
| `--output <path>` | `<archive>/organized` | Override organized MP3 output directory |
| `--program <name>` | `Schedule` | Program folder name to convert to WAV and move |
| `--wav-dir <path>` | `<archive>/../fm_schedules/_wav` | Destination WAV root directory |
| `--station <name...>` | `None` *(all scheduled)* | Filter to specific station(s) |
| `--apply` | `false` | Execute organize, WAV conversion, and move (omit for dry-run) |
| `--strict-warnings` | `false` | Abort `--apply` if warning-level conflicts exist in `organize` |
| `--json-report <path>` | `None` | Write organize plan JSON report |

### 6. `pull` — Pull Previous-Day Archives from OCI Ampere

Safely moves completed **previous-day** FM archive folders from the OCI Ampere streaming server (`colorcode-vm:/data/hdd/code/scraper/fm_archive/`) into your local Ubuntu archive (`/home/sptr/code/scraper/fm_archive`) and deletes remote source files **only after** checksum-verified transfer succeeds:

- **Active-day protection:** Queries the remote server's current date and uses `cutoff = min(remote_today, local_today)`. Only date folders strictly older than `cutoff` (e.g., `061226/` when today is `071226`) are eligible; today's active streaming directory is always skipped (and rejected even if passed to `--date`).
- **Directory-level output by default:** Dry-run shows a clean per-station directory summary (file counts & total size per folder) and `--apply` shows a single overall progress bar + transfer stats. Pass `-v` / `--verbose` to display per-file transfer details and the exact `rsync` command.
- **Verified move + empty-dir cleanup:** With `--apply`, runs `rsync -av --partial --remove-source-files --info=progress2` (rsync always verifies every transferred file with a whole-file checksum before removing its remote source, and `/tmp/taranga-pull.lock` prevents overlapping cron runs), then deletes empty remote subdirectories and the empty remote day folder via `find <day_dir> -depth -type d -empty -delete` only when `rsync` exits `0`. Pass `--checksum` only if you also want pre-transfer hashing of already-existing destination files.
- **Weekday folder normalization:** Remote `DDMMYY` folders (e.g., `061226`) are automatically mapped to local `DDMMYY_Weekday` (e.g., `061226_Sunday`) unless an existing compact `061226` folder is already present or `--no-normalize-weekday` is passed.

```bash
# Dry-run preview (shows eligible previous-day folders and skips today's active folder)
taranga pull

# Execute verified move & delete remote files + empty dirs
taranga pull --apply

# Copy without deleting remote files (copy-only backup)
taranga pull --keep-remote --apply

# Pull only a specific previous day or specific station(s), with bandwidth cap
taranga pull --date 061226 --station AIR_Mysuru AIR_Dharwad --bwlimit 5000 --apply

# Override SSH host or archive paths via CLI
taranga pull --host colorcode-vm --remote-dir /data/hdd/code/scraper/fm_archive --local-dir /home/sptr/code/scraper/fm_archive --apply
```

| Option | Default | Description |
|--------|---------|-------------|
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `--host <ssh_host>` | `colorcode-vm` | Remote SSH host alias or `user@host` (overrides `remote_pull.ssh_host`) |
| `--remote-dir <path>` | `/data/hdd/code/scraper/fm_archive` | Remote FM archive root directory |
| `--local-dir <path>` | `organizer.archive_dir` | Local Ubuntu FM archive root directory |
| `--date <DDMMYY...>` | `None` *(all past days)* | Restrict to specific previous day(s) (`061226`, `061226_Sunday`, or `2026-12-06`); today/future dates are rejected |
| `--station <name...>` | `None` *(all stations)* | Restrict transfer to specific station subdirectory(ies) |
| `--apply` | `false` | Execute transfer and delete verified remote sources (omit for dry-run) |
| `--keep-remote` | `false` | Copy without deleting remote files |
| `--checksum` | `false` | Enable `rsync --checksum` pre-transfer scan against existing local files (slower on remote HDDs) |
| `--no-checksum` | `true` *(default)* | Disable pre-transfer `--checksum` scan (`rsync` still checksum-verifies every transferred file end-to-end) |
| `--no-normalize-weekday` | `false` | Keep remote `DDMMYY` folder names verbatim instead of `DDMMYY_Weekday` |
| `--bwlimit <KB/s>` | `None` *(unlimited)* | Optional `rsync` bandwidth limit in KB/s |
| `-v, --verbose` | `false` | Show per-file transfer details and underlying `rsync` command (default shows directory-level summary) |

### 7. `completion` — Shell Tab Completion

Generates zero-dependency shell tab-completion scripts for `bash` (default), `zsh`, and `fish`, including subcommands, all flags, directory/file paths, and dynamic `--station` names read from `schedule.json` (respecting `--schedule` / `--config` if already on the command line).

```bash
# Enable persistently (writes to ~/.bashrc, ~/.zshrc, or ~/.config/fish/completions/taranga.fish)
taranga completion bash --install
taranga completion zsh --install
taranga completion fish --install

# Or enable for the current session only:
eval "$(taranga completion bash)"   # Bash
eval "$(taranga completion zsh)"    # Zsh
taranga completion fish | source    # Fish
```

### 8. `server` — Web UI Server

Starts, stops, or checks the status of the local FM schedule web UI server (default port `8069`), with `/archive/` MP3 HTTP Range seeking.

```bash
# Start in background on default port 8069 (uses organizer.archive_dir from config.json)
taranga server start

# Start on a custom port or foreground
taranga server start --port 8069 --archive-dir /home/sptr/code/scraper/fm_archive
taranga server start --foreground

# Check status or stop the background server
taranga server status
taranga server stop
```

| Option | Default | Description |
|--------|---------|-------------|
| `action` *(positional)* | *(required)* | `start`, `stop`, or `status` |
| `--config <path>` | `./config.json` *(if present)* | Path to unified `config.json` |
| `--port <int>` | `8069` | HTTP port to bind |
| `--archive-dir <path>` | `organizer.archive_dir` | Archive root directory for `/archive/` MP3 streaming |
| `--web-dir <path>` | auto-detected `web/` | Directory containing `index.html` |
| `--foreground` | `false` | Run in the foreground instead of detaching (recommended for `systemd`) |

#### Auto-Start on Boot (`systemd --user` with `Linger=yes`)

To start the web UI automatically when Ubuntu boots (even before login), enable linger once (`loginctl enable-linger $USER`) and install `~/.config/systemd/user/taranga.service`:

```ini
[Unit]
Description=FM Radio Schedule Web UI & Archive Server (taranga)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=/home/sptr/code/scraper/kannada_translate_schedule
Environment=FM_ORGANIZER_SYSTEMD_UNIT=taranga.service
ExecStart=/home/sptr/.local/bin/taranga server start --foreground --port 8069
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
```

```bash
systemctl --user daemon-reload
systemctl --user enable --now taranga.service
systemctl --user status taranga.service
journalctl --user -u taranga.service -f
```

### 9. `status` — Inspect Active Config, Directories & Schedule Lookup

Prints the resolved `config.json`, `schedule.json` (with scheduled/skipped stations), `archive_dir` (with day-folder count), `organized` and `daily` WAV directories, `extract-schedule` transcript lookup source (with `.extract_cache.json` `config_hash` status and per-station `clean_kannada`, `english`, `romanized`, `raw [ignored]` counts + cached vs pending status), `remote_pull` settings, and web server status. Running bare `taranga` with no arguments also invokes `taranga status`.

```bash
taranga
taranga status
taranga status --config /path/to/config.json
```

---

## Daily Automation Script (`process_daily_fm.sh`)

[`process_daily_fm.sh`](process_daily_fm.sh) automates the daily workflow for a single date folder (e.g., `/home/sptr/code/scraper/fm_archive/011226_Tuesday`):

1. Runs `taranga organize --apply --dir <day>` to extract scheduled programs per station.
2. Runs `taranga convert-wav` on each station's extracted `Schedule/` folder.
3. Moves the converted `*_16k.wav` files for that day into `<archive>/../fm_schedules/_wav/<station>/` (e.g., `wav_011226_Tuesday/wav_VB_Kannada/`, `wav_011226_Tuesday/wav_AIR_Mysuru/`, `wav_011226_Tuesday/wav_AIR_Dharwad/`).

```bash
# Process a specific day directory
./process_daily_fm.sh /home/sptr/code/scraper/fm_archive/011226_Tuesday

# Or pass just the date folder name (uses ARCHIVE_ROOT, default /home/sptr/code/scraper/fm_archive)
./process_daily_fm.sh 011226_Tuesday

# Preview organize step without modifying or converting files
./process_daily_fm.sh 011226_Tuesday --dry-run

# Default to today's date folder ($(date +%d%m%y_%A))
./process_daily_fm.sh
```

---

## Conflict & Notice Codes

| Code | Severity | Meaning |
|------|----------|---------|
| `OVERLAPPING_PROGRAMS` | `ERROR` | Two `program_schedule` entries for the same station overlap (blocks `--apply`) |
| `MIDNIGHT_CROSSING_SCHEDULE` | `ERROR` | A `program_time` crosses midnight (blocks `--apply`) |
| `INVALID_PROGRAM_ENTRY` | `ERROR` | Program entry is missing `program_name` or `program_time` (blocks `--apply`) |
| `OUTPUT_PATH_COLLISION` | `ERROR` | Multiple extractions resolve to the same output file (blocks `--apply`) |
| `SCHEDULE_IN_PAUSE_TIME` | `WARNING` | Scheduled program overlaps `pause_time`; audio may be missing or partial |
| `CORRUPT_OR_EMPTY_SOURCE` | `WARNING` | File is 0 bytes or unreadable by `ffprobe`; deleted during `--apply` |
| `SOURCE_OVERLAP` | `WARNING` | Consecutive source files overlap by more than `--tolerance-sec` |
| `PARTIAL_COVERAGE` | `WARNING` | Available source audio covers less than the full scheduled duration |
| `DATE_MISMATCH` | `WARNING` | Date parsed from filename differs from its parent date directory |
| `UNRECOGNIZED_FILENAME` | `WARNING` | MP3 filename does not match a supported timestamp pattern |
| `STATION_NOT_SCHEDULED` | `WARNING` | A station requested via `--station` / `organizer.stations` has no `program_schedule` in `schedule.json` |
| `CLOCK_BOUNDARY_ADJUSTED` | `INFO` | Shifted a minute-truncated chunk start time to account for prior segment spill |
| `NONSTANDARD_FILENAME` | `INFO` | File matched a legacy or alternate timestamp filename format |
| `NESTED_SUBDIR_FILE` | `INFO` | File was discovered inside a nested subdirectory |

---

## Future Enhancements

See the project-wide [Future Enhancements](../README.md#future-enhancements) section in the root `README.md`.

---

## Development & Testing

```bash
# Run unit and FFmpeg integration tests
pytest -v

# Run linter
ruff check .
```

### Project Structure

```text
taranga/
├── pyproject.toml             # Package metadata, CLI entrypoint, pytest & ruff config
├── config.example.json        # Example configuration (copy to config.json)
├── schedule.json              # Sample/station schedule configuration
├── process_daily_fm.sh        # Daily automation: organize -> convert-wav -> wav_<day>/wav_<station>/
├── README.md
├── taranga/
│   ├── __init__.py
│   ├── __main__.py            # Allows `python -m taranga`
│   ├── cli.py                 # CLI argument parsing & main workflow
│   ├── completion.py          # Shell tab-completion generator (bash/zsh/fish) & station lookup
│   ├── config.py              # config.json loader & path resolution
│   ├── models.py              # Dataclasses & enums (ProgramSlot, SourceChunk, OrganizePlan, Conflict)
│   ├── schedule.py            # schedule.json loader & overlap validation
│   ├── scanner.py             # Archive traversal, filename parsing, parallel ffprobe & duration cache
│   ├── planner.py             # Timeline alignment, extraction planning & source impact calculation
│   ├── remote_pull.py         # OCI Ampere -> Ubuntu previous-day verified rsync move & remote cleanup
│   ├── audio.py               # FFprobe & parallel FFmpeg wrappers (probe, crop, concat, 16kHz WAV conversion)
│   ├── schedule_extractor.py  # Trilingual ASR transcript parser, incremental .extract_cache.json & JSON exporter
│   ├── server.py              # Web UI HTTP server (port 8069) & start/stop/status manager
│   └── executor.py            # Report formatting, JSON export & parallel copy-only / `--apply` execution
└── tests/
    ├── test_organizer.py      # Archive organizer unit & FFmpeg integration tests
    └── test_unified_app.py    # Unified CLI, WAV converter, schedule extractor & pipeline tests
```
