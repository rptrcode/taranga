"""SQLite repository and live YAML config provider for program reminders."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any

from app.core.config import load_yaml_mapping
from app.core.database import SQLiteDatabase

from .models import ProgramReminder, RemindersConfig, VALID_REPEAT_TYPES, VALID_WEEKDAYS

_LOG = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_repeat_days(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return tuple(str(d).upper() for d in parsed if str(d).upper() in VALID_WEEKDAYS)
    except ValueError:
        _LOG.warning("Invalid JSON in program_reminders.repeat_days_json; returning empty tuple")
    return ()


def _row_to_reminder(row: Any) -> ProgramReminder:
    return ProgramReminder(
        id=int(row["id"]),
        station_id=str(row["station_id"]),
        station_name=str(row["station_name"] or ""),
        program_kn=str(row["program_kn"] or ""),
        program_en=str(row["program_en"] or ""),
        program_rom=str(row["program_rom"] or ""),
        schedule_date=str(row["schedule_date"]),
        slot_time=str(row["slot_time"]),
        duration_minutes=int(row["duration_minutes"] or 30),
        repeat_type=str(row["repeat_type"] or "once"),
        repeat_days=_parse_repeat_days(row["repeat_days_json"]),
        repeat_until=str(row["repeat_until"] or ""),
        lead_minutes=int(row["lead_minutes"] if row["lead_minutes"] is not None else 10),
        enabled=bool(row["enabled"]),
        notes=str(row["notes"] or ""),
        sequence=int(row["sequence"] or 0),
        created_at=str(row["created_at"] or ""),
        updated_at=str(row["updated_at"] or ""),
    )


class RemindersRepository:
    """SQLite-backed persistence for the `program_reminders` table."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._db = database
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS program_reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT NOT NULL,
                    station_name TEXT NOT NULL DEFAULT '',
                    program_kn TEXT NOT NULL DEFAULT '',
                    program_en TEXT NOT NULL DEFAULT '',
                    program_rom TEXT NOT NULL DEFAULT '',
                    schedule_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    duration_minutes INTEGER NOT NULL DEFAULT 30,
                    repeat_type TEXT NOT NULL DEFAULT 'once',
                    repeat_days_json TEXT NOT NULL DEFAULT '[]',
                    repeat_until TEXT NOT NULL DEFAULT '',
                    lead_minutes INTEGER NOT NULL DEFAULT 10,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    notes TEXT NOT NULL DEFAULT '',
                    sequence INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def list_all(self) -> list[ProgramReminder]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, station_id, station_name, program_kn, program_en, program_rom,
                       schedule_date, slot_time, duration_minutes, repeat_type, repeat_days_json,
                       repeat_until, lead_minutes, enabled, notes, sequence, created_at, updated_at
                FROM program_reminders
                ORDER BY enabled DESC, slot_time ASC, schedule_date ASC, id DESC
                """
            ).fetchall()
        return [_row_to_reminder(row) for row in rows]

    def get_by_id(self, reminder_id: int) -> ProgramReminder | None:
        with self._db.read_connection() as conn:
            row = conn.execute(
                """
                SELECT id, station_id, station_name, program_kn, program_en, program_rom,
                       schedule_date, slot_time, duration_minutes, repeat_type, repeat_days_json,
                       repeat_until, lead_minutes, enabled, notes, sequence, created_at, updated_at
                FROM program_reminders
                WHERE id = ?
                """,
                (reminder_id,),
            ).fetchone()
        return _row_to_reminder(row) if row is not None else None

    def count_all(self) -> int:
        with self._db.read_connection() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM program_reminders").fetchone()
        return int(row["cnt"]) if row is not None else 0

    def create(self, reminder: ProgramReminder) -> ProgramReminder:
        now = _utc_now_iso()
        created_at = reminder.created_at or now
        updated_at = reminder.updated_at or now
        days_json = json.dumps(list(reminder.repeat_days))
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO program_reminders (
                    station_id, station_name, program_kn, program_en, program_rom,
                    schedule_date, slot_time, duration_minutes, repeat_type, repeat_days_json,
                    repeat_until, lead_minutes, enabled, notes, sequence, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    reminder.station_id,
                    reminder.station_name,
                    reminder.program_kn,
                    reminder.program_en,
                    reminder.program_rom,
                    reminder.schedule_date,
                    reminder.slot_time,
                    reminder.duration_minutes,
                    reminder.repeat_type,
                    days_json,
                    reminder.repeat_until,
                    reminder.lead_minutes,
                    1 if reminder.enabled else 0,
                    reminder.notes,
                    reminder.sequence,
                    created_at,
                    updated_at,
                ),
            )
            new_id = int(cursor.lastrowid or 0)
        saved = self.get_by_id(new_id)
        if saved is None:
            raise RuntimeError("Failed to read back newly created reminder")
        return saved

    def update(self, reminder: ProgramReminder) -> ProgramReminder:
        now = _utc_now_iso()
        days_json = json.dumps(list(reminder.repeat_days))
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                UPDATE program_reminders
                SET station_id = ?,
                    station_name = ?,
                    program_kn = ?,
                    program_en = ?,
                    program_rom = ?,
                    schedule_date = ?,
                    slot_time = ?,
                    duration_minutes = ?,
                    repeat_type = ?,
                    repeat_days_json = ?,
                    repeat_until = ?,
                    lead_minutes = ?,
                    enabled = ?,
                    notes = ?,
                    sequence = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    reminder.station_id,
                    reminder.station_name,
                    reminder.program_kn,
                    reminder.program_en,
                    reminder.program_rom,
                    reminder.schedule_date,
                    reminder.slot_time,
                    reminder.duration_minutes,
                    reminder.repeat_type,
                    days_json,
                    reminder.repeat_until,
                    reminder.lead_minutes,
                    1 if reminder.enabled else 0,
                    reminder.notes,
                    reminder.sequence,
                    now,
                    reminder.id,
                ),
            )
        saved = self.get_by_id(reminder.id)
        if saved is None:
            raise RuntimeError(f"Failed to read back updated reminder {reminder.id}")
        return saved

    def delete(self, reminder_id: int) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute("DELETE FROM program_reminders WHERE id = ?", (reminder_id,))
        return (cursor.rowcount or 0) > 0


class YamlRemindersConfigProvider:
    """Live mtime-cached loader for `config/reminders.yaml`."""

    def __init__(self, config_path: Path) -> None:
        self._path = Path(config_path)
        self._cached_mtime: float | None = None
        self._cached_config: RemindersConfig = RemindersConfig()

    def get_config(self) -> RemindersConfig:
        try:
            mtime = self._path.stat().st_mtime if self._path.is_file() else None
        except OSError:
            mtime = None

        if mtime is not None and mtime == self._cached_mtime:
            return self._cached_config

        raw = load_yaml_mapping(self._path) if mtime is not None else {}
        defaults = RemindersConfig()

        raw_presets = raw.get("lead_minutes_presets")
        if isinstance(raw_presets, list) and raw_presets:
            presets = tuple(
                sorted({max(0, int(v)) for v in raw_presets if isinstance(v, (int, float))})
            ) or defaults.lead_minutes_presets
        else:
            presets = defaults.lead_minutes_presets

        raw_repeats = raw.get("repeat_types")
        if isinstance(raw_repeats, list) and raw_repeats:
            repeats = tuple(
                str(r).strip().lower()
                for r in raw_repeats
                if str(r).strip().lower() in VALID_REPEAT_TYPES
            ) or defaults.repeat_types
        else:
            repeats = defaults.repeat_types

        def _int(key: str, fallback: int, *, minimum: int = 0) -> int:
            val = raw.get(key)
            if isinstance(val, (int, float)):
                return max(minimum, int(val))
            return fallback

        cfg = RemindersConfig(
            timezone=str(raw.get("timezone") or defaults.timezone).strip() or defaults.timezone,
            calendar_name=str(raw.get("calendar_name") or defaults.calendar_name).strip()
            or defaults.calendar_name,
            calendar_description=str(
                raw.get("calendar_description") or defaults.calendar_description
            ).strip()
            or defaults.calendar_description,
            calendar_refresh_minutes=_int(
                "calendar_refresh_minutes", defaults.calendar_refresh_minutes, minimum=5
            ),
            default_duration_minutes=_int(
                "default_duration_minutes", defaults.default_duration_minutes, minimum=5
            ),
            min_duration_minutes=_int(
                "min_duration_minutes", defaults.min_duration_minutes, minimum=1
            ),
            max_duration_minutes=_int(
                "max_duration_minutes", defaults.max_duration_minutes, minimum=15
            ),
            default_lead_minutes=_int("default_lead_minutes", defaults.default_lead_minutes),
            lead_minutes_presets=presets,
            repeat_types=repeats,
            public_base_url=str(raw.get("public_base_url") or "").strip().rstrip("/"),
            max_reminders=_int("max_reminders", defaults.max_reminders, minimum=1),
        )
        self._cached_mtime = mtime
        self._cached_config = cfg
        return cfg
