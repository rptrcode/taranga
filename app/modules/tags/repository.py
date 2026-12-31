"""SQLite repository and mtime-cached schedule corpus reader for the tags module."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
from typing import Any

from app.core.database import SQLiteDatabase
from app.modules.settings import SettingsService, parse_tag_preference

from .models import (
    ManualTagRecord,
    ScheduleBroadcast,
    TagExclusionRecord,
    TagRuleRecord,
)

_LOG = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _load_json_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except ValueError:
        _LOG.warning("Corrupt JSON list encountered in tags SQLite column; using empty list")
        return []


class TagsRepository:
    """SQLite-backed store for `program_tags`, `tag_rules`, and `tag_exclusions`."""

    def __init__(self, database: SQLiteDatabase) -> None:
        self._db = database
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS program_tags (
                    station_id TEXT NOT NULL,
                    station_name TEXT NOT NULL DEFAULT '',
                    schedule_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    tag_lower TEXT NOT NULL,
                    program_kn TEXT NOT NULL DEFAULT '',
                    program_en TEXT NOT NULL DEFAULT '',
                    archive_files_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (station_id, schedule_date, slot_time, tag_lower)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tag_rules (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tag TEXT NOT NULL,
                    tag_lower TEXT NOT NULL,
                    keywords_json TEXT NOT NULL DEFAULT '[]',
                    station_id TEXT NOT NULL DEFAULT '',
                    slot_time TEXT NOT NULL DEFAULT '',
                    time_tolerance_min INTEGER NOT NULL DEFAULT 5,
                    weekday TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tag_exclusions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    station_id TEXT NOT NULL,
                    schedule_date TEXT NOT NULL,
                    slot_time TEXT NOT NULL,
                    tag TEXT NOT NULL,
                    tag_lower TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    UNIQUE (station_id, schedule_date, slot_time, tag_lower)
                )
                """
            )

    def list_manual_tags(self) -> list[ManualTagRecord]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT station_id, station_name, schedule_date, slot_time,
                       tag, program_kn, program_en, archive_files_json, created_at
                FROM program_tags
                ORDER BY schedule_date DESC, slot_time ASC, tag_lower ASC
                """
            ).fetchall()
        return [
            ManualTagRecord(
                station_id=str(row["station_id"]),
                station_name=str(row["station_name"] or ""),
                schedule_date=str(row["schedule_date"]),
                slot_time=str(row["slot_time"]),
                tag=str(row["tag"]),
                program_kn=str(row["program_kn"] or ""),
                program_en=str(row["program_en"] or ""),
                archive_files=[
                    item for item in _load_json_list(row["archive_files_json"]) if isinstance(item, dict)
                ],
                created_at=str(row["created_at"] or ""),
            )
            for row in rows
        ]

    def add_manual_tags(
        self,
        *,
        station_id: str,
        station_name: str,
        schedule_date: str,
        slot_time: str,
        tags: list[str],
        program_kn: str,
        program_en: str,
        archive_files: list[dict[str, Any]],
    ) -> list[str]:
        now = _utc_now_iso()
        archive_json = json.dumps(archive_files, ensure_ascii=False)
        with self._db.write_transaction() as conn:
            for tag in tags:
                tag_lower = tag.lower()
                conn.execute(
                    """
                    INSERT INTO program_tags (
                        station_id, station_name, schedule_date, slot_time,
                        tag, tag_lower, program_kn, program_en, archive_files_json, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(station_id, schedule_date, slot_time, tag_lower) DO UPDATE SET
                        tag = excluded.tag,
                        station_name = CASE WHEN excluded.station_name != '' THEN excluded.station_name ELSE program_tags.station_name END,
                        program_kn = CASE WHEN excluded.program_kn != '' THEN excluded.program_kn ELSE program_tags.program_kn END,
                        program_en = CASE WHEN excluded.program_en != '' THEN excluded.program_en ELSE program_tags.program_en END,
                        archive_files_json = CASE WHEN excluded.archive_files_json != '[]' THEN excluded.archive_files_json ELSE program_tags.archive_files_json END
                    """,
                    (
                        station_id,
                        station_name,
                        schedule_date,
                        slot_time,
                        tag,
                        tag_lower,
                        program_kn,
                        program_en,
                        archive_json,
                        now,
                    ),
                )
                # Re-attaching a tag manually clears any single-date exclusion for that same broadcast.
                conn.execute(
                    """
                    DELETE FROM tag_exclusions
                    WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                    """,
                    (station_id, schedule_date, slot_time, tag_lower),
                )
        return list(tags)

    def delete_manual_tag(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                DELETE FROM program_tags
                WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                """,
                (station_id, schedule_date, slot_time, tag.lower()),
            )
        return cursor.rowcount > 0

    def rename_tag(self, *, old_tag: str, new_tag: str) -> dict[str, int]:
        """Atomically rename or merge a tag across manual tags, rules, and exclusions."""
        old_lower = old_tag.lower()
        new_lower = new_tag.lower()
        now = _utc_now_iso()
        with self._db.write_transaction() as conn:
            # Merge manual tags without violating the composite primary key when target tag already exists.
            existing_old_tags = conn.execute(
                "SELECT station_id, schedule_date, slot_time FROM program_tags WHERE tag_lower = ?",
                (old_lower,),
            ).fetchall()
            tags_updated = 0
            for row in existing_old_tags:
                if old_lower != new_lower:
                    conflict = conn.execute(
                        """
                        SELECT 1 FROM program_tags
                        WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                        """,
                        (row["station_id"], row["schedule_date"], row["slot_time"], new_lower),
                    ).fetchone()
                    if conflict:
                        conn.execute(
                            """
                            DELETE FROM program_tags
                            WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                            """,
                            (row["station_id"], row["schedule_date"], row["slot_time"], old_lower),
                        )
                        tags_updated += 1
                        continue
                conn.execute(
                    """
                    UPDATE program_tags SET tag = ?, tag_lower = ?
                    WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                    """,
                    (new_tag, new_lower, row["station_id"], row["schedule_date"], row["slot_time"], old_lower),
                )
                tags_updated += 1

            rules_cursor = conn.execute(
                "UPDATE tag_rules SET tag = ?, tag_lower = ?, updated_at = ? WHERE tag_lower = ?",
                (new_tag, new_lower, now, old_lower),
            )

            existing_old_excl = conn.execute(
                "SELECT id, station_id, schedule_date, slot_time FROM tag_exclusions WHERE tag_lower = ?",
                (old_lower,),
            ).fetchall()
            exclusions_updated = 0
            for row in existing_old_excl:
                if old_lower != new_lower:
                    conflict = conn.execute(
                        """
                        SELECT 1 FROM tag_exclusions
                        WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                        """,
                        (row["station_id"], row["schedule_date"], row["slot_time"], new_lower),
                    ).fetchone()
                    if conflict:
                        conn.execute("DELETE FROM tag_exclusions WHERE id = ?", (row["id"],))
                        exclusions_updated += 1
                        continue
                conn.execute(
                    "UPDATE tag_exclusions SET tag = ?, tag_lower = ? WHERE id = ?",
                    (new_tag, new_lower, row["id"]),
                )
                exclusions_updated += 1

        return {
            "programs_updated": tags_updated,
            "rules_updated": rules_cursor.rowcount,
            "exclusions_updated": exclusions_updated,
        }

    def list_rules(self) -> list[TagRuleRecord]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, tag, keywords_json, station_id, slot_time,
                       time_tolerance_min, weekday, enabled, created_at, updated_at
                FROM tag_rules
                ORDER BY id ASC
                """
            ).fetchall()
        return [self._row_to_rule(row) for row in rows]

    def get_rule(self, rule_id: int) -> TagRuleRecord | None:
        with self._db.read_connection() as conn:
            row = conn.execute(
                """
                SELECT id, tag, keywords_json, station_id, slot_time,
                       time_tolerance_min, weekday, enabled, created_at, updated_at
                FROM tag_rules WHERE id = ?
                """,
                (rule_id,),
            ).fetchone()
        return self._row_to_rule(row) if row is not None else None

    def add_rule(
        self,
        *,
        tag: str,
        keywords: list[str],
        station_id: str,
        slot_time: str,
        time_tolerance_min: int,
        weekday: str,
        enabled: bool,
    ) -> TagRuleRecord:
        now = _utc_now_iso()
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                INSERT INTO tag_rules (
                    tag, tag_lower, keywords_json, station_id, slot_time,
                    time_tolerance_min, weekday, enabled, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tag,
                    tag.lower(),
                    json.dumps(keywords, ensure_ascii=False),
                    station_id,
                    slot_time,
                    time_tolerance_min,
                    weekday,
                    1 if enabled else 0,
                    now,
                    now,
                ),
            )
            rule_id = int(cursor.lastrowid)
        return TagRuleRecord(
            id=rule_id,
            tag=tag,
            keywords=list(keywords),
            station_id=station_id,
            slot_time=slot_time,
            time_tolerance_min=time_tolerance_min,
            weekday=weekday,
            enabled=enabled,
            created_at=now,
            updated_at=now,
        )

    def update_rule(
        self,
        rule_id: int,
        *,
        tag: str,
        keywords: list[str],
        station_id: str,
        slot_time: str,
        time_tolerance_min: int,
        weekday: str,
        enabled: bool,
    ) -> TagRuleRecord | None:
        now = _utc_now_iso()
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                UPDATE tag_rules
                SET tag = ?, tag_lower = ?, keywords_json = ?, station_id = ?, slot_time = ?,
                    time_tolerance_min = ?, weekday = ?, enabled = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    tag,
                    tag.lower(),
                    json.dumps(keywords, ensure_ascii=False),
                    station_id,
                    slot_time,
                    time_tolerance_min,
                    weekday,
                    1 if enabled else 0,
                    now,
                    rule_id,
                ),
            )
            if cursor.rowcount == 0:
                return None
        return self.get_rule(rule_id)

    def delete_rule(self, rule_id: int) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute("DELETE FROM tag_rules WHERE id = ?", (rule_id,))
        return cursor.rowcount > 0

    def list_exclusions(self) -> list[TagExclusionRecord]:
        with self._db.read_connection() as conn:
            rows = conn.execute(
                """
                SELECT id, station_id, schedule_date, slot_time, tag, created_at
                FROM tag_exclusions
                ORDER BY created_at DESC, id DESC
                """
            ).fetchall()
        return [
            TagExclusionRecord(
                id=int(row["id"]),
                station_id=str(row["station_id"]),
                schedule_date=str(row["schedule_date"]),
                slot_time=str(row["slot_time"]),
                tag=str(row["tag"]),
                created_at=str(row["created_at"] or ""),
            )
            for row in rows
        ]

    def add_exclusion(
        self,
        *,
        station_id: str,
        schedule_date: str,
        slot_time: str,
        tag: str,
    ) -> TagExclusionRecord:
        now = _utc_now_iso()
        tag_lower = tag.lower()
        with self._db.write_transaction() as conn:
            conn.execute(
                """
                INSERT INTO tag_exclusions (station_id, schedule_date, slot_time, tag, tag_lower, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(station_id, schedule_date, slot_time, tag_lower) DO UPDATE SET
                    tag = excluded.tag
                """,
                (station_id, schedule_date, slot_time, tag, tag_lower, now),
            )
            row = conn.execute(
                """
                SELECT id, station_id, schedule_date, slot_time, tag, created_at
                FROM tag_exclusions
                WHERE station_id = ? AND schedule_date = ? AND slot_time = ? AND tag_lower = ?
                """,
                (station_id, schedule_date, slot_time, tag_lower),
            ).fetchone()
        assert row is not None
        return TagExclusionRecord(
            id=int(row["id"]),
            station_id=str(row["station_id"]),
            schedule_date=str(row["schedule_date"]),
            slot_time=str(row["slot_time"]),
            tag=str(row["tag"]),
            created_at=str(row["created_at"] or ""),
        )

    def delete_exclusion(self, exclusion_id: int) -> bool:
        with self._db.write_transaction() as conn:
            cursor = conn.execute("DELETE FROM tag_exclusions WHERE id = ?", (exclusion_id,))
        return cursor.rowcount > 0

    def cleanup_stale_exclusions(self) -> int:
        """Delete exclusions whose tag has no enabled auto-tag rule."""
        with self._db.write_transaction() as conn:
            cursor = conn.execute(
                """
                DELETE FROM tag_exclusions
                WHERE tag_lower NOT IN (
                    SELECT DISTINCT tag_lower FROM tag_rules WHERE enabled = 1
                )
                """
            )
        return cursor.rowcount

    @staticmethod
    def _row_to_rule(row: Any) -> TagRuleRecord:
        return TagRuleRecord(
            id=int(row["id"]),
            tag=str(row["tag"]),
            keywords=[str(item) for item in _load_json_list(row["keywords_json"]) if str(item).strip()],
            station_id=str(row["station_id"] or ""),
            slot_time=str(row["slot_time"] or ""),
            time_tolerance_min=int(row["time_tolerance_min"] or 0),
            weekday=str(row["weekday"] or ""),
            enabled=bool(row["enabled"]),
            created_at=str(row["created_at"] or ""),
            updated_at=str(row["updated_at"] or ""),
        )


class FileSystemScheduleCorpusProvider:
    """`mtime`-cached scanner of `web/data/<station_id>.json` files for live auto-tag evaluation."""

    def __init__(self, web_dir: Path) -> None:
        self._data_dir = Path(web_dir) / "data"
        self._lock = threading.Lock()
        self._cached_sig: tuple[tuple[str, int, int], ...] | None = None
        self._cached_broadcasts: list[ScheduleBroadcast] = []

    def load_broadcasts(self) -> list[ScheduleBroadcast]:
        if not self._data_dir.is_dir():
            return []
        files = sorted(
            p
            for p in self._data_dir.glob("*.json")
            if p.name != "stations.json"
            and not p.name.startswith(".")
            and not p.is_symlink()
            and p.is_file()
        )
        sig_items: list[tuple[str, int, int]] = []
        for path in files:
            try:
                st = path.stat()
                sig_items.append((path.name, st.st_mtime_ns, st.st_size))
            except OSError as exc:
                _LOG.warning("Skipping unreadable schedule JSON stat %s: %s", path, exc)
        sig = tuple(sig_items)

        with self._lock:
            if self._cached_sig == sig:
                return list(self._cached_broadcasts)

        broadcasts: list[ScheduleBroadcast] = []
        for path in files:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                _LOG.warning("Skipping unreadable schedule JSON %s: %s", path, exc)
                continue
            if not isinstance(data, dict):
                continue
            station_id = str(data.get("station_id") or path.stem)
            station_name = str(data.get("station_name") or station_id)
            raw_days = data.get("days")
            day_pairs: list[tuple[str, list[Any]]] = []
            if isinstance(raw_days, dict):
                for date_key, day_entry in raw_days.items():
                    sched_date = str(date_key or "").strip()
                    if not sched_date:
                        continue
                    slots = (
                        day_entry.get("slots") or []
                        if isinstance(day_entry, dict)
                        else (day_entry if isinstance(day_entry, list) else [])
                    )
                    day_pairs.append((sched_date, list(slots)))
            elif isinstance(raw_days, list):
                for day in raw_days:
                    if not isinstance(day, dict):
                        continue
                    sched_date = str(day.get("date") or "").strip()
                    if sched_date:
                        day_pairs.append((sched_date, list(day.get("slots") or [])))

            for sched_date, slots in day_pairs:
                for slot in slots:
                    if not isinstance(slot, dict):
                        continue
                    slot_time = str(slot.get("time") or "").strip()
                    if not slot_time:
                        continue
                    prog = slot.get("program")
                    prog_kn = slot.get("program_kn") or (
                        prog.get("kn") if isinstance(prog, dict) else (prog if isinstance(prog, str) else "")
                    )
                    prog_en = slot.get("program_en") or (prog.get("en") if isinstance(prog, dict) else "")
                    prog_rom = slot.get("program_rom") or (prog.get("rom") if isinstance(prog, dict) else "")
                    broadcasts.append(
                        ScheduleBroadcast(
                            station_id=station_id,
                            station_name=station_name,
                            schedule_date=sched_date,
                            slot_time=slot_time,
                            program_kn=str(prog_kn or ""),
                            program_en=str(prog_en or ""),
                            program_rom=str(prog_rom or ""),
                            heading={
                                str(key): str(value)
                                for key, value in (slot.get("heading") or {}).items()
                            }
                            if isinstance(slot.get("heading"), dict)
                            else {},
                            subheading={
                                str(key): str(value)
                                for key, value in (slot.get("subheading") or {}).items()
                            }
                            if isinstance(slot.get("subheading"), dict)
                            else {},
                            archive_files=list(slot.get("archive_files") or []),
                            syndicated_id=str(slot.get("syndicated_id") or "").strip(),
                        )
                    )

        with self._lock:
            self._cached_sig = sig
            self._cached_broadcasts = broadcasts
            return list(broadcasts)


class SettingsTagVisibilityProvider:
    """Adapter exposing `hidden_tags` from `SettingsService` behind a narrow Protocol."""

    def __init__(self, settings_service: SettingsService) -> None:
        self._settings = settings_service

    def get_hidden_tags(self) -> set[str]:
        all_settings = self._settings.get_settings(is_admin=True)
        return {tag.lower() for tag in parse_tag_preference(all_settings.get("hidden_tags", ""))}
