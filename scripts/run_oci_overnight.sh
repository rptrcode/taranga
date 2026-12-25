#!/usr/bin/env bash
# =============================================================================
# Taranga OCI Overnight Runner (`prep + colab`)
# =============================================================================
# Runs on OCI Ampere (colorcode-vm) during the 00:00-05:00 IST maintenance
# window, guarded by a non-blocking flock so overlapping runs never collide.
#
# Usage:
#   ./scripts/run_oci_overnight.sh
#   ./scripts/run_oci_overnight.sh --dry-run --force-window
#   ./scripts/run_oci_overnight.sh --gpu L4 --allow-t4-fallback --force-window
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

VENV_DIR="${TARANGA_VENV_DIR:-$REPO_ROOT/.venv}"
PYTHON_BIN="$VENV_DIR/bin/python"
LOG_DIR="${TARANGA_LOG_DIR:-$REPO_ROOT/logs}"
LOCK_FILE="${TARANGA_OCI_LOCK:-/tmp/taranga-oci-overnight.lock}"
GPU_SPEC="${TARANGA_COLAB_GPU:-L4}"
ALLOW_T4_FALLBACK="${TARANGA_ALLOW_T4_FALLBACK:-0}"
BATCH_DAYS="${TARANGA_COLAB_BATCH_DAYS:-5}"
WINDOW_START_HOUR=0
WINDOW_END_HOUR=5

DRY_RUN=0
FORCE_WINDOW=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --force-window)
            FORCE_WINDOW=1
            shift
            ;;
        --gpu)
            GPU_SPEC="$2"
            shift 2
            ;;
        --allow-t4-fallback)
            ALLOW_T4_FALLBACK=1
            shift
            ;;
        --batch-days)
            BATCH_DAYS="$2"
            shift 2
            ;;
        -h|--help)
            echo "Usage: $(basename "$0") [--dry-run] [--force-window] [--gpu SPEC] [--allow-t4-fallback] [--batch-days N]"
            exit 0
            ;;
        *)
            echo "ERROR: Unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

# 1. Enforce 00:00-05:00 IST maintenance window unless overridden.
CUR_HOUR="$(TZ=Asia/Kolkata date +%H)"
CUR_HOUR_INT=$((10#$CUR_HOUR))
if [[ "$FORCE_WINDOW" -eq 0 ]] && (( CUR_HOUR_INT < WINDOW_START_HOUR || CUR_HOUR_INT >= WINDOW_END_HOUR )); then
    echo "[oci-overnight] Current IST hour (${CUR_HOUR}:xx) is outside ${WINDOW_START_HOUR}:00-${WINDOW_END_HOUR}:00 window; skipping."
    exit 0
fi

# 2. Acquire non-blocking flock.
exec 9>"$LOCK_FILE"
if ! flock -n 9; then
    echo "[oci-overnight] Another overnight run holds $LOCK_FILE; exiting."
    exit 0
fi

mkdir -p "$LOG_DIR"
STAMP="$(TZ=Asia/Kolkata date +%Y%m%d_%H%M%S)"
LOG_FILE="$LOG_DIR/oci_overnight_${STAMP}.log"

CMD=(
    "$PYTHON_BIN" -m app.pipeline sync
    --stages prep,colab
    --gpu "$GPU_SPEC"
    --batch-days "$BATCH_DAYS"
)
if [[ "$ALLOW_T4_FALLBACK" -eq 1 ]]; then
    CMD+=(--allow-t4-fallback)
fi
if [[ "$DRY_RUN" -eq 0 ]]; then
    CMD+=(--apply)
fi

echo "[oci-overnight] Running: ${CMD[*]}" | tee -a "$LOG_FILE"
cd "$REPO_ROOT"
"${CMD[@]}" 2>&1 | tee -a "$LOG_FILE"
