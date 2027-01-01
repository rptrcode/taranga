#!/usr/bin/env bash
# =============================================================================
# Deploy Taranga Rewrite Code & YAML Configs -> OCI (colorcode-vm)
# =============================================================================
# Builds and syncs app/, config/, colab/, scripts/, frontend/dist/, manifests,
# and requirements while preserving runtime state (.venv, web/, logs/).
# Live deploys restart the OCI watcher when enabled. If only an OCI user
# taranga.service exists, that fallback is restarted and its /api/health checked.
# This script never restarts the host-facing user taranga.service on the source host.
#
# Usage:
#   ./scripts/deploy_oci.sh                # live deploy
#   ./scripts/deploy_oci.sh --dry-run      # preview synced files
#   ./scripts/deploy_oci.sh --host <ssh> --dest <dir>
# =============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

OCI_HOST="${OCI_HOST:-colorcode-vm}"
OCI_DEST="${OCI_DEST:-/data/hdd/code/scraper/taranga}"
DRY_RUN=0
NO_RESTART=0
RESTART_REQUESTED=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        --dry-run)
            DRY_RUN=1
            shift
            ;;
        --host)
            OCI_HOST="$2"
            shift 2
            ;;
        --dest)
            OCI_DEST="$2"
            shift 2
            ;;
        --no-restart)
            NO_RESTART=1
            shift
            ;;
        -h|--help)
            echo "Usage: $(basename "$0") [--dry-run] [--host <ssh_host>] [--dest <remote_dir>] [--no-restart]"
            exit 0
            ;;
        *)
            echo "ERROR: Unknown argument: $1" >&2
            exit 2
            ;;
    esac
done

RSYNC_OPTS=(-a --info=stats1)
if [[ "$DRY_RUN" -eq 1 ]]; then
    RSYNC_OPTS+=(--dry-run -v)
else
    ssh -o BatchMode=yes "$OCI_HOST" "mkdir -p '$OCI_DEST/app' '$OCI_DEST/config' '$OCI_DEST/colab' '$OCI_DEST/scripts' '$OCI_DEST/logs' '$OCI_DEST/frontend/dist'"
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
    echo "=== Building frontend production bundle ==="
    (cd "$REPO_ROOT/frontend" && npm ci && npm run build)
fi

echo "=== Deploying taranga-rewrite -> ${OCI_HOST}:${OCI_DEST} ==="

rsync "${RSYNC_OPTS[@]}" \
    --exclude='__pycache__/' \
    --exclude='*.pyc' \
    --exclude='.pytest_cache/' \
    "$REPO_ROOT/app/" \
    "${OCI_HOST}:${OCI_DEST}/app/"

rsync "${RSYNC_OPTS[@]}" \
    "$REPO_ROOT/config/" \
    "${OCI_HOST}:${OCI_DEST}/config/"

rsync "${RSYNC_OPTS[@]}" \
    --exclude='__pycache__/' \
    "$REPO_ROOT/colab/" \
    "${OCI_HOST}:${OCI_DEST}/colab/"

rsync "${RSYNC_OPTS[@]}" \
    "$REPO_ROOT/scripts/" \
    "${OCI_HOST}:${OCI_DEST}/scripts/"

rsync "${RSYNC_OPTS[@]}" \
    "$REPO_ROOT/pyproject.toml" \
    "$REPO_ROOT/requirements.txt" \
    "${OCI_HOST}:${OCI_DEST}/"

rsync "${RSYNC_OPTS[@]}" \
    --delete \
    "$REPO_ROOT/frontend/dist/" \
    "${OCI_HOST}:${OCI_DEST}/frontend/dist/"

if [[ "$DRY_RUN" -eq 0 && "$NO_RESTART" -eq 0 ]]; then
    RESTART_REQUESTED=1
    ssh -o BatchMode=yes "$OCI_HOST" '
        if systemctl is-enabled taranga-oci-watcher.service >/dev/null 2>&1; then
            sudo systemctl restart taranga-oci-watcher.service
            systemctl is-active taranga-oci-watcher.service
            echo "Restarted OCI service: taranga-oci-watcher.service"
        elif systemctl --user is-enabled taranga.service >/dev/null 2>&1; then
            systemctl --user restart taranga.service
            curl --fail --silent --show-error --max-time 15 http://127.0.0.1:8069/api/health
            echo "Restarted OCI service: user taranga.service"
        else
            echo "No active taranga service to restart on OCI."
        fi
    '
fi

echo "=== Deploy complete (dry_run=${DRY_RUN}, restart_requested=${RESTART_REQUESTED}) ==="
