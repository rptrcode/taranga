"""Pure log rotation and secret redaction utilities for sync job & console logs."""

from __future__ import annotations

import logging
from pathlib import Path
import re
import time
from typing import Any

from .models import CONSOLE_LOG_FILENAME_RE

_LOG = logging.getLogger(__name__)
_JOB_LOG_FILENAME_RE = re.compile(r"^job_\d+\.log$")

# Ordered redaction patterns (most specific first).
_REDACTION_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    # PEM private key blocks
    (
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
        ),
        "[REDACTED_PRIVATE_KEY]",
    ),
    # Telegram Bot API URLs: https://api.telegram.org/bot123456:ABC.../sendMessage
    (
        re.compile(r"(https?://api\.telegram\.org/bot)[^/\s\"']+", re.IGNORECASE),
        r"\1[REDACTED]",
    ),
    # Credentials embedded in URLs: https://user:pass@host
    (
        re.compile(r"(https?://)([^/\s:@\"']+:[^/\s@\"']+)@"),
        r"\1[REDACTED]@",
    ),
    # Authorization / Cookie headers
    (
        re.compile(r"(?im)^(\s*(?:Authorization|Proxy-Authorization)\s*:\s*(?:Bearer|Basic|Token)\s+)(\S+)"),
        r"\1[REDACTED]",
    ),
    (
        re.compile(r"(?im)^(\s*(?:Cookie|Set-Cookie)\s*:\s*)(.+)$"),
        r"\1[REDACTED]",
    ),
    # Query-string secrets (?token=..., &api_key=..., &sig=..., &password=...)
    (
        re.compile(
            r"([?&](?:token|access_token|auth|api_key|apikey|key|sig|signature|password|passwd|secret)=)([^&\s\"']+)",
            re.IGNORECASE,
        ),
        r"\1[REDACTED]",
    ),
    # Key=value or Key: value secrets (env vars, CLI flags, JSON fields)
    (
        re.compile(
            r"(?i)(\b(?:TARANGA_ADMIN_PASSWORD|TELEGRAM_BOT_TOKEN|HF_TOKEN|GEMINI_API_KEY|OPENAI_API_KEY|"
            r"password|passwd|api_key|apikey|access_token|refresh_token|bot_token|auth_token|secret_key|client_secret)"
            r"""\s*(?:=|:)\s*["']?)([^"'\s,;}\]]+)"""
        ),
        r"\1[REDACTED]",
    ),
    # CLI --password / --token flags: --password secretval
    (
        re.compile(r"(?i)(--(?:password|token|api-key|secret)\s+)(\S+)"),
        r"\1[REDACTED]",
    ),
    # High-confidence provider token prefixes
    (
        re.compile(r"\b(?:ghp_[A-Za-z0-9]{20,}|gho_[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{25,}|hf_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{15,}|sk-[A-Za-z0-9\-_]{20,})\b"),
        "[REDACTED]",
    ),
)


def redact_log_text(text: str) -> str:
    """Scrub tokens, passwords, private keys, and credentials from log text."""
    if not text:
        return text
    scrubbed = text
    for pattern, replacement in _REDACTION_PATTERNS:
        scrubbed = pattern.sub(replacement, scrubbed)
    return scrubbed


def _select_prunable(
    files: list[tuple[Path, float, int]],
    *,
    max_count: int,
    max_age_days: int,
    now_ts: float,
    protected: set[Path],
) -> tuple[list[tuple[Path, int]], int]:
    """Return ([(path, size), ...], kept_count) for one log category sorted newest-first."""
    # Sort newest mtime first; tie-break by filename descending.
    ordered = sorted(files, key=lambda item: (item[1], item[0].name), reverse=True)
    cutoff_ts = now_ts - (max_age_days * 86400.0) if max_age_days > 0 else None

    to_delete: list[tuple[Path, int]] = []
    kept = 0
    for idx, (path, mtime, size) in enumerate(ordered):
        resolved = path.resolve()
        if resolved in protected:
            kept += 1
            continue
        over_count = max_count > 0 and idx >= max_count
        over_age = cutoff_ts is not None and mtime < cutoff_ts
        if over_count or over_age:
            to_delete.append((path, size))
        else:
            kept += 1
    return to_delete, kept


def prune_old_logs(
    logs_dir: Path,
    *,
    max_age_days: int = 14,
    max_job_logs: int = 40,
    max_console_logs: int = 20,
    active_log_paths: set[Path] | None = None,
    dry_run: bool = False,
    now_ts: float | None = None,
) -> dict[str, Any]:
    """Prune old `job_*.log` and `cli_*.log` files by age and count while protecting active logs."""
    current_ts = time.time() if now_ts is None else float(now_ts)
    protected = {p.resolve() for p in (active_log_paths or set())}

    if not logs_dir.is_dir():
        return {
            "dry_run": bool(dry_run),
            "logs_dir": str(logs_dir),
            "deleted_count": 0,
            "freed_bytes": 0,
            "kept_count": 0,
            "deleted_files": [],
        }

    job_files: list[tuple[Path, float, int]] = []
    console_files: list[tuple[Path, float, int]] = []

    for entry in logs_dir.iterdir():
        if not entry.is_file():
            continue
        name = entry.name
        try:
            st = entry.stat()
        except OSError:
            continue
        if _JOB_LOG_FILENAME_RE.fullmatch(name):
            job_files.append((entry, st.st_mtime, st.st_size))
        elif CONSOLE_LOG_FILENAME_RE.fullmatch(name):
            console_files.append((entry, st.st_mtime, st.st_size))

    job_prune, job_kept = _select_prunable(
        job_files,
        max_count=max_job_logs,
        max_age_days=max_age_days,
        now_ts=current_ts,
        protected=protected,
    )
    cli_prune, cli_kept = _select_prunable(
        console_files,
        max_count=max_console_logs,
        max_age_days=max_age_days,
        now_ts=current_ts,
        protected=protected,
    )

    deleted_files: list[str] = []
    freed_bytes = 0
    for path, size in [*job_prune, *cli_prune]:
        if dry_run:
            deleted_files.append(path.name)
            freed_bytes += size
            continue
        try:
            path.unlink()
            deleted_files.append(path.name)
            freed_bytes += size
        except OSError as exc:
            _LOG.warning("Failed to prune log file %s: %s", path, exc)

    if deleted_files and not dry_run:
        _LOG.info(
            "Pruned %d old sync/console log(s) (%d bytes freed) in %s",
            len(deleted_files),
            freed_bytes,
            logs_dir,
        )

    return {
        "dry_run": bool(dry_run),
        "logs_dir": str(logs_dir),
        "deleted_count": len(deleted_files),
        "freed_bytes": freed_bytes,
        "kept_count": job_kept + cli_kept,
        "deleted_files": sorted(deleted_files),
    }
