"""Unified CLI entrypoint for Taranga, WAV Converter, and Schedule Extractor."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime
from pathlib import Path

from .audio import convert_directory_mp3_to_wav, convert_mp3_to_wav
from .completion import (
    SUPPORTED_SHELLS,
    generate_completion_script,
    get_station_candidates,
    install_completion,
)
from .config import AppConfig, find_default_config_path, load_app_config
from .executor import apply_plan, format_plan_report, plan_to_dict
from .glossary import build_glossary_from_directory
from .slot_learner import learn_slots_to_station_config
from .models import Conflict, ConflictSeverity, ProgramSlot, StationSchedule
from .planner import create_plan
from .remote_pull import parse_requested_date, pull_remote_archive
from .scanner import parse_date_dir, scan_station_archive
from .schedule import load_schedules, parse_time_range
from .schedule_extractor import (
    EXTRACT_CACHE_FILENAME,
    collect_input_files,
    compute_extractor_config_hash,
    inspect_station_cache,
    load_extract_cache,
    run_schedule_extraction,
    summarize_transcript_files,
)
from .server import (
    DEFAULT_SERVER_PORT,
    resolve_web_dir,
    server_status,
    start_server,
    stop_server,
)


def _add_organize_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    parser.add_argument(
        "--schedule",
        type=Path,
        default=None,
        help="Path to schedule.json (overrides config).",
    )
    parser.add_argument(
        "--archive",
        type=Path,
        default=None,
        help="Path to source fm_archive root directory (overrides config).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Destination output root directory (default: <archive>/organized, overrides config).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute file moves, splits, merges, and deletions. Without --apply, runs as dry-run.",
    )
    parser.add_argument(
        "--tolerance-sec",
        type=float,
        default=None,
        help="Boundary tolerance in seconds for matching whole files / gaps (default: 2.0).",
    )
    parser.add_argument(
        "--min-remainder-sec",
        type=float,
        default=None,
        help="Minimum remainder duration in seconds to keep after splitting (default: 5.0).",
    )
    parser.add_argument(
        "--bitrate",
        default=None,
        help="MP3 bitrate when cropping/merging (default: 192k).",
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        default=None,
        help="Audio sample rate in Hz when cropping/merging (default: 44100).",
    )
    parser.add_argument(
        "--channels",
        type=int,
        default=None,
        help="Audio channel count when cropping/merging (default: 2).",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Abort --apply if any warning-level conflicts are present.",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Optional path to write full dry-run/plan JSON report.",
    )
    parser.add_argument(
        "--station",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Only scan and organize the specified station(s). "
            "Accepts multiple names, repeated --station flags, or comma-separated values."
        ),
    )
    parser.add_argument(
        "--dir",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Only scan specific date folder(s) (e.g. 151126_Sunday or /path/to/fm_archive/151126_Sunday) "
            "or station-inside-date folder(s) (e.g. /path/to/fm_archive/151126_Sunday/AIR_Dharwad)."
        ),
    )
    parser.add_argument(
        "--program",
        default=None,
        help="Only extract the specified program_name (e.g. Schedule), or output folder name when using --time (default: Clip).",
    )
    parser.add_argument(
        "--time",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Extract ad-hoc time range(s) (HHMM:HHMM or HHMMSS:HHMMSS, e.g. 1200:1230) "
            "for --station across all archive date folders (or --dir) without editing schedule.json."
        ),
    )
    parser.add_argument(
        "--modify-sources",
        action="store_true",
        help=(
            "Move, split, or delete original source MP3 files in the archive "
            "(default is copy-only, leaving original files untouched)."
        ),
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite target output MP3 files if they already exist (default skips existing files).",
    )


def _add_convert_wav_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "input_dir",
        nargs="?",
        type=Path,
        default=None,
        help="Directory containing .mp3 files (overrides config).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        default=None,
        help="Directory to write *_16k.wav files (default: <input_dir>/wav).",
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        default=None,
        help="Target WAV sample rate in Hz (default: 16000).",
    )
    parser.add_argument(
        "--channels",
        type=int,
        default=None,
        help="Target WAV channel count (default: 1).",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Recursively scan subdirectories for .mp3 files and mirror relative paths.",
    )


def _add_extract_schedule_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    parser.add_argument(
        "-i",
        "--input",
        dest="input_path",
        type=Path,
        default=None,
        help="Path to a Kannada transcript .txt file or directory of .txt files.",
    )
    parser.add_argument(
        "--output-json",
        type=Path,
        default=None,
        help="Output JSON path for extracted schedule (overrides config).",
    )
    parser.add_argument(
        "--output-web-dir",
        type=Path,
        default=None,
        help="Output directory for multi-station web JSONs (overrides config).",
    )
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=None,
        help="Path to fm_archive directory to check MP3 presence for scheduled programs.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ignore .extract_cache.json and re-parse all selected stations from scratch.",
    )
    parser.add_argument(
        "--recheck-archive",
        action="store_true",
        help="Re-scan MP3 archive coverage even for stations whose transcripts have not changed.",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--translate",
        action="store_true",
        help="Currently disabled (retained for CLI compatibility).",
    )
    group.add_argument(
        "--timestamps-only",
        action="store_true",
        help="Capture timestamps and Kannada segments only without translating.",
    )
    parser.add_argument(
        "--station",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Only extract schedule for the specified station(s) in multi-station mode. "
            "Accepts multiple names, repeated --station flags, or comma-separated values."
        ),
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable detailed debug logging to the console.",
    )


def _add_pipeline_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute archive organization changes. Without --apply, organize runs as dry-run.",
    )
    parser.add_argument(
        "--skip-organize",
        action="store_true",
        help="Skip Step 1 (FM archive organization).",
    )
    parser.add_argument(
        "--skip-wav",
        action="store_true",
        help="Skip Step 2 (MP3-to-16kHz-WAV conversion).",
    )
    parser.add_argument(
        "--skip-extract",
        action="store_true",
        help="Skip Step 3 (Kannada schedule extraction).",
    )
    parser.add_argument(
        "--schedule",
        type=Path,
        default=None,
        help="Path to broadcast schedule.json for archive organizer (overrides config).",
    )
    parser.add_argument(
        "--archive",
        type=Path,
        default=None,
        help="Path to source fm_archive root directory (overrides config).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Organized MP3 output root directory (overrides config).",
    )
    parser.add_argument(
        "--wav-input",
        type=Path,
        default=None,
        help="Input directory of MP3s for WAV conversion (default: organized output dir or config).",
    )
    parser.add_argument(
        "--wav-output",
        type=Path,
        default=None,
        help="Output directory for 16kHz WAVs (overrides config).",
    )
    parser.add_argument(
        "--recursive-wav",
        action="store_true",
        help="Recursively convert MP3s to WAVs across station/program folders.",
    )
    parser.add_argument(
        "--transcript-input",
        type=Path,
        default=None,
        help="Transcript .txt file or directory for schedule extraction (overrides config).",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Abort --apply if any warning-level conflicts are present in archive organize.",
    )
    parser.add_argument(
        "--station",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Only scan and organize the specified station(s). "
            "Accepts multiple names, repeated --station flags, or comma-separated values."
        ),
    )
    parser.add_argument(
        "--dir",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Only scan specific date folder(s) (e.g. 151126_Sunday or /path/to/fm_archive/151126_Sunday) "
            "or station-inside-date folder(s) (e.g. /path/to/fm_archive/151126_Sunday/AIR_Dharwad)."
        ),
    )
    parser.add_argument(
        "--program",
        default=None,
        help="Only extract the specified program_name (e.g. Schedule), or output folder name when using --time (default: Clip).",
    )
    parser.add_argument(
        "--time",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Extract ad-hoc time range(s) (HHMM:HHMM or HHMMSS:HHMMSS, e.g. 1200:1230) "
            "for --station across all archive date folders (or --dir) without editing schedule.json."
        ),
    )
    parser.add_argument(
        "--modify-sources",
        action="store_true",
        help=(
            "Move, split, or delete original source MP3 files in the archive "
            "(default is copy-only, leaving original files untouched)."
        ),
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite target output MP3 files if they already exist (default skips existing files).",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Optional path to write full organize dry-run/plan JSON report.",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable detailed debug logging during schedule extraction.",
    )


def _add_daily_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "day",
        nargs="*",
        default=None,
        help=(
            "Optional date folder names (e.g. 011226_Tuesday 021226_Wednesday) or full paths. "
            "When omitted, scans the entire archive directory against existing web/data schedules "
            "and processes all missing (day, station) folders in parallel."
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=None,
        help="Max parallel day workers when multiple directories are processed (default: min(4, cpu_count)).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Re-organize and convert WAVs even if web/data/<station>.json already has schedule data for that day.",
    )
    parser.add_argument(
        "--schedule-data-dir",
        type=Path,
        default=None,
        help="Directory with per-station schedule JSONs used to skip already-covered days (default: config output_web_dir).",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    parser.add_argument(
        "--schedule",
        type=Path,
        default=None,
        help="Path to schedule.json (overrides config).",
    )
    parser.add_argument(
        "--archive",
        type=Path,
        default=None,
        help="Path to source fm_archive root directory (overrides config).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=None,
        help="Organized MP3 output root directory (default: <archive>/organized).",
    )
    parser.add_argument(
        "--program",
        default="Schedule",
        help="Program folder name to convert to WAV and move (default: Schedule).",
    )
    parser.add_argument(
        "--wav-dir",
        type=Path,
        default=None,
        help="Destination WAV root directory (default: <archive>/../fm_schedules/_wav).",
    )
    parser.add_argument(
        "--station",
        nargs="+",
        action="append",
        default=None,
        help="Optional station filter (space-separated, repeated, or comma-separated).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute organize, WAV conversion, and move. Without --apply, runs organize as dry-run.",
    )
    parser.add_argument(
        "--strict-warnings",
        action="store_true",
        help="Abort --apply if any warning-level conflicts exist in organize.",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing extracted MP3 files (default skips existing files).",
    )
    parser.add_argument(
        "--json-report",
        type=Path,
        default=None,
        help="Optional path to write organize plan JSON report.",
    )


def _add_pull_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Remote SSH host alias or user@host (default: remote_pull.ssh_host from config.json).",
    )
    parser.add_argument(
        "--remote-dir",
        default=None,
        help="Remote FM archive root directory (default: remote_pull.remote_archive_dir from config.json).",
    )
    parser.add_argument(
        "--local-dir",
        type=Path,
        default=None,
        help="Local FM archive root directory (default: remote_pull.local_archive_dir or organizer.archive_dir).",
    )
    parser.add_argument(
        "--date",
        nargs="+",
        action="append",
        default=None,
        help=(
            "Optional previous-day filter(s) in DDMMYY, DDMMYY_Weekday, or YYYY-MM-DD "
            "(today and future dates are always rejected for safety)."
        ),
    )
    parser.add_argument(
        "--station",
        nargs="+",
        action="append",
        default=None,
        help="Optional station filter(s) (space-separated, repeated, or comma-separated).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Execute transfer and delete verified remote files. Without --apply, runs as dry-run.",
    )
    parser.add_argument(
        "--keep-remote",
        action="store_true",
        help="Copy files without deleting remote sources (overrides remote_pull.delete_remote).",
    )
    checksum_group = parser.add_mutually_exclusive_group()
    checksum_group.add_argument(
        "--checksum",
        action="store_true",
        help="Enable rsync --checksum pre-transfer scan on already-existing destination files (slower on remote HDDs).",
    )
    checksum_group.add_argument(
        "--no-checksum",
        action="store_true",
        help="Disable rsync --checksum pre-transfer scan (default; rsync still verifies every transferred file end-to-end).",
    )
    parser.add_argument(
        "--no-normalize-weekday",
        action="store_true",
        help="Keep remote folder names verbatim (e.g. 061226) instead of normalizing to DDMMYY_Weekday (e.g. 061226_Sunday).",
    )
    parser.add_argument(
        "--bwlimit",
        type=int,
        default=None,
        help="Optional rsync bandwidth limit in KB/s (e.g. 5000).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Show per-file transfer details and underlying rsync command (default shows directory-level summary).",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="taranga",
        description=(
            "Unified FM radio archive tool: organize MP3 recordings, "
            "convert MP3s to 16 kHz mono WAVs via ffmpeg, and extract Kannada schedules."
        ),
    )
    subparsers = parser.add_subparsers(dest="command", required=False)

    organize_parser = subparsers.add_parser(
        "organize",
        help="Organize FM archive MP3 files according to program_schedule in schedule.json.",
    )
    _add_organize_args(organize_parser)

    wav_parser = subparsers.add_parser(
        "convert-wav",
        help="Convert MP3 files to 16 kHz mono PCM WAV files using ffmpeg.",
    )
    _add_convert_wav_args(wav_parser)

    extract_parser = subparsers.add_parser(
        "extract-schedule",
        help="Extract Kannada radio schedule timestamps from ASR transcript .txt files.",
    )
    _add_extract_schedule_args(extract_parser)

    pipeline_parser = subparsers.add_parser(
        "pipeline",
        help="Run organize -> convert-wav -> extract-schedule end-to-end.",
    )
    _add_pipeline_args(pipeline_parser)

    daily_parser = subparsers.add_parser(
        "daily",
        help="Organize a day's folder, convert extracted program MP3s to WAV, and move into fm_schedules/_wav/<station>/.",
    )
    _add_daily_args(daily_parser)

    pull_parser = subparsers.add_parser(
        "pull",
        help="Move completed previous-day archive folders from OCI Ampere to local Ubuntu and delete verified remote sources.",
    )
    _add_pull_args(pull_parser)

    server_parser = subparsers.add_parser(
        "server",
        help="Start, stop, or check status of the FM schedule web UI server (default port: 8069).",
    )
    server_parser.add_argument(
        "action",
        choices=("start", "stop", "status"),
        help="Server action: start, stop, or status.",
    )
    server_parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    server_parser.add_argument(
        "--port",
        type=int,
        default=DEFAULT_SERVER_PORT,
        help=f"HTTP port (default: {DEFAULT_SERVER_PORT}).",
    )
    server_parser.add_argument(
        "--archive-dir",
        type=Path,
        default=None,
        help="Archive root directory for /archive/ MP3 streaming (overrides config).",
    )
    server_parser.add_argument(
        "--web-dir",
        type=Path,
        default=None,
        help="Path to web/ directory containing index.html.",
    )
    server_parser.add_argument(
        "--foreground",
        action="store_true",
        help="Run the server in the foreground instead of detaching.",
    )

    status_parser = subparsers.add_parser(
        "status",
        help="Show current config, resolved directories, schedule lookup files, and server status.",
    )
    status_parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )

    glossary_parser = subparsers.add_parser(
        "build-glossary",
        help="Scan Kannada .txt transcripts and export top frequent words to glossary.json.",
    )
    glossary_parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    glossary_parser.add_argument(
        "-i",
        "--input",
        dest="input_dir",
        action="append",
        type=Path,
        required=True,
        help="Directory (or single .txt file) containing Kannada transcripts; pass multiple times to combine folders (deduplicated by filename).",
    )
    glossary_parser.add_argument(
        "-f",
        "--min-frequency",
        "--min-count",
        dest="min_frequency",
        type=int,
        default=50,
        help="Minimum occurrences required to include a word in glossary (default: 50).",
    )
    glossary_parser.add_argument(
        "-n",
        "--top-n",
        type=int,
        default=None,
        help="Optional maximum cap on glossary size (default: unlimited above --min-frequency).",
    )
    glossary_parser.add_argument(
        "--min-length",
        type=int,
        default=3,
        help="Minimum Kannada character length per word (default: 3).",
    )
    glossary_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=Path("glossary.json"),
        help="Output JSON path (default: glossary.json).",
    )
    glossary_parser.add_argument(
        "--merge",
        action="store_true",
        help="Merge word counts into an existing glossary.json if it already exists.",
    )
    glossary_parser.add_argument(
        "--station-config",
        type=Path,
        default=Path("station_config.json"),
        help="Optional station_config.json whose regular_slots/weekly_slots titles are added to manual_words (default: ./station_config.json if present).",
    )

    learn_parser = subparsers.add_parser(
        "learn-slots",
        help="Auto-discover daily regular_slots & weekly_slots from clean Kannada transcripts and update station_config.json.",
    )
    learn_parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to unified config.json (auto-loads ./config.json if present).",
    )
    learn_parser.add_argument(
        "-i",
        "--input",
        dest="input_dir",
        action="append",
        type=Path,
        required=True,
        help="Directory containing *_clean_kannada.txt files (pass multiple times to combine stations/folders).",
    )
    learn_parser.add_argument(
        "-s",
        "--station-config",
        type=Path,
        default=Path("station_config.json"),
        help="Path to station_config.json to update (default: station_config.json).",
    )
    learn_parser.add_argument(
        "--min-daily-count",
        type=int,
        default=3,
        help="Minimum distinct dates a slot must appear to qualify as a daily regular_slot (default: 3).",
    )
    learn_parser.add_argument(
        "--min-daily-ratio",
        type=float,
        default=0.45,
        help="Minimum fraction of a station's dates a slot must appear on (default: 0.45).",
    )
    learn_parser.add_argument(
        "--min-weekly-count",
        type=int,
        default=2,
        help="Minimum occurrences on the same weekday to qualify as a weekly_slot (default: 2).",
    )
    learn_parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite existing regular_slots / weekly_slots entries in station_config.json.",
    )

    completion_parser = subparsers.add_parser(
        "completion",
        help="Print shell tab-completion script (bash, zsh, fish).",
    )
    completion_parser.add_argument(
        "shell",
        nargs="?",
        choices=SUPPORTED_SHELLS,
        default="bash",
        help="Target shell (default: bash).",
    )
    completion_parser.add_argument(
        "--install",
        action="store_true",
        help="Persistently enable completion in your shell rc/completions file (~/.bashrc, ~/.zshrc, or fish completions).",
    )

    complete_stations_parser = subparsers.add_parser("__complete-stations")
    complete_stations_parser.add_argument("--schedule", type=Path, default=None)
    complete_stations_parser.add_argument("--config", type=Path, default=None)

    return parser


def _resolve_selected_stations(
    raw_cli_stations: list[list[str]] | None,
    cfg_stations: tuple[str, ...],
) -> list[str]:
    """Normalize --station CLI arguments (or config stations) into an ordered unique list."""
    raw_items: list[str] = []
    if raw_cli_stations:
        for group in raw_cli_stations:
            for item in group:
                raw_items.extend(part.strip() for part in item.split(","))
    elif cfg_stations:
        raw_items.extend(cfg_stations)

    selected: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        if item and item not in seen:
            seen.add(item)
            selected.append(item)
    return selected


def _resolve_target_dirs(
    raw_cli_dirs: list[list[str]] | None,
    *,
    explicit_archive: Path | None = None,
    default_archive: Path | None = None,
) -> tuple[set[date] | None, Path | None, list[str]]:
    """Resolve and strictly validate --dir entries.

    Each entry must resolve to an existing directory matching either:
      - A date folder: <archive>/<DDMMYY[_Weekday]> (or its name relative to --archive)
      - A station subdir inside a date folder: <archive>/<DDMMYY[_Weekday]>/<station>
    """
    if not raw_cli_dirs:
        return None, None, []

    target_dates: set[date] = set()
    inferred_archive: Path | None = None
    inferred_stations: list[str] = []
    base_archive = explicit_archive if explicit_archive is not None else default_archive

    for group in raw_cli_dirs:
        for raw_entry in group:
            p = Path(raw_entry)
            if p.is_absolute() or len(p.parts) > 1 or p.exists():
                resolved_p = p.resolve()
            elif base_archive is not None:
                resolved_p = (base_archive / p).resolve()
            else:
                resolved_p = p.resolve()

            if not resolved_p.is_dir():
                raise ValueError(
                    f"--dir path does not exist or is not a directory: {resolved_p}"
                )

            rec_date = parse_date_dir(resolved_p.name)
            if rec_date is not None:
                entry_archive = resolved_p.parent
                target_dates.add(rec_date)
            else:
                parent_date = parse_date_dir(resolved_p.parent.name)
                if parent_date is None:
                    raise ValueError(
                        f"Invalid --dir {resolved_p}: must be a DDMMYY[_Weekday] date folder "
                        "or a <DDMMYY[_Weekday]>/<station> subdirectory."
                    )
                entry_archive = resolved_p.parent.parent
                target_dates.add(parent_date)
                if resolved_p.name not in inferred_stations:
                    inferred_stations.append(resolved_p.name)

            if explicit_archive is not None and entry_archive != explicit_archive.resolve():
                raise ValueError(
                    f"--dir {resolved_p} does not belong to --archive {explicit_archive.resolve()}"
                )
            if inferred_archive is not None and entry_archive != inferred_archive:
                raise ValueError(
                    f"--dir entries span multiple archive roots: {inferred_archive} and {entry_archive}"
                )
            inferred_archive = entry_archive

    return target_dates, inferred_archive, inferred_stations


def _run_organize(args: argparse.Namespace, app_cfg: AppConfig) -> tuple[int, Path]:
    cfg = app_cfg.organizer
    schedule_path = args.schedule if args.schedule is not None else cfg.schedule_path
    if args.schedule is None and not schedule_path.is_file():
        bundled_schedule = Path(__file__).resolve().parent.parent / "schedule.json"
        if bundled_schedule.is_file():
            schedule_path = bundled_schedule
    try:
        target_dates, inferred_archive, inferred_stations = _resolve_target_dirs(
            getattr(args, "dir", None),
            explicit_archive=args.archive,
            default_archive=cfg.archive_dir,
        )
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1, cfg.resolved_output_dir

    if args.archive is not None:
        archive_root = args.archive
    elif inferred_archive is not None:
        archive_root = inferred_archive
    else:
        archive_root = cfg.archive_dir

    if args.output is not None:
        output_root = args.output
    elif cfg.output_dir is not None:
        output_root = cfg.output_dir
    else:
        output_root = archive_root / "organized"

    tolerance_sec = (
        getattr(args, "tolerance_sec", None)
        if getattr(args, "tolerance_sec", None) is not None
        else cfg.tolerance_sec
    )
    min_remainder_sec = (
        getattr(args, "min_remainder_sec", None)
        if getattr(args, "min_remainder_sec", None) is not None
        else cfg.min_remainder_sec
    )
    bitrate = (
        getattr(args, "bitrate", None)
        if getattr(args, "bitrate", None) is not None
        else cfg.bitrate
    )
    sample_rate = (
        getattr(args, "sample_rate", None)
        if getattr(args, "sample_rate", None) is not None
        else cfg.sample_rate
    )
    channels = (
        getattr(args, "channels", None)
        if getattr(args, "channels", None) is not None
        else cfg.channels
    )
    allow_warnings = False if args.strict_warnings else cfg.allow_warnings
    json_report = args.json_report if args.json_report is not None else cfg.json_report

    selected_stations = _resolve_selected_stations(
        getattr(args, "station", None),
        cfg.stations,
    )
    if inferred_stations:
        if selected_stations and not set(inferred_stations).issubset(set(selected_stations)):
            print(
                f"ERROR: --dir station(s) {inferred_stations} do not match --station {selected_stations}.",
                file=sys.stderr,
            )
            return 1, output_root
        if not selected_stations:
            selected_stations = inferred_stations

    raw_cli_times = getattr(args, "time", None)
    if raw_cli_times:
        if not selected_stations:
            print(
                "ERROR: --time requires --station <name> (or a station --dir).",
                file=sys.stderr,
            )
            return 1, output_root
        adhoc_times: list[str] = []
        for group in raw_cli_times:
            for item in group:
                adhoc_times.extend(part.strip() for part in item.split(",") if part.strip())
        if not adhoc_times:
            print("ERROR: --time requires at least one HHMM:HHMM range.", file=sys.stderr)
            return 1, output_root

        prog_name = getattr(args, "program", None) or "Clip"
        slots: list[ProgramSlot] = []
        for raw_t in adhoc_times:
            try:
                start_sec, end_sec, crosses_midnight = parse_time_range(raw_t)
            except ValueError as exc:
                print(f"ERROR: Invalid --time {raw_t!r}: {exc}", file=sys.stderr)
                return 1, output_root
            if crosses_midnight:
                print(
                    f"ERROR: --time {raw_t!r} crosses midnight (not supported).",
                    file=sys.stderr,
                )
                return 1, output_root
            slots.append(
                ProgramSlot(
                    program_name=prog_name,
                    raw_time=raw_t,
                    start_sec=start_sec,
                    end_sec=end_sec,
                )
            )
        slots.sort(key=lambda p: (p.start_sec, p.end_sec))
        schedules = {
            st: StationSchedule(name=st, programs=tuple(slots), pause_intervals=())
            for st in selected_stations
        }
        skipped_stations = []
        sched_conflicts = []
    else:
        try:
            schedules, skipped_stations, sched_conflicts = load_schedules(schedule_path)
        except FileNotFoundError:
            print(
                f"ERROR: Schedule file does not exist: {schedule_path}\n"
                "Pass --schedule <path> or set organizer.schedule_path in config.json.",
                file=sys.stderr,
            )
            return 1, output_root

        if selected_stations:
            selected_set = set(selected_stations)
            unselected = [s for s in schedules if s not in selected_set]
            skipped_stations = sorted(set(skipped_stations) | set(unselected))
            schedules = {s: sched for s, sched in schedules.items() if s in selected_set}
            sched_conflicts = [
                c for c in sched_conflicts if not c.station or c.station in selected_set
            ]
            for station in selected_stations:
                if station not in schedules:
                    sched_conflicts.append(
                        Conflict(
                            code="STATION_NOT_SCHEDULED",
                            severity=ConflictSeverity.WARNING,
                            station=station,
                            message=(
                                f"Requested station '{station}' has no program_schedule in "
                                f"{schedule_path.name}."
                            ),
                        )
                    )

        program_filter = getattr(args, "program", None)
        if program_filter:
            filtered_schedules: dict[str, StationSchedule] = {}
            for s, sched in schedules.items():
                matching_progs = tuple(
                    p for p in sched.programs if p.program_name == program_filter
                )
                if matching_progs:
                    filtered_schedules[s] = StationSchedule(
                        name=sched.name,
                        programs=matching_progs,
                        pause_intervals=sched.pause_intervals,
                    )
                else:
                    skipped_stations = sorted(set(skipped_stations) | {s})
            schedules = filtered_schedules
            sched_conflicts = [
                c
                for c in sched_conflicts
                if (not c.station or c.station in schedules)
                and (not c.program_name or c.program_name == program_filter)
            ]

    try:
        chunks_by_day_station, scan_conflicts, archive_unscheduled, corrupt_files = scan_station_archive(
            archive_root,
            set(schedules.keys()),
            output_root,
            target_dates=target_dates,
            progress_interval_sec=60.0,
        )
    except FileNotFoundError as exc:
        print(
            f"ERROR: {exc}\n"
            "Pass --archive <path> or set organizer.archive_dir in config.json.",
            file=sys.stderr,
        )
        return 1, output_root

    all_skipped = sorted(set(skipped_stations) | set(archive_unscheduled))
    plan = create_plan(
        archive_root=archive_root,
        output_root=output_root,
        schedule_path=schedule_path,
        schedules=schedules,
        skipped_stations=all_skipped,
        chunks_by_day_station=chunks_by_day_station,
        initial_conflicts=[*sched_conflicts, *scan_conflicts],
        boundary_tolerance_sec=tolerance_sec,
        min_remainder_sec=min_remainder_sec,
        overwrite=bool(getattr(args, "overwrite", False)),
    )
    plan.corrupt_files = corrupt_files

    copy_only = not bool(getattr(args, "modify_sources", False))
    report = format_plan_report(plan, dry_run=not args.apply, copy_only=copy_only)
    print(report)

    if json_report is not None:
        json_report.parent.mkdir(parents=True, exist_ok=True)
        json_report.write_text(
            json.dumps(plan_to_dict(plan), indent=2) + "\n",
            encoding="utf-8",
        )

    if args.apply:
        try:
            apply_plan(
                plan,
                bitrate=bitrate,
                sample_rate=sample_rate,
                channels=channels,
                allow_warnings=allow_warnings,
                copy_only=copy_only,
            )
        except RuntimeError as exc:
            print(f"\nERROR: {exc}", file=sys.stderr)
            return 1, output_root

    return 0, output_root


def _run_convert_wav(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    wav_cfg = app_cfg.wav_converter
    input_dir = args.input_dir if args.input_dir is not None else wav_cfg.input_dir
    if args.output_dir is not None:
        output_dir = args.output_dir
    elif args.input_dir is not None or wav_cfg.output_dir is None:
        output_dir = input_dir / "wav"
    else:
        output_dir = wav_cfg.output_dir
    sample_rate = args.sample_rate if args.sample_rate is not None else wav_cfg.sample_rate
    channels = args.channels if args.channels is not None else wav_cfg.channels
    recursive = True if args.recursive else wav_cfg.recursive

    try:
        summary = convert_directory_mp3_to_wav(
            input_dir=input_dir,
            output_dir=output_dir,
            sample_rate=sample_rate,
            channels=channels,
            recursive=recursive,
        )
    except (FileNotFoundError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 1 if summary.failed > 0 else 0


def _run_extract_schedule(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    sched_cfg = app_cfg.schedule_extractor
    translate_enabled: bool | None = None
    if args.translate:
        translate_enabled = True
    elif args.timestamps_only:
        translate_enabled = False

    resolved_archive = (
        args.archive_dir
        if args.archive_dir is not None
        else (app_cfg.organizer.archive_dir if app_cfg.organizer.archive_dir.is_dir() else None)
    )

    selected_stations = _resolve_selected_stations(getattr(args, "station", None), ())

    try:
        return run_schedule_extraction(
            sched_cfg,
            input_path=args.input_path,
            output_json=args.output_json,
            output_web_dir=args.output_web_dir,
            archive_dir=resolved_archive,
            stations=selected_stations or None,
            translate_enabled=translate_enabled,
            verbose=True if args.verbose else None,
            force=bool(getattr(args, "force", False)),
            recheck_archive=bool(getattr(args, "recheck_archive", False)),
        )
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def _run_pipeline(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    organized_output = app_cfg.organizer.resolved_output_dir

    if not args.skip_organize:
        print("=== Step 1/3: Organize FM Archive ===")
        rc, organized_output = _run_organize(args, app_cfg)
        if rc != 0:
            return rc

    if not args.skip_wav:
        print("\n=== Step 2/3: Convert MP3s to 16 kHz Mono WAV ===")
        wav_cfg = app_cfg.wav_converter
        wav_input = (
            args.wav_input
            if args.wav_input is not None
            else (organized_output if not args.skip_organize else wav_cfg.input_dir)
        )
        wav_output = (
            args.wav_output
            if args.wav_output is not None
            else (wav_cfg.output_dir if wav_cfg.output_dir is not None else wav_input / "wav")
        )
        recursive = True if (args.recursive_wav or not args.skip_organize) else wav_cfg.recursive

        if not wav_input.is_dir():
            print(f"[pipeline] Skipping WAV conversion (directory not found: {wav_input})")
        else:
            try:
                summary = convert_directory_mp3_to_wav(
                    input_dir=wav_input,
                    output_dir=wav_output,
                    sample_rate=wav_cfg.sample_rate,
                    channels=wav_cfg.channels,
                    recursive=recursive,
                )
                if summary.failed > 0:
                    return 1
            except (FileNotFoundError, RuntimeError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1

    if not args.skip_extract:
        print("\n=== Step 3/3: Extract Kannada Radio Schedule ===")
        sched_cfg = app_cfg.schedule_extractor
        explicit_transcript = args.transcript_input
        configured_dir = sched_cfg.get("input_dir")
        configured_file = sched_cfg.get("input_file")
        candidate = explicit_transcript or (
            Path(configured_dir)
            if configured_dir and Path(configured_dir).exists()
            else (Path(configured_file) if configured_file else None)
        )
        if explicit_transcript is None and (candidate is None or not candidate.exists()):
            print(
                "[pipeline] Skipping schedule extraction "
                "(no transcript .txt input found yet; run ASR first or pass --transcript-input)."
            )
        else:
            try:
                selected_stations = _resolve_selected_stations(getattr(args, "station", None), ())
                rc = run_schedule_extraction(
                    sched_cfg,
                    input_path=explicit_transcript,
                    stations=selected_stations or None,
                    verbose=True if args.verbose else None,
                )
                if rc != 0:
                    return rc
            except (FileNotFoundError, ValueError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 1

    return 0


def _format_elapsed(seconds: float) -> str:
    """Format elapsed seconds as compact human-readable duration (e.g. 1m05s)."""
    total_sec = int(max(0.0, seconds))
    mins, secs = divmod(total_sec, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}h{mins:02d}m{secs:02d}s"
    if mins:
        return f"{mins}m{secs:02d}s"
    return f"{secs}s"


def _resolve_daily_target(
    day_arg: str | None,
    archive_override: Path | None,
    default_archive: Path,
) -> tuple[Path, str, Path]:
    """Resolve a single daily argument into ``(day_dir, day_name, archive_root)``."""
    if day_arg is None:
        day_name = date.today().strftime("%d%m%y_%A")
        archive_root = archive_override if archive_override is not None else default_archive
        return archive_root / day_name, day_name, archive_root

    p = Path(day_arg)
    if p.is_absolute() or len(p.parts) > 1 or p.is_dir():
        day_dir = p.resolve()
        day_name = day_dir.name
        archive_root = archive_override if archive_override is not None else day_dir.parent
        return day_dir, day_name, archive_root

    day_name = day_arg
    archive_root = archive_override if archive_override is not None else default_archive
    return archive_root / day_name, day_name, archive_root


def _load_covered_schedule_dates(
    web_data_dir: Path,
    stations: list[str],
) -> dict[str, set[date]]:
    """Load dates that already have extracted schedule slots per station from web/data/*.json.

    A date ``YYYY-MM-DD`` counts as covered for ``station`` when
    ``<web_data_dir>/<station>.json`` has a non-empty ``days[YYYY-MM-DD]["slots"]`` list.
    """
    covered: dict[str, set[date]] = {st: set() for st in stations}
    if not web_data_dir.is_dir():
        return covered

    for station in stations:
        json_path = web_data_dir / f"{station}.json"
        if not json_path.is_file():
            continue
        try:
            payload = json.loads(json_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        days_obj = payload.get("days")
        if not isinstance(days_obj, dict):
            continue
        for date_key, day_entry in days_obj.items():
            if not isinstance(day_entry, dict):
                continue
            slots = day_entry.get("slots")
            if not isinstance(slots, list) or not slots:
                continue
            try:
                covered[station].add(date.fromisoformat(str(date_key)))
            except ValueError:
                continue
    return covered


def _find_stations_with_mp3s(day_dir: Path, candidate_stations: list[str]) -> list[str]:
    """Return candidate stations that actually have at least one .mp3 recorded in day_dir."""
    present: list[str] = []
    for station in candidate_stations:
        st_dir = day_dir / station
        if st_dir.is_dir() and next(st_dir.rglob("*.mp3"), None) is not None:
            present.append(station)
    return present


def _extract_ddmmyy_from_wav_name(filename: str) -> str | None:
    """Extract DDMMYY date tag from a converted WAV filename like Schedule_061226_0600_16k.wav."""
    m = re.search(r"(?:^|_)(\d{6})_\d{4}", filename)
    return m.group(1) if m else None


def _print_colab_ready_summary(
    wav_day_dir: Path,
    *,
    apply_mode: bool,
    planned_by_station: dict[str, list[str]],
    skipped_days: list[str],
    partially_skipped: list[tuple[str, list[str]]],
) -> None:
    """Print final status listing station WAV folders that need Colab pipeline invocation."""
    print("\n=== Final Status: Folders Needing Colab Script ===", flush=True)
    if skipped_days:
        print(
            f"Skipped (schedule already complete): {len(skipped_days)} day(s) "
            f"[{', '.join(skipped_days[:6])}{'...' if len(skipped_days) > 6 else ''}]",
            flush=True,
        )
    if partially_skipped:
        parts = [f"{d} ({', '.join(sts)})" for d, sts in partially_skipped[:5]]
        suffix = "..." if len(partially_skipped) > 5 else ""
        print(
            f"Skipped stations already in schedule: {'; '.join(parts)}{suffix}",
            flush=True,
        )

    # Scan wav_day_dir/<station> for pending *_16k.wav files waiting for Colab transcription.
    pending_folders: list[tuple[Path, int, list[str]]] = []
    if wav_day_dir.is_dir():
        for st_dir in sorted(p for p in wav_day_dir.iterdir() if p.is_dir()):
            wavs = sorted(st_dir.glob("*.wav"))
            if not wavs:
                continue
            dates_found = sorted(
                {
                    d
                    for w in wavs
                    for d in [_extract_ddmmyy_from_wav_name(w.name)]
                    if d is not None
                }
            )
            pending_folders.append((st_dir, len(wavs), dates_found))

    if pending_folders:
        total_wavs = sum(cnt for _, cnt, _ in pending_folders)
        print(
            f"WAV root ready for Colab ({len(pending_folders)} station folder(s), "
            f"{total_wavs} pending WAV file(s)): {wav_day_dir}",
            flush=True,
        )
        for st_dir, cnt, dates_found in pending_folders:
            date_tag = f" | dates: {', '.join(dates_found)}" if dates_found else ""
            print(f"  - {st_dir} ({cnt} WAV file(s){date_tag})", flush=True)
    else:
        print(f"No pending WAV files currently in {wav_day_dir}.", flush=True)

    if not apply_mode and planned_by_station:
        print(
            "\n[dry-run] Re-run with `--apply` to generate WAVs for these missing station folder(s):",
            flush=True,
        )
        for station in sorted(planned_by_station):
            days_list = planned_by_station[station]
            print(
                f"  - {wav_day_dir / station} ({len(days_list)} missing day(s): {', '.join(days_list)})",
                flush=True,
            )


def _run_single_daily(
    day_dir: Path,
    day_name: str,
    archive_root: Path,
    base_args: argparse.Namespace,
    app_cfg: AppConfig,
    *,
    target_stations: list[str] | None = None,
    status_lock: threading.Lock,
    active_stages: dict[str, str],
) -> tuple[str, int, int]:
    """Execute organize + per-day WAV conversion for one day directory (thread-safe).

    When ``target_stations`` is provided, both organize and WAV conversion are restricted
    to only those stations (skipping stations whose schedule data already exists).

    Returns ``(day_name, return_code, wavs_converted_count)``.
    """
    cfg = app_cfg.organizer
    wav_cfg = app_cfg.wav_converter

    output_root = (
        base_args.output
        if base_args.output is not None
        else (cfg.output_dir if cfg.output_dir is not None else archive_root / "organized")
    )
    wav_day_dir = (
        base_args.wav_dir
        if base_args.wav_dir is not None
        else archive_root.parent / "fm_schedules" / "_wav"
    )
    ddmmyy = day_name.split("_", 1)[0]
    program_name = base_args.program

    # Clone args per worker so parallel day runs never mutate shared Namespace fields.
    day_args = argparse.Namespace(**vars(base_args))
    day_args.archive = archive_root
    day_args.output = output_root
    day_args.dir = [[day_name]]
    day_args.modify_sources = False
    if target_stations is not None:
        day_args.station = [list(target_stations)]

    with status_lock:
        active_stages[day_name] = "organize"

    st_label = f" [{', '.join(target_stations)}]" if target_stations else ""
    print(f"=== [{day_name}]{st_label} Step 1/3: Organize ===", flush=True)
    rc, organized_root = _run_organize(day_args, app_cfg)
    if rc != 0:
        with status_lock:
            active_stages.pop(day_name, None)
        return day_name, rc, 0

    if not day_args.apply:
        print(
            f"\n[daily:{day_name}] Dry-run complete. Pass --apply to execute organize, "
            f"convert '{program_name}' MP3s to WAV, and move them to {wav_day_dir}.",
            flush=True,
        )
        with status_lock:
            active_stages.pop(day_name, None)
        return day_name, 0, 0

    with status_lock:
        active_stages[day_name] = "convert-wav"

    print(
        f"\n=== [{day_name}]{st_label} Step 2/3 & 3/3: Convert '{program_name}' MP3s to WAV -> {wav_day_dir} ===",
        flush=True,
    )
    selected_stations = (
        target_stations
        if target_stations is not None
        else _resolve_selected_stations(getattr(day_args, "station", None), cfg.stations)
    )
    selected_set = set(selected_stations) if selected_stations else None

    if not organized_root.is_dir():
        print(f"[daily:{day_name}] No organized directory found at {organized_root}; nothing to convert.", flush=True)
        with status_lock:
            active_stages.pop(day_name, None)
        return day_name, 0, 0

    wav_day_dir.mkdir(parents=True, exist_ok=True)
    converted_total = 0
    for station_dir in sorted(p for p in organized_root.iterdir() if p.is_dir()):
        station_name = station_dir.name
        if selected_set is not None and station_name not in selected_set:
            continue
        prog_dir = station_dir / program_name
        if not prog_dir.is_dir():
            continue

        mp3s = sorted(prog_dir.glob(f"*_{ddmmyy}_*.mp3"))
        if not mp3s:
            print(f"[skip:{day_name}] No {ddmmyy} MP3s in {prog_dir}", flush=True)
            continue

        # Convert ONLY this day's MP3s directly into wav_day_dir/<station>/ so parallel
        # day workers never collide on a shared wav/ staging directory or re-convert old days.
        wav_dest_dir = wav_day_dir / station_name
        wav_dest_dir.mkdir(parents=True, exist_ok=True)
        print(f"[{day_name} | {station_name}] Converting {len(mp3s)} MP3 file(s)...", flush=True)
        for mp3_path in mp3s:
            dest_file = wav_dest_dir / f"{mp3_path.stem}_16k.wav"
            if dest_file.exists():
                print(f"[skip:{day_name}] {dest_file.name} already exists", flush=True)
                continue
            try:
                dur_sec = convert_mp3_to_wav(
                    mp3_path,
                    dest_file,
                    sample_rate=wav_cfg.sample_rate,
                    channels=wav_cfg.channels,
                )
                print(f"[wav:{day_name}] {mp3_path.name} -> {dest_file} ({dur_sec:.1f}s)", flush=True)
                converted_total += 1
            except (FileNotFoundError, RuntimeError) as exc:
                print(f"ERROR [{day_name} | {station_name}] {mp3_path.name}: {exc}", file=sys.stderr, flush=True)
                with status_lock:
                    active_stages.pop(day_name, None)
                return day_name, 1, converted_total

    print(f"[{day_name}] Done! Created {converted_total} WAV file(s) in {wav_day_dir}", flush=True)
    with status_lock:
        active_stages.pop(day_name, None)
    return day_name, 0, converted_total


def _run_daily(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    cfg = app_cfg.organizer
    sched_cfg = app_cfg.schedule_extractor
    program_name = args.program
    force = bool(getattr(args, "force", False))

    # Load scheduled stations from schedule.json that define the requested program (default: Schedule).
    schedule_path = args.schedule if args.schedule is not None else cfg.schedule_path
    try:
        all_schedules, _, _ = load_schedules(schedule_path)
    except (FileNotFoundError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    requested_stations = _resolve_selected_stations(getattr(args, "station", None), cfg.stations)
    scheduled_for_program = sorted(
        st
        for st, st_sched in all_schedules.items()
        if any(slot.program_name == program_name for slot in st_sched.programs)
        and (not requested_stations or st in requested_stations)
    )
    if not scheduled_for_program:
        print(
            f"ERROR: No stations in {schedule_path} define program {program_name!r}"
            + (f" matching filter {requested_stations}" if requested_stations else "")
            + ".",
            file=sys.stderr,
        )
        return 1

    # Resolve web/data directory holding per-station schedule JSONs for coverage skipping.
    sched_data_override = getattr(args, "schedule_data_dir", None)
    web_data_dir = (
        sched_data_override.expanduser().resolve()
        if sched_data_override is not None
        else Path(sched_cfg.get("output_web_dir", "web/data")).expanduser().resolve()
    )
    covered_by_station = (
        {st: set() for st in scheduled_for_program}
        if force
        else _load_covered_schedule_dates(web_data_dir, scheduled_for_program)
    )

    # Build candidate day directories:
    # - No positional args -> auto-scan the entire archive_dir for all valid DDMMYY[_Weekday] folders.
    # - Explicit positional args -> validate each requested folder upfront.
    candidate_days: list[tuple[Path, str, Path, date]] = []
    seen_dirs: set[Path] = set()
    auto_scan = not bool(args.day)
    if auto_scan:
        archive_root = args.archive if args.archive is not None else cfg.archive_dir
        if not archive_root.is_dir():
            print(f"ERROR: Archive directory does not exist: {archive_root}", file=sys.stderr)
            return 1
        output_resolved = (
            args.output.resolve()
            if args.output is not None
            else cfg.resolved_output_dir.resolve()
        )
        for entry in sorted(archive_root.iterdir()):
            if not entry.is_dir():
                continue
            if entry.resolve() == output_resolved or entry.name == "organized":
                continue
            rec_date = parse_date_dir(entry.name)
            if rec_date is None:
                continue
            candidate_days.append((entry.resolve(), entry.name, archive_root, rec_date))
        # Sort chronologically by actual date so logs read cleanly oldest -> newest.
        candidate_days.sort(key=lambda item: (item[3], item[1]))
        primary_archive_root = archive_root
    else:
        primary_archive_root = args.archive if args.archive is not None else cfg.archive_dir
        for day_arg in args.day:
            day_dir, day_name, archive_root = _resolve_daily_target(
                day_arg, args.archive, cfg.archive_dir
            )
            if not day_dir.is_dir():
                print(f"ERROR: Day directory does not exist: {day_dir}", file=sys.stderr)
                return 1
            rec_date = parse_date_dir(day_name)
            if rec_date is None:
                print(
                    f"ERROR: Invalid day directory {day_name!r}: expected DDMMYY[_Weekday].",
                    file=sys.stderr,
                )
                return 1
            if day_dir not in seen_dirs:
                seen_dirs.add(day_dir)
                candidate_days.append((day_dir, day_name, archive_root, rec_date))
        if candidate_days:
            primary_archive_root = candidate_days[0][2]

    wav_day_dir = (
        args.wav_dir
        if args.wav_dir is not None
        else primary_archive_root.parent / "fm_schedules" / "_wav"
    )

    # Filter candidate days against existing schedule JSON coverage per (day, station).
    targets: list[tuple[Path, str, Path, list[str]]] = []
    skipped_days: list[str] = []
    partially_skipped: list[tuple[str, list[str]]] = []
    planned_by_station: dict[str, list[str]] = {}

    for day_dir, day_name, archive_root, rec_date in candidate_days:
        present_stations = _find_stations_with_mp3s(day_dir, scheduled_for_program)
        if not present_stations:
            # In explicit mode, still allow dry-run/empty-day inspection if forced;
            # in auto-scan mode, ignore archive days with no MP3s for scheduled stations.
            if not auto_scan:
                targets.append((day_dir, day_name, archive_root, list(scheduled_for_program)))
            continue

        covered_here = [st for st in present_stations if rec_date in covered_by_station.get(st, set())]
        missing_here = [st for st in present_stations if rec_date not in covered_by_station.get(st, set())]

        if not missing_here:
            skipped_days.append(day_name)
            continue

        if covered_here:
            partially_skipped.append((day_name, covered_here))

        targets.append((day_dir, day_name, archive_root, missing_here))
        for st in missing_here:
            planned_by_station.setdefault(st, []).append(day_name)

    if auto_scan:
        print(
            f"[daily] Auto-scan ({primary_archive_root} vs {web_data_dir}): "
            f"{len(candidate_days)} archive day(s), {len(skipped_days)} already covered (skipped), "
            f"{len(targets)} day(s) missing schedule data.",
            flush=True,
        )

    if not targets:
        print("[daily] All archived days already have schedule data — nothing to convert.", flush=True)
        _print_colab_ready_summary(
            wav_day_dir,
            apply_mode=bool(args.apply),
            planned_by_station=planned_by_station,
            skipped_days=skipped_days,
            partially_skipped=partially_skipped,
        )
        return 0

    total_days = len(targets)
    requested_workers = getattr(args, "workers", None)
    default_workers = max(1, min(4, os.cpu_count() or 2))
    max_workers = max(1, min(total_days, requested_workers if requested_workers is not None else default_workers))

    print(
        f"[daily] Processing {total_days} day(s) "
        f"({'in parallel, workers=' + str(max_workers) if max_workers > 1 else 'sequentially'}):",
        flush=True,
    )
    for _, day_name, _, missing_sts in targets:
        print(f"  - {day_name}: {', '.join(missing_sts)}", flush=True)

    # Background heartbeat logger emitting a status line every 60 seconds until completion.
    start_ts = time.monotonic()
    status_lock = threading.Lock()
    active_stages: dict[str, str] = {}
    progress = {"done": 0, "failed": 0, "wavs": 0}
    stop_heartbeat = threading.Event()

    def _heartbeat_loop() -> None:
        while not stop_heartbeat.wait(60.0):
            with status_lock:
                done_n = progress["done"]
                fail_n = progress["failed"]
                wav_n = progress["wavs"]
                active_desc = ", ".join(
                    f"{d} ({stage})" for d, stage in sorted(active_stages.items())
                ) or "finishing"
            now_str = datetime.now().strftime("%H:%M:%S")
            elapsed_str = _format_elapsed(time.monotonic() - start_ts)
            print(
                f"[{now_str}] [daily heartbeat] {done_n}/{total_days} day(s) done "
                f"(failed={fail_n}, wavs={wav_n}) | active: {active_desc} | elapsed={elapsed_str}",
                flush=True,
            )

    hb_thread = threading.Thread(target=_heartbeat_loop, name="taranga-daily-heartbeat", daemon=True)
    hb_thread.start()

    overall_rc = 0
    try:
        if max_workers == 1:
            for day_dir, day_name, archive_root, target_sts in targets:
                _, rc, wav_count = _run_single_daily(
                    day_dir,
                    day_name,
                    archive_root,
                    args,
                    app_cfg,
                    target_stations=target_sts,
                    status_lock=status_lock,
                    active_stages=active_stages,
                )
                with status_lock:
                    progress["done"] += 1
                    progress["wavs"] += wav_count
                    if rc != 0:
                        progress["failed"] += 1
                        overall_rc = rc
        else:
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {
                    pool.submit(
                        _run_single_daily,
                        day_dir,
                        day_name,
                        archive_root,
                        args,
                        app_cfg,
                        target_stations=target_sts,
                        status_lock=status_lock,
                        active_stages=active_stages,
                    ): day_name
                    for day_dir, day_name, archive_root, target_sts in targets
                }
                for fut in as_completed(futures):
                    day_name = futures[fut]
                    try:
                        _, rc, wav_count = fut.result()
                    except Exception as exc:
                        print(f"ERROR [{day_name}]: {exc}", file=sys.stderr, flush=True)
                        rc, wav_count = 1, 0
                    with status_lock:
                        progress["done"] += 1
                        progress["wavs"] += wav_count
                        if rc != 0:
                            progress["failed"] += 1
                            overall_rc = rc
    finally:
        stop_heartbeat.set()
        hb_thread.join(timeout=1.0)

    elapsed_str = _format_elapsed(time.monotonic() - start_ts)
    print(
        f"\n[daily] Finished {total_days} day(s) in {elapsed_str}: "
        f"{progress['wavs']} WAV file(s) created, {progress['failed']} failed.",
        flush=True,
    )
    _print_colab_ready_summary(
        wav_day_dir,
        apply_mode=bool(args.apply),
        planned_by_station=planned_by_station,
        skipped_days=skipped_days,
        partially_skipped=partially_skipped,
    )
    return overall_rc


def _run_pull(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    pull_cfg = app_cfg.remote_pull
    ssh_host = args.host if args.host else pull_cfg.ssh_host
    remote_dir = args.remote_dir if args.remote_dir else pull_cfg.remote_archive_dir
    if args.local_dir is not None:
        local_dir = args.local_dir.expanduser().resolve()
    elif pull_cfg.local_archive_dir is not None:
        local_dir = pull_cfg.local_archive_dir
    else:
        local_dir = app_cfg.organizer.archive_dir

    target_dates: set[date] | None = None
    if args.date:
        target_dates = set()
        for group in args.date:
            for item in group:
                for token in item.split(","):
                    if token.strip():
                        try:
                            target_dates.add(parse_requested_date(token))
                        except ValueError as exc:
                            print(f"ERROR: {exc}", file=sys.stderr)
                            return 1

    selected_stations = _resolve_selected_stations(getattr(args, "station", None), ())
    delete_remote = False if args.keep_remote else pull_cfg.delete_remote
    if args.checksum:
        verify_checksum = True
    elif args.no_checksum:
        verify_checksum = False
    else:
        verify_checksum = pull_cfg.verify_checksum
    normalize_weekday = False if args.no_normalize_weekday else pull_cfg.normalize_weekday_dir
    bwlimit = args.bwlimit if args.bwlimit is not None else pull_cfg.bwlimit_kbps

    try:
        summary = pull_remote_archive(
            ssh_host=ssh_host,
            remote_archive_dir=remote_dir,
            local_archive_dir=local_dir,
            apply=bool(args.apply),
            delete_remote=delete_remote,
            verify_checksum=verify_checksum,
            normalize_weekday_dir=normalize_weekday,
            bwlimit_kbps=bwlimit,
            target_dates=target_dates,
            stations=selected_stations,
            verbose=bool(args.verbose),
        )
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return 1 if summary.failed > 0 else 0


def _run_server(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    if args.action == "stop":
        return stop_server()
    if args.action == "status":
        return server_status()

    archive_dir = (
        args.archive_dir if args.archive_dir is not None else app_cfg.organizer.archive_dir
    )
    try:
        web_dir = resolve_web_dir(
            explicit=args.web_dir,
            output_web_dir=app_cfg.schedule_extractor.get("output_web_dir"),
        )
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    return start_server(
        web_dir=web_dir,
        archive_dir=archive_dir,
        port=args.port,
        foreground=args.foreground,
    )


def _path_tag(path: Path) -> str:
    if path.is_dir():
        return "exists (dir)"
    if path.is_file():
        return "exists (file)"
    return "missing"


def _run_status(args: argparse.Namespace, app_cfg: AppConfig) -> int:
    cwd = Path.cwd().resolve()
    if args.config is not None:
        cfg_label = f"{args.config.resolve()} (explicit)"
    else:
        found_cfg = find_default_config_path()
        if found_cfg is not None:
            cfg_label = f"{found_cfg} (auto-loaded)"
        else:
            cfg_label = "(none - using built-in defaults)"

    org = app_cfg.organizer
    wav = app_cfg.wav_converter
    sched_cfg = app_cfg.schedule_extractor

    schedule_path = org.schedule_path
    schedule_note = ""
    if not schedule_path.is_file():
        bundled_schedule = Path(__file__).resolve().parent.parent / "schedule.json"
        if bundled_schedule.is_file():
            schedule_path = bundled_schedule
            schedule_note = " (bundled fallback)"

    print("=== Taranga Status ===")
    print(f"Working dir    : {cwd}")
    print(f"Config file    : {cfg_label}")

    print("\n--- Organizer (organize / daily) ---")
    print(f"Schedule file  : {schedule_path} [{_path_tag(schedule_path)}]{schedule_note}")
    if schedule_path.is_file():
        try:
            schedules, skipped_stations, sched_conflicts = load_schedules(schedule_path)
            if schedules:
                print("Scheduled stations:")
                for st_name, st_sched in sorted(schedules.items()):
                    prog_names = sorted({p.program_name for p in st_sched.programs})
                    print(f"  - {st_name}: {', '.join(prog_names)} ({len(st_sched.programs)} slot(s))")
            else:
                print("Scheduled stations: (none)")
            if skipped_stations:
                print(f"Skipped stations  : {', '.join(skipped_stations)}")
            if sched_conflicts:
                print(f"Schedule notices  : {len(sched_conflicts)}")
        except Exception as exc:
            print(f"Schedule parse error: {exc}")

    archive_dir = org.archive_dir
    archive_extra = ""
    if archive_dir.is_dir():
        day_dirs = sorted(
            p.name for p in archive_dir.iterdir() if p.is_dir() and parse_date_dir(p.name) is not None
        )
        if day_dirs:
            archive_extra = f" ({len(day_dirs)} day folder(s), latest: {day_dirs[-1]})"
        else:
            archive_extra = " (0 day folders)"
    print(f"Archive dir    : {archive_dir} [{_path_tag(archive_dir)}]{archive_extra}")
    output_dir = org.resolved_output_dir
    print(f"Organized dir  : {output_dir} [{_path_tag(output_dir)}]")
    daily_wav_dir = archive_dir.parent / "fm_schedules" / "_wav"
    print(f"Daily WAV dir  : {daily_wav_dir} [{_path_tag(daily_wav_dir)}]")
    print(f"Station filter : {', '.join(org.stations) if org.stations else '(all scheduled)'}")
    print("Source mode    : copy-only by default (originals retained; pass --modify-sources to alter)")

    print("\n--- WAV Converter (convert-wav) ---")
    print(f"Input dir      : {wav.input_dir} [{_path_tag(wav.input_dir)}]")
    print(f"Output dir     : {wav.resolved_output_dir} [{_path_tag(wav.resolved_output_dir)}]")
    print(f"Format         : {wav.sample_rate} Hz, {wav.channels} ch, recursive={wav.recursive}")

    print("\n--- Schedule Extractor (extract-schedule) ---")
    cfg_dir = sched_cfg.get("input_dir")
    cfg_file = sched_cfg.get("input_file")
    if cfg_dir:
        cfg_dir_path = Path(cfg_dir)
        print(f"Input dir (cfg): {cfg_dir_path} [{_path_tag(cfg_dir_path)}]")
    if cfg_dir and Path(cfg_dir).exists():
        resolved_input = Path(cfg_dir)
        input_mode = "input_dir"
    elif cfg_file:
        resolved_input = Path(cfg_file)
        input_mode = "input_file"
    else:
        resolved_input = Path("kannada_5min_transcript.txt")
        input_mode = "fallback"

    out_json = Path(sched_cfg.get("output_json", "radio_schedule.json"))
    out_web = Path(sched_cfg.get("output_web_dir", "web/data"))
    cache_path = out_web / EXTRACT_CACHE_FILENAME
    cache_data, cache_exists = load_extract_cache(cache_path)
    config_hash = compute_extractor_config_hash(sched_cfg)
    if cache_exists:
        hash_state = "match" if cache_data.get("config_hash") == config_hash else "stale"
        cache_note = f" (config_hash: {hash_state})"
    else:
        cache_note = ""

    print(f"Active lookup  : {resolved_input} [{_path_tag(resolved_input)}] ({input_mode})")
    print(f"Output web dir : {out_web} [{_path_tag(out_web)}]")
    print(f"Extract cache  : {cache_path} [{_path_tag(cache_path)}]{cache_note}")
    if resolved_input.is_dir():
        direct_txts = [
            p for p in resolved_input.iterdir() if p.is_file() and p.suffix.lower() == ".txt"
        ]
        subdirs = sorted(
            p
            for p in resolved_input.iterdir()
            if p.is_dir() and not p.name.startswith(".") and not p.name.startswith("_")
        )
        if subdirs and not direct_txts:
            print("Transcript stations (multi-station recursive lookup):")
            for st_dir in subdirs:
                txts = collect_input_files(st_dir)
                breakdown = summarize_transcript_files(txts)
                st_cache = inspect_station_cache(
                    st_dir.name,
                    st_dir,
                    txts,
                    cache_data,
                    config_hash,
                    out_web / f"{st_dir.name}.json",
                    cache_exists=cache_exists,
                )
                print(
                    f"  - {st_dir.name}: {len(txts)} .txt file(s) ({breakdown}) "
                    f"| cache: {st_cache.format_summary()}"
                )
        else:
            txts = collect_input_files(resolved_input)
            breakdown = summarize_transcript_files(txts)
            print(f"Transcript .txt: {len(txts)} file(s) ({breakdown})")

    print(f"Output JSON    : {out_json} [{_path_tag(out_json)}]")
    hour_patterns = sched_cfg.get("hour_patterns", [])
    minute_patterns = sched_cfg.get("minute_patterns", [])
    print(f"Patterns loaded: {len(hour_patterns)} hour_patterns, {len(minute_patterns)} minute_patterns")

    print("\n--- Remote Archive Pull (pull) ---")
    pull_cfg = app_cfg.remote_pull
    pull_local_dir = pull_cfg.local_archive_dir or org.archive_dir
    print(f"SSH host       : {pull_cfg.ssh_host}")
    print(f"Remote archive : {pull_cfg.remote_archive_dir}")
    print(f"Local archive  : {pull_local_dir} [{_path_tag(pull_local_dir)}]")
    print(
        f"Mode           : delete_remote={pull_cfg.delete_remote}, "
        f"checksum={pull_cfg.verify_checksum}, "
        f"normalize_weekday={pull_cfg.normalize_weekday_dir}"
    )

    print("\n--- Web UI Server (server) ---")
    try:
        web_dir = resolve_web_dir(output_web_dir=sched_cfg.get("output_web_dir"))
        print(f"Web UI dir     : {web_dir} [exists (dir)]")
    except FileNotFoundError:
        print("Web UI dir     : (not found - pass --web-dir)")
    server_status()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    # Default bare `taranga` (no subcommand) to `taranga status`.
    if args.command is None:
        status_args = argparse.Namespace(config=None)
        return _run_status(status_args, load_app_config(None))

    if args.command == "completion":
        if args.install:
            target, modified = install_completion(args.shell, parser)
            if modified:
                print(f"Installed {args.shell} completion into {target}")
                if args.shell in ("bash", "zsh"):
                    print(f"Run `source {target}` or open a new terminal to activate it.")
            else:
                print(f"{args.shell.capitalize()} completion is already installed in {target}")
            return 0
        print(generate_completion_script(args.shell, parser), end="")
        return 0
    if args.command == "__complete-stations":
        for station in get_station_candidates(
            schedule_path=args.schedule,
            config_path=args.config,
        ):
            print(station)
        return 0

    app_cfg = load_app_config(args.config)

    if args.command == "organize":
        rc, _ = _run_organize(args, app_cfg)
        return rc
    if args.command == "convert-wav":
        return _run_convert_wav(args, app_cfg)
    if args.command == "extract-schedule":
        return _run_extract_schedule(args, app_cfg)
    if args.command == "pipeline":
        return _run_pipeline(args, app_cfg)
    if args.command == "daily":
        return _run_daily(args, app_cfg)
    if args.command == "pull":
        return _run_pull(args, app_cfg)
    if args.command == "server":
        return _run_server(args, app_cfg)
    if args.command == "status":
        return _run_status(args, app_cfg)
    if args.command == "build-glossary":
        try:
            payload = build_glossary_from_directory(
                input_dir=args.input_dir,
                output_path=args.output,
                min_frequency=args.min_frequency,
                top_n=args.top_n,
                min_length=args.min_length,
                merge_existing=args.merge,
                station_config_path=args.station_config,
            )
            print(
                f"Exported {len(payload['glossary'])} glossary terms "
                f"+ {len(payload['manual_words'])} manual word(s) "
                f"(from {payload['files_scanned']} file(s), min_frequency={payload['min_frequency']}) -> {args.output}"
            )
            return 0
        except (FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1
    if args.command == "learn-slots":
        try:
            summary = learn_slots_to_station_config(
                input_paths=args.input_dir,
                station_config_path=args.station_config,
                min_daily_count=args.min_daily_count,
                min_daily_ratio=args.min_daily_ratio,
                min_weekly_count=args.min_weekly_count,
                overwrite_existing=args.overwrite,
            )
            for st_name, stats in summary.items():
                print(
                    f"[{st_name}] days={stats['days_scanned']} | "
                    f"regular_slots={stats['regular_slots']} (+{stats['added_daily']}) | "
                    f"weekly_slots={stats['weekly_slots']} (+{stats['added_weekly']})"
                )
            print(f"Updated -> {args.station_config}")
            return 0
        except (FileNotFoundError, ValueError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 1

    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
