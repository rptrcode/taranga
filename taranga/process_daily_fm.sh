#!/usr/bin/env bash
set -euo pipefail

# Daily FM archive automation script:
#   1. Organize a day's raw MP3 recordings into per-station/program folders
#   2. Convert extracted "Schedule" MP3s to 16 kHz mono WAVs
#   3. Move converted WAVs into <wav_root>/<station>/ (e.g. fm_schedules/_wav/AIR_Mysuru/)

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

ARCHIVE_ROOT="${ARCHIVE_ROOT:-/home/sptr/code/scraper/fm_archive}"
SCHEDULE_PATH="${SCHEDULE_PATH:-$SCRIPT_DIR/schedule.json}"
PROGRAM_NAME="Schedule"
ORGANIZED_ROOT=""
WAV_DAY_DIR=""
DRY_RUN=0
DAY_ARG=""

if [[ -x "$REPO_ROOT/.venv/bin/taranga" ]]; then
    FM_ORGANIZER="$REPO_ROOT/.venv/bin/taranga"
elif command -v taranga >/dev/null 2>&1; then
    FM_ORGANIZER="$(command -v taranga)"
else
    echo "ERROR: taranga not found in $REPO_ROOT/.venv/bin or PATH" >&2
    exit 1
fi

usage() {
    cat <<EOF
Usage: $(basename "$0") [DAY_DIR_OR_NAME] [OPTIONS]

Arguments:
  DAY_DIR_OR_NAME       Date folder name (e.g. 011226_Tuesday) or full path
                        (e.g. /home/sptr/code/scraper/fm_archive/011226_Tuesday).
                        Defaults to today's date folder (\$(date +%d%m%y_%A)).

Options:
  --program <name>      Program folder name to convert & move (default: Schedule)
  --schedule <path>     Path to schedule.json (default: $SCHEDULE_PATH)
  --output <path>       Organized MP3 root (default: <archive>/organized)
  --wav-dir <path>      Destination WAV root directory (default: <archive>/../fm_schedules/_wav)
  --dry-run             Preview organize step without modifying or converting files
  -h, --help            Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
    case "$1" in
        --program)
            PROGRAM_NAME="$2"
            shift 2
            ;;
        --schedule)
            SCHEDULE_PATH="$2"
            shift 2
            ;;
        --output)
            ORGANIZED_ROOT="$2"
            shift 2
            ;;
        --wav-dir)
            WAV_DAY_DIR="$2"
            shift 2
            ;;
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        -*)
            echo "ERROR: Unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
        *)
            if [[ -n "$DAY_ARG" ]]; then
                echo "ERROR: Unexpected extra argument: $1" >&2
                exit 2
            fi
            DAY_ARG="$1"
            shift
            ;;
    esac
done

if [[ -z "$DAY_ARG" ]]; then
    DAY_NAME="$(date +%d%m%y_%A)"
    DAY_DIR="$ARCHIVE_ROOT/$DAY_NAME"
elif [[ "$DAY_ARG" == */* || -d "$DAY_ARG" ]]; then
    DAY_DIR="$(cd "$DAY_ARG" 2>/dev/null && pwd || printf '%s' "$DAY_ARG")"
    ARCHIVE_ROOT="$(dirname "$DAY_DIR")"
    DAY_NAME="$(basename "$DAY_DIR")"
else
    DAY_NAME="$DAY_ARG"
    DAY_DIR="$ARCHIVE_ROOT/$DAY_NAME"
fi

if [[ ! -d "$DAY_DIR" ]]; then
    echo "ERROR: Day directory does not exist: $DAY_DIR" >&2
    exit 1
fi

if [[ ! -f "$SCHEDULE_PATH" ]]; then
    echo "ERROR: Schedule file does not exist: $SCHEDULE_PATH" >&2
    exit 1
fi

DDMMYY="${DAY_NAME%%_*}"
ORGANIZED_ROOT="${ORGANIZED_ROOT:-$ARCHIVE_ROOT/organized}"
WAV_DAY_DIR="${WAV_DAY_DIR:-$(dirname "$ARCHIVE_ROOT")/fm_schedules/_wav}"

echo "=== Daily FM Automation ==="
echo "Day dir    : $DAY_DIR"
echo "Schedule   : $SCHEDULE_PATH"
echo "Organized  : $ORGANIZED_ROOT"
echo "Program    : $PROGRAM_NAME"
echo "WAV output : $WAV_DAY_DIR"
echo

echo "--- Step 1/3: Organize ($DAY_NAME) ---"
ORG_ARGS=(
    organize
    --schedule "$SCHEDULE_PATH"
    --archive "$ARCHIVE_ROOT"
    --output "$ORGANIZED_ROOT"
    --dir "$DAY_NAME"
)
if [[ "$DRY_RUN" -eq 0 ]]; then
    ORG_ARGS+=(--apply)
fi
"$FM_ORGANIZER" "${ORG_ARGS[@]}"

if [[ "$DRY_RUN" -eq 1 ]]; then
    echo
    echo "[dry-run] Skipping Step 2 (convert-wav) and Step 3 (move to $WAV_DAY_DIR)."
    exit 0
fi

echo
echo "--- Step 2/3 & 3/3: Convert '$PROGRAM_NAME' MP3s to WAV and move to $WAV_DAY_DIR ---"
mkdir -p "$WAV_DAY_DIR"

moved_total=0
for station_dir in "$ORGANIZED_ROOT"/*/; do
    [[ -d "$station_dir" ]] || continue
    station_name="$(basename "$station_dir")"
    prog_dir="$station_dir$PROGRAM_NAME"
    [[ -d "$prog_dir" ]] || continue

    shopt -s nullglob
    mp3s=("$prog_dir"/*_"${DDMMYY}"_*.mp3)
    shopt -u nullglob
    if [[ ${#mp3s[@]} -eq 0 ]]; then
        echo "[skip] No ${DDMMYY} MP3s in $prog_dir"
        continue
    fi

    echo
    echo "[$station_name] Converting $prog_dir ..."
    "$FM_ORGANIZER" convert-wav "$prog_dir"

    wav_src_dir="$prog_dir/wav"
    wav_dest_dir="$WAV_DAY_DIR/${station_name}"
    mkdir -p "$wav_dest_dir"

    shopt -s nullglob
    wavs=("$wav_src_dir"/*_"${DDMMYY}"_*_16k.wav)
    shopt -u nullglob

    if [[ ${#wavs[@]} -eq 0 ]]; then
        echo "[$station_name] No ${DDMMYY} WAV files found in $wav_src_dir"
        continue
    fi

    for wav_file in "${wavs[@]}"; do
        mv -v "$wav_file" "$wav_dest_dir/"
        moved_total=$((moved_total + 1))
    done
done

echo
echo "Done! Moved $moved_total WAV file(s) into $WAV_DAY_DIR"
