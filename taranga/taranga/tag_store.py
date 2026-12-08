"""SQLite persistence layer for FM program topic tags.

This module intentionally has zero web-framework dependencies so it can be
reused by CLI tools, background jobs, or unit tests independently of FastAPI.
"""

from __future__ import annotations

from contextlib import contextmanager
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterator


def normalize_tag(raw: str) -> str:
    """Collapse surrounding/repeated whitespace in a user-entered tag."""
    return " ".join(str(raw or "").strip().split())


DEFAULT_SETTINGS: dict[str, str] = {
    "theme": "system",
    "font_size": "medium",
    "default_player_mode": "bottom",
    "auto_seek_enabled": "true",
    "show_english_text": "true",
    "default_archived_only": "false",
    "default_search_all_stations": "false",
}


class TagStore:
    """Thread-safe SQLite repository for per-program topic tags.

    Each program is uniquely identified by ``(station_id, schedule_date, slot_time)``.
    Program metadata (title text and archive MP3 file list) is denormalized onto
    each tag row so the Tags browser view can render and play audio across all
    stations in a single query without loading every station's JSON file.
    """

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self.init_db()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        """Create the database file, enable WAL mode, and ensure schema/indexes exist."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self._connect() as conn:
            # WAL allows concurrent readers while a tag write is in progress.
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS program_tags (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT NOT NULL,
                    station_name TEXT NOT NULL DEFAULT '',
                    schedule_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    tag TEXT NOT NULL COLLATE NOCASE,
                    program_kn TEXT NOT NULL DEFAULT '',
                    program_en TEXT NOT NULL DEFAULT '',
                    archive_files_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    UNIQUE(station_id, schedule_date, slot_time, tag)
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_program_tags_tag "
                "ON program_tags(tag COLLATE NOCASE)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_program_tags_program "
                "ON program_tags(station_id, schedule_date, slot_time)"
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS user_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
                )
                """
            )
            conn.commit()

    def _get_tags_for_program_unlocked(
        self,
        conn: sqlite3.Connection,
        station_id: str,
        schedule_date: str,
        slot_time: str,
    ) -> list[str]:
        rows = conn.execute(
            """
            SELECT tag FROM program_tags
            WHERE station_id = ? AND schedule_date = ? AND slot_time = ?
            ORDER BY tag COLLATE NOCASE ASC
            """,
            (station_id, schedule_date, slot_time),
        ).fetchall()
        return [r[0] for r in rows]

    def list_tags(self) -> dict[str, Any]:
        """Return aggregate tag counts and a ``station|date|time -> [tags]`` lookup map."""
        with self._lock, self._connect() as conn:
            tag_rows = conn.execute(
                """
                SELECT MIN(tag) AS display_tag, COUNT(*) AS cnt
                FROM program_tags
                GROUP BY LOWER(tag)
                ORDER BY cnt DESC, LOWER(tag) ASC
                """
            ).fetchall()
            tags = [{"tag": r[0], "count": r[1]} for r in tag_rows]

            prog_rows = conn.execute(
                """
                SELECT station_id, schedule_date, slot_time, tag
                FROM program_tags
                ORDER BY tag COLLATE NOCASE ASC
                """
            ).fetchall()
            by_program: dict[str, list[str]] = {}
            for st_id, sched_date, slot_time, tag in prog_rows:
                key = f"{st_id}|{sched_date}|{slot_time}"
                by_program.setdefault(key, []).append(tag)

        return {"tags": tags, "by_program": by_program}

    def list_tagged_programs(self, tag_filter: str = "") -> dict[str, Any]:
        """Return all programs matching ``tag_filter`` (or every tagged program if empty)."""
        norm_filter = normalize_tag(tag_filter)
        with self._lock, self._connect() as conn:
            if norm_filter:
                rows = conn.execute(
                    """
                    SELECT station_id, station_name, schedule_date, slot_time,
                           program_kn, program_en, archive_files_json
                    FROM program_tags
                    WHERE tag = ? COLLATE NOCASE
                    ORDER BY schedule_date DESC, slot_time ASC, station_id ASC
                    """,
                    (norm_filter,),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT station_id, MAX(station_name), schedule_date, slot_time,
                           MAX(program_kn), MAX(program_en), MAX(archive_files_json)
                    FROM program_tags
                    GROUP BY station_id, schedule_date, slot_time
                    ORDER BY schedule_date DESC, slot_time ASC, station_id ASC
                    """
                ).fetchall()

            programs: list[dict[str, Any]] = []
            for st_id, st_name, sched_date, slot_time, prog_kn, prog_en, files_json in rows:
                try:
                    archive_files = json.loads(files_json or "[]")
                except json.JSONDecodeError:
                    archive_files = []
                prog_tags = self._get_tags_for_program_unlocked(conn, st_id, sched_date, slot_time)
                programs.append(
                    {
                        "station_id": st_id,
                        "station_name": st_name or st_id,
                        "schedule_date": sched_date,
                        "time": slot_time,
                        "program": {"kn": prog_kn, "en": prog_en},
                        "archive_files": archive_files,
                        "archived": len(archive_files) > 0,
                        "tags": prog_tags,
                    }
                )

        return {"tag": norm_filter, "programs": programs}

    def add_tags(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        raw_tags: list[str] | str,
        station_name: str = "",
        program_kn: str = "",
        program_en: str = "",
        archive_files: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Attach one or more tags to a program and return its updated tag list."""
        st_id = station_id.strip()
        sched_date = schedule_date.strip()
        s_time = slot_time.strip()
        if isinstance(raw_tags, list):
            tags_to_add = [normalize_tag(t) for t in raw_tags]
        else:
            tags_to_add = [normalize_tag(t) for t in str(raw_tags or "").split(",")]
        tags_to_add = [t for t in tags_to_add if t]

        if not st_id or not sched_date or not s_time or not tags_to_add:
            raise ValueError("station_id, schedule_date, slot_time, and at least one tag are required")

        files_json = json.dumps(archive_files or [], ensure_ascii=False)

        with self._lock, self._connect() as conn:
            for tag in tags_to_add:
                conn.execute(
                    """
                    INSERT INTO program_tags (
                        station_id, station_name, schedule_date, slot_time,
                        tag, program_kn, program_en, archive_files_json
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(station_id, schedule_date, slot_time, tag) DO UPDATE SET
                        station_name = CASE WHEN excluded.station_name != '' THEN excluded.station_name ELSE program_tags.station_name END,
                        program_kn = CASE WHEN excluded.program_kn != '' THEN excluded.program_kn ELSE program_tags.program_kn END,
                        program_en = CASE WHEN excluded.program_en != '' THEN excluded.program_en ELSE program_tags.program_en END,
                        archive_files_json = CASE WHEN excluded.archive_files_json != '[]' THEN excluded.archive_files_json ELSE program_tags.archive_files_json END
                    """,
                    (
                        st_id,
                        station_name.strip(),
                        sched_date,
                        s_time,
                        tag,
                        program_kn.strip(),
                        program_en.strip(),
                        files_json,
                    ),
                )
            conn.commit()
            updated = self._get_tags_for_program_unlocked(conn, st_id, sched_date, s_time)

        return {"ok": True, "tags": updated}

    def remove_tag(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> dict[str, Any]:
        """Remove a single tag from a program and return its remaining tags."""
        st_id = station_id.strip()
        sched_date = schedule_date.strip()
        s_time = slot_time.strip()
        norm_tag = normalize_tag(tag)

        if not st_id or not sched_date or not s_time or not norm_tag:
            raise ValueError("station_id, schedule_date, slot_time, and tag are required")

        with self._lock, self._connect() as conn:
            conn.execute(
                """
                DELETE FROM program_tags
                WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag = ? COLLATE NOCASE
                """,
                (st_id, sched_date, s_time, norm_tag),
            )
            conn.commit()
            remaining = self._get_tags_for_program_unlocked(conn, st_id, sched_date, s_time)

        return {"ok": True, "tags": remaining}

    def rename_tag(self, *, old_tag: str, new_tag: str) -> dict[str, Any]:
        """Rename a tag across all attached programs, merging cleanly if new_tag already exists."""
        old_norm = normalize_tag(old_tag)
        new_norm = normalize_tag(new_tag)
        if not old_norm or not new_norm:
            raise ValueError("old_tag and new_tag are required")

        with self._lock, self._connect() as conn:
            # If a program already has both old_tag and new_tag, remove old_tag first
            # so the subsequent UPDATE never violates the UNIQUE constraint.
            if old_norm.lower() != new_norm.lower():
                conn.execute(
                    """
                    DELETE FROM program_tags
                    WHERE tag = ? COLLATE NOCASE
                      AND EXISTS (
                        SELECT 1 FROM program_tags p2
                        WHERE p2.station_id = program_tags.station_id
                          AND p2.schedule_date = program_tags.schedule_date
                          AND p2.slot_time = program_tags.slot_time
                          AND p2.tag = ? COLLATE NOCASE
                      )
                    """,
                    (old_norm, new_norm),
                )
            cur = conn.execute(
                "UPDATE program_tags SET tag = ? WHERE tag = ? COLLATE NOCASE",
                (new_norm, old_norm),
            )
            conn.commit()
            updated = cur.rowcount

        return {"ok": True, "old_tag": old_norm, "new_tag": new_norm, "updated": updated}

    def get_settings(self) -> dict[str, str]:
        """Return all user settings merged with defaults."""
        merged = dict(DEFAULT_SETTINGS)
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM user_settings").fetchall()
            for key, value in rows:
                merged[key] = value
        return merged

    def update_settings(self, updates: dict[str, Any]) -> dict[str, str]:
        """Persist one or more setting key/value pairs and return the full settings map."""
        if not isinstance(updates, dict):
            raise ValueError("settings payload must be a JSON object")
        with self._lock, self._connect() as conn:
            for key, value in updates.items():
                k = str(key).strip()
                if not k:
                    continue
                if isinstance(value, bool):
                    v = "true" if value else "false"
                else:
                    v = str(value).strip()
                conn.execute(
                    """
                    INSERT INTO user_settings (key, value, updated_at)
                    VALUES (?, ?, datetime('now'))
                    ON CONFLICT(key) DO UPDATE SET
                        value = excluded.value,
                        updated_at = datetime('now')
                    """,
                    (k, v),
                )
            rows = conn.execute("SELECT key, value FROM user_settings").fetchall()
        merged = dict(DEFAULT_SETTINGS)
        for key, value in rows:
            merged[key] = value
        return merged

    def reset_settings(self) -> dict[str, str]:
        """Clear saved user settings and return defaults."""
        with self._lock, self._connect() as conn:
            conn.execute("DELETE FROM user_settings")
        return dict(DEFAULT_SETTINGS)
