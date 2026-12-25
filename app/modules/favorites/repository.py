"""SQLite repository for shared/legacy favorites."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from app.core.database import SQLiteDatabase

from .models import FavoriteProgram

_LOG = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_archive_files(raw: str | None) -> list[dict[str, Any]]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [entry for entry in parsed if isinstance(entry, dict)]
    except ValueError:
        _LOG.warning("Invalid JSON in favorites.archive_files; returning empty list")
    return []


class FavoritesRepository:
    """SQLite-backed persistence for the `favorites` table."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._db = database
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS favorites (
                    station_id TEXT NOT NULL,
                    station_name TEXT NOT NULL DEFAULT '',
                    schedule_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    program_kn TEXT NOT NULL DEFAULT '',
                    program_en TEXT NOT NULL DEFAULT '',
                    program_rom TEXT NOT NULL DEFAULT '',
                    archive_files_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (station_id, schedule_date, slot_time)
                )
                """
            )

    def list_all(self) -> list[FavoriteProgram]:
        """Return all saved favorites ordered by newest created_at, then date/time."""
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT station_id, station_name, schedule_date, slot_time,
                       program_kn, program_en, program_rom, archive_files_json, created_at
                FROM favorites
                ORDER BY created_at DESC, schedule_date DESC, slot_time ASC
                """
            ).fetchall()
        return [
            FavoriteProgram(
                station_id=str(row["station_id"]),
                station_name=str(row["station_name"] or ""),
                schedule_date=str(row["schedule_date"]),
                slot_time=str(row["slot_time"]),
                program_kn=str(row["program_kn"] or ""),
                program_en=str(row["program_en"] or ""),
                program_rom=str(row["program_rom"] or ""),
                archive_files=_parse_archive_files(row["archive_files_json"]),
                created_at=str(row["created_at"] or ""),
            )
            for row in rows
        ]

    def exists(self, station_id: str, schedule_date: str, slot_time: str) -> bool:
        """Return True if the slot is already saved in favorites."""
        with self._db.read_connection() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM favorites
                WHERE station_id = ? AND schedule_date = ? AND slot_time = ?
                """,
                (station_id, schedule_date, slot_time),
            ).fetchone()
        return row is not None

    def upsert(self, item: FavoriteProgram) -> FavoriteProgram:
        """Insert or update a favorite broadcast slot."""
        created_at = item.created_at or _utc_now_iso()
        archive_json = json.dumps(item.archive_files, ensure_ascii=False)
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO favorites (
                    station_id, station_name, schedule_date, slot_time,
                    program_kn, program_en, program_rom, archive_files_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(station_id, schedule_date, slot_time) DO UPDATE SET
                    station_name = excluded.station_name,
                    program_kn = excluded.program_kn,
                    program_en = excluded.program_en,
                    program_rom = excluded.program_rom,
                    archive_files_json = excluded.archive_files_json
                """,
                (
                    item.station_id,
                    item.station_name,
                    item.schedule_date,
                    item.slot_time,
                    item.program_kn,
                    item.program_en,
                    item.program_rom,
                    archive_json,
                    created_at,
                ),
            )
        return FavoriteProgram(
            station_id=item.station_id,
            station_name=item.station_name,
            schedule_date=item.schedule_date,
            slot_time=item.slot_time,
            program_kn=item.program_kn,
            program_en=item.program_en,
            program_rom=item.program_rom,
            archive_files=list(item.archive_files),
            created_at=created_at,
        )

    def delete(self, station_id: str, schedule_date: str, slot_time: str) -> bool:
        """Delete a favorite entry by composite key, returning whether a row was removed."""
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                DELETE FROM favorites
                WHERE station_id = ? AND schedule_date = ? AND slot_time = ?
                """,
                (station_id, schedule_date, slot_time),
            )
        return cursor.rowcount > 0


class FileSystemScheduleLookup:
    """Read-only lookup of `web/data/<station_id>.json` for favorite enrichment."""

    def __init__(self, web_dir: Path | str) -> None:
        self._data_dir = Path(web_dir) / "data"

    def load_station_schedule(self, station_id: str) -> dict[str, Any] | None:
        root = self._data_dir.resolve()
        candidate = root / f"{station_id}.json"
        if candidate.is_symlink():
            return None
        path = candidate.resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return None
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            return loaded if isinstance(loaded, dict) else None
        except (OSError, ValueError) as exc:
            _LOG.warning("Unable to read schedule JSON %s for favorite enrichment: %s", path, exc)
            return None
