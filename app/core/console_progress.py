"""TTY-aware inline console progress emitter (overwrites progress ticks in place on interactive terminals)."""

from __future__ import annotations

import re
import shutil
import sys
import threading
from typing import TextIO

# Patterns that represent transient, iterative progress updates (overwritten in place on TTYs).
_TRANSIENT_PROGRESS_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^pull\s+\[[^\]]+\]\s+[^:]+:\s+(?:starting|\d+/\d+\b)", re.IGNORECASE),
    re.compile(r"^prep\s+\[\d+/\d+\]\s+", re.IGNORECASE),
    re.compile(r"^maintenance\s+(?:cleanup|combine|tagging)\s+\[[^\]]+\]\s+[^:]+:", re.IGNORECASE),
    re.compile(r"^\[colab\]\s+Batch\s+\d+/\d+:\s+uploading\s+WAV\b", re.IGNORECASE),
    re.compile(r"^\[[^\]]+\]\s+\[colab hb\]\s+", re.IGNORECASE),
    re.compile(r"\[HEARTBT\s*\]\s+", re.IGNORECASE),
)


def is_transient_progress_line(message: str) -> bool:
    """Return True if `message` is an iterative progress tick suitable for inline overwrite."""
    text = message.strip()
    if not text or "\n" in text:
        return False
    return any(pat.search(text) for pat in _TRANSIENT_PROGRESS_PATTERNS)


class InlineProgressEmitter:
    """Thread-safe console emitter that updates transient progress lines in place on TTYs.

    - On interactive TTYs (`stream.isatty()`): overwrites the current line using
      `\\r<line>\\x1b[K` and automatically emits a trailing `\\n` before any persistent
      stage header, summary, warning, or error (and when `finish()` is called).
    - On non-TTY streams (pipes, log files, systemd journals, SSE subprocesses): emits
      clean newline-delimited lines with no ANSI escape codes.
    """

    def __init__(self, stream: TextIO | None = None, *, force_tty: bool | None = None) -> None:
        self._stream: TextIO = stream if stream is not None else sys.stdout
        self._is_tty: bool = bool(force_tty) if force_tty is not None else self._detect_tty(self._stream)
        self._lock = threading.Lock()
        self._inline_active = False

    @staticmethod
    def _detect_tty(stream: TextIO) -> bool:
        try:
            return bool(stream.isatty())
        except Exception:
            return False

    @staticmethod
    def _fit_terminal_width(text: str) -> str:
        try:
            cols = shutil.get_terminal_size(fallback=(100, 24)).columns
        except Exception:
            cols = 100
        limit = max(20, cols - 1)
        if len(text) <= limit:
            return text
        return text[: limit - 1] + "…"

    def __call__(self, message: str) -> None:
        self.emit(message)

    def emit(self, message: str) -> None:
        """Emit a message, overwriting in place on TTYs when it is a transient progress tick."""
        text = str(message)
        with self._lock:
            if not self._is_tty:
                self._stream.write(text + "\n")
                self._stream.flush()
                return

            if is_transient_progress_line(text):
                rendered = self._fit_terminal_width(text.strip())
                self._stream.write(f"\r{rendered}\x1b[K")
                self._stream.flush()
                self._inline_active = True
                return

            if self._inline_active:
                self._stream.write("\n")
                self._inline_active = False
            self._stream.write(text + "\n")
            self._stream.flush()

    def finish(self) -> None:
        """Close any active inline progress line with a trailing newline."""
        with self._lock:
            if self._is_tty and self._inline_active:
                self._stream.write("\n")
                self._stream.flush()
                self._inline_active = False
