"""Incremental SQLite FTS5 index and listener-facing full-text search for bulletin transcripts."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import re
import sqlite3
import threading
import time
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.database import SQLiteDatabase

from .models import TRANSCRIPT_STATION_PATTERN, parse_broadcast_date_from_filename

_LOG = logging.getLogger(__name__)
_STATION_RE = re.compile(TRANSCRIPT_STATION_PATTERN)

_COLON_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_FOUR_DIGIT_TIME_RE = re.compile(r"(?<!\d)([01]\d|2[0-3])([0-5]\d)(?!\d)")
_TOKEN_RE = re.compile(r"[^\s\"'()\[\]{}:;,!?.।/\\|+*~^-]+")

_VARIANT_SUFFIXES: dict[str, tuple[str, str]] = {
    "clean_kannada": ("_clean_kannada.txt", "kn"),
    "english": ("_english.txt", "en"),
}


@dataclass(frozen=True)
class TranscriptSearchConfig:
    """Live YAML-backed configuration for listener-facing transcript search."""

    enabled: bool = True
    variants: tuple[str, ...] = ("clean_kannada", "english")
    auto_sync_ttl_seconds: int = 300
    min_query_length: int = 2
    default_limit: int = 30
    max_limit: int = 100
    snippet_max_chars: int = 180


class YamlTranscriptSearchConfigProvider:
    """Live mtime-cached loader for `config/transcript_search.yaml`."""

    def __init__(self, config_path: Path) -> None:
        self._path = Path(config_path)
        self._cached_mtime: float | None = None
        self._cached_config: TranscriptSearchConfig = TranscriptSearchConfig()

    def get_config(self) -> TranscriptSearchConfig:
        try:
            mtime = self._path.stat().st_mtime if self._path.is_file() else None
        except OSError:
            mtime = None

        if mtime is not None and mtime == self._cached_mtime:
            return self._cached_config

        raw = load_yaml_mapping(self._path) if mtime is not None else {}
        defaults = TranscriptSearchConfig()

        raw_variants = raw.get("variants")
        if isinstance(raw_variants, list) and raw_variants:
            variants = tuple(
                str(v).strip().lower()
                for v in raw_variants
                if str(v).strip().lower() in _VARIANT_SUFFIXES
            ) or defaults.variants
        else:
            variants = defaults.variants

        def _int(key: str, fallback: int, minimum: int = 0) -> int:
            val = raw.get(key)
            if isinstance(val, (int, float)):
                return max(minimum, int(val))
            return fallback

        cfg = TranscriptSearchConfig(
            enabled=bool(raw.get("enabled", defaults.enabled)),
            variants=variants,
            auto_sync_ttl_seconds=_int("auto_sync_ttl_seconds", defaults.auto_sync_ttl_seconds, 0),
            min_query_length=_int("min_query_length", defaults.min_query_length, 1),
            default_limit=_int("default_limit", defaults.default_limit, 1),
            max_limit=_int("max_limit", defaults.max_limit, 1),
            snippet_max_chars=_int("snippet_max_chars", defaults.snippet_max_chars, 60),
        )
        self._cached_mtime = mtime
        self._cached_config = cfg
        return cfg


def extract_slot_time_from_line(line: str) -> str:
    """Extract a 24-hour HH:MM broadcast time from a transcript line, or '' if none found."""
    text = (line or "").strip()
    if not text:
        return ""

    colon_match = _COLON_TIME_RE.search(text)
    if colon_match:
        return f"{int(colon_match.group(1)):02d}:{int(colon_match.group(2)):02d}"

    for match in _FOUR_DIGIT_TIME_RE.finditer(text):
        hour = int(match.group(1))
        minute = int(match.group(2))
        num = hour * 100 + minute
        # Avoid mistaking calendar years (e.g., 1947, 2025, 2026) for broadcast times.
        if 1900 <= num <= 2099:
            # Allow 1900–2059 only when it looks like a broadcast slot at/near line start or after "At ".
            prefix = text[: match.start()].strip().lower()
            if prefix and not prefix.endswith(("at", "ಬೆಳಿಗ್ಗೆ", "ಮಧ್ಯಾಹ್ನ", "ಸಂಜೆ", "ರಾತ್ರಿ")):
                continue
        if 5 <= hour <= 23:
            return f"{hour:02d}:{minute:02d}"
    return ""


def build_snippet(content: str, query: str, *, max_chars: int = 180) -> tuple[str, list[list[int]]]:
    """Return a centered snippet and safe [start, end] highlight ranges for query terms."""
    text = " ".join((content or "").split())
    if not text:
        return "", []

    terms = [t.lower() for t in _TOKEN_RE.findall(query or "") if len(t) >= 2]
    if not terms and (query or "").strip():
        terms = [(query or "").strip().lower()]

    lower_text = text.lower()
    first_pos = -1
    for term in terms:
        pos = lower_text.find(term)
        if pos != -1 and (first_pos == -1 or pos < first_pos):
            first_pos = pos

    if len(text) <= max_chars:
        snippet = text
    else:
        if first_pos == -1:
            start = 0
        else:
            start = max(0, first_pos - max_chars // 3)
        end = min(len(text), start + max_chars)
        if end - start < max_chars:
            start = max(0, end - max_chars)
        snippet = text[start:end].strip()
        if start > 0:
            snippet = "…" + snippet
        if end < len(text):
            snippet = snippet + "…"

    # Compute non-overlapping [start, end] highlight ranges inside snippet
    lower_snip = snippet.lower()
    raw_ranges: list[tuple[int, int]] = []
    for term in sorted(set(terms), key=len, reverse=True):
        idx = 0
        while True:
            found = lower_snip.find(term, idx)
            if found == -1:
                break
            raw_ranges.append((found, found + len(term)))
            idx = found + len(term)

    raw_ranges.sort()
    merged: list[list[int]] = []
    for s, e in raw_ranges:
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return snippet, merged


def _build_fts_query(query: str) -> str:
    tokens = _TOKEN_RE.findall(query or "")
    if not tokens:
        return ""
    escaped = [f'"{tok.replace(chr(34), "")}"*' for tok in tokens if tok.replace('"', "")]
    return " ".join(escaped)


class TranscriptSearchRepository:
    """SQLite FTS5 incremental index over cleaned Kannada/English bulletin transcripts."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._db = database
        self._sync_lock = threading.Lock()
        self._last_sync_monotonic: float = 0.0
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transcript_index_files (
                    file_key TEXT PRIMARY KEY,
                    station_id TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    lang TEXT NOT NULL,
                    broadcast_date TEXT NOT NULL,
                    mtime_ns INTEGER NOT NULL,
                    size INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS transcript_segments (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    file_key TEXT NOT NULL,
                    station_id TEXT NOT NULL,
                    broadcast_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    lang TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    line_no INTEGER NOT NULL,
                    content TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_transcript_segments_file_key
                ON transcript_segments(file_key)
                """
            )
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_transcript_segments_station_date
                ON transcript_segments(station_id, broadcast_date DESC)
                """
            )
            conn.execute(
                """
                CREATE VIRTUAL TABLE IF NOT EXISTS transcript_fts USING fts5(
                    content,
                    content='transcript_segments',
                    content_rowid='id',
                    tokenize='unicode61'
                )
                """
            )
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS transcript_segments_ai
                AFTER INSERT ON transcript_segments BEGIN
                    INSERT INTO transcript_fts(rowid, content) VALUES (new.id, new.content);
                END
                """
            )
            conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS transcript_segments_ad
                AFTER DELETE ON transcript_segments BEGIN
                    INSERT INTO transcript_fts(transcript_fts, rowid, content)
                    VALUES ('delete', old.id, old.content);
                END
                """
            )

    def _discover_files(
        self,
        transcripts_dir: Path | None,
        variants: tuple[str, ...],
    ) -> dict[str, tuple[Path, str, str, str, str, int, int]]:
        """Discover indexable cleaned transcript files keyed by '<station_id>/<filename>'."""
        discovered: dict[str, tuple[Path, str, str, str, str, int, int]] = {}
        if transcripts_dir is None or not transcripts_dir.is_dir():
            return discovered

        active_suffixes = [
            _VARIANT_SUFFIXES[v] for v in variants if v in _VARIANT_SUFFIXES
        ]
        if not active_suffixes:
            return discovered

        for station_dir in sorted(transcripts_dir.iterdir()):
            if not station_dir.is_dir() or station_dir.is_symlink():
                continue
            station_id = station_dir.name
            if len(station_id) > 128 or not _STATION_RE.fullmatch(station_id):
                continue

            for path in station_dir.rglob("*.txt"):
                if path.is_symlink() or not path.is_file():
                    continue
                rel_parts = path.relative_to(station_dir).parts
                if any(part.startswith((".", "_")) for part in rel_parts):
                    continue
                lang = ""
                for suffix, lang_code in active_suffixes:
                    if path.name.endswith(suffix):
                        lang = lang_code
                        break
                if not lang:
                    continue
                try:
                    st = path.stat()
                except OSError:
                    continue
                bdate = parse_broadcast_date_from_filename(path)
                date_str = bdate.isoformat() if bdate else ""
                file_key = f"{station_id}/{path.name}"
                discovered[file_key] = (
                    path,
                    station_id,
                    path.name,
                    lang,
                    date_str,
                    int(st.st_mtime_ns),
                    int(st.st_size),
                )
        return discovered

    def sync_index(
        self,
        transcripts_dir: Path | None,
        *,
        variants: tuple[str, ...] = ("clean_kannada", "english"),
        force: bool = False,
        ttl_seconds: int = 300,
    ) -> dict[str, Any]:
        """Incrementally sync cleaned transcripts on disk into SQLite FTS5."""
        now = time.monotonic()
        if not force and ttl_seconds > 0 and (now - self._last_sync_monotonic) < ttl_seconds:
            return self.get_stats()

        with self._sync_lock:
            now = time.monotonic()
            if not force and ttl_seconds > 0 and (now - self._last_sync_monotonic) < ttl_seconds:
                return self.get_stats()

            t0 = time.monotonic()
            discovered = self._discover_files(transcripts_dir, variants)

            with self._db.read_connection() as conn:
                existing_rows = conn.execute(
                    "SELECT file_key, mtime_ns, size FROM transcript_index_files"
                ).fetchall()
            existing = {
                str(r["file_key"]): (int(r["mtime_ns"]), int(r["size"])) for r in existing_rows
            }

            to_prune = [fk for fk in existing if fk not in discovered]
            to_index = [
                fk
                for fk, meta in discovered.items()
                if existing.get(fk) != (meta[5], meta[6])
            ]
            skipped = len(discovered) - len(to_index)

            if to_prune or to_index:
                with self._db.write_transaction() as conn:
                    for fk in to_prune:
                        conn.execute("DELETE FROM transcript_segments WHERE file_key = ?", (fk,))
                        conn.execute("DELETE FROM transcript_index_files WHERE file_key = ?", (fk,))

                    for fk in to_index:
                        path, station_id, filename, lang, date_str, mtime_ns, size = discovered[fk]
                        conn.execute("DELETE FROM transcript_segments WHERE file_key = ?", (fk,))
                        try:
                            raw_text = path.read_text(encoding="utf-8", errors="replace")
                        except OSError:
                            continue

                        rows_to_insert: list[tuple[Any, ...]] = []
                        current_slot_time = ""
                        for line_no, raw_line in enumerate(raw_text.splitlines(), start=1):
                            cleaned = " ".join(raw_line.split())
                            if not cleaned:
                                continue
                            detected_time = extract_slot_time_from_line(cleaned)
                            if detected_time:
                                current_slot_time = detected_time
                            rows_to_insert.append(
                                (
                                    fk,
                                    station_id,
                                    date_str,
                                    current_slot_time,
                                    lang,
                                    filename,
                                    line_no,
                                    cleaned,
                                )
                            )

                        if rows_to_insert:
                            conn.executemany(
                                """
                                INSERT INTO transcript_segments (
                                    file_key, station_id, broadcast_date, slot_time,
                                    lang, filename, line_no, content
                                )
                                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                                """,
                                rows_to_insert,
                            )

                        conn.execute(
                            """
                            INSERT INTO transcript_index_files (
                                file_key, station_id, filename, lang, broadcast_date, mtime_ns, size
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?)
                            ON CONFLICT(file_key) DO UPDATE SET
                                station_id = excluded.station_id,
                                filename = excluded.filename,
                                lang = excluded.lang,
                                broadcast_date = excluded.broadcast_date,
                                mtime_ns = excluded.mtime_ns,
                                size = excluded.size
                            """,
                            (fk, station_id, filename, lang, date_str, mtime_ns, size),
                        )

            self._last_sync_monotonic = time.monotonic()
            stats = self.get_stats()
            stats.update(
                {
                    "files_indexed": len(to_index),
                    "files_skipped": skipped,
                    "files_pruned": len(to_prune),
                    "duration_ms": round((time.monotonic() - t0) * 1000.0, 1),
                }
            )
            return stats

    def get_stats(self) -> dict[str, Any]:
        with self._db.read_connection() as conn:
            files_row = conn.execute("SELECT COUNT(*) AS c FROM transcript_index_files").fetchone()
            segs_row = conn.execute("SELECT COUNT(*) AS c FROM transcript_segments").fetchone()
        return {
            "total_files": int(files_row["c"]) if files_row else 0,
            "total_segments": int(segs_row["c"]) if segs_row else 0,
        }

    def search(
        self,
        query: str,
        *,
        station_id: str | None = None,
        lang: str | None = None,
        limit: int = 30,
    ) -> list[dict[str, Any]]:
        """Search indexed transcript segments via FTS5 with automatic Kannada-friendly LIKE fallback."""
        clean_query = (query or "").strip()
        if not clean_query:
            return []

        where_clauses: list[str] = []
        base_params: list[Any] = []
        if station_id and station_id.strip():
            where_clauses.append("s.station_id = ?")
            base_params.append(station_id.strip())
        if lang and lang.strip().lower() in ("kn", "en"):
            where_clauses.append("s.lang = ?")
            base_params.append(lang.strip().lower())

        extra_where = (" AND " + " AND ".join(where_clauses)) if where_clauses else ""
        results: list[dict[str, Any]] = []
        seen_ids: set[int] = set()

        fts_expr = _build_fts_query(clean_query)
        with self._db.read_connection() as conn:
            if fts_expr:
                try:
                    fts_rows = conn.execute(
                        f"""
                        SELECT s.id, s.station_id, s.broadcast_date, s.slot_time,
                               s.lang, s.filename, s.line_no, s.content
                        FROM transcript_fts
                        JOIN transcript_segments s ON s.id = transcript_fts.rowid
                        WHERE transcript_fts MATCH ?{extra_where}
                        ORDER BY bm25(transcript_fts), s.broadcast_date DESC, s.slot_time DESC
                        LIMIT ?
                        """,
                        [fts_expr, *base_params, limit],
                    ).fetchall()
                    for row in fts_rows:
                        rid = int(row["id"])
                        seen_ids.add(rid)
                        results.append(dict(row))
                except sqlite3.OperationalError as exc:
                    _LOG.warning("FTS5 query fallback for %r: %s", clean_query, exc)

            remaining = limit - len(results)
            if remaining > 0:
                # Substring fallback (helpful for inflected Kannada words)
                like_pattern = f"%{clean_query}%"
                like_rows = conn.execute(
                    f"""
                    SELECT s.id, s.station_id, s.broadcast_date, s.slot_time,
                           s.lang, s.filename, s.line_no, s.content
                    FROM transcript_segments s
                    WHERE s.content LIKE ?{extra_where}
                    ORDER BY s.broadcast_date DESC, s.slot_time DESC, s.id DESC
                    LIMIT ?
                    """,
                    [like_pattern, *base_params, remaining + len(seen_ids)],
                ).fetchall()
                for row in like_rows:
                    rid = int(row["id"])
                    if rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                    results.append(dict(row))
                    if len(results) >= limit:
                        break

        return results
