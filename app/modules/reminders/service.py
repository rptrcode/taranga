"""Pure domain service for program reminders and RFC 5545 calendar sync."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Any

from app.core.exceptions import NotFoundError, ValidationError

from .ics_builder import build_calendar_ics, build_google_calendar_url
from .interfaces import RemindersConfigProviderProtocol, RemindersRepositoryProtocol
from .models import ProgramReminder, RemindersConfig, VALID_REPEAT_TYPES, VALID_WEEKDAYS

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")
_DAY_ORDER = {day: idx for idx, day in enumerate(VALID_WEEKDAYS)}


def _normalize_date(value: str, field_name: str, *, allow_empty: bool = False) -> str:
    text = (value or "").strip()
    if not text and allow_empty:
        return ""
    if not _DATE_RE.match(text):
        raise ValidationError(f"{field_name} must be in YYYY-MM-DD format")
    try:
        datetime.strptime(text, "%Y-%m-%d")
    except ValueError as exc:
        raise ValidationError(f"{field_name} is not a valid calendar date") from exc
    return text


def _normalize_time(value: str) -> str:
    text = (value or "").strip()
    match = _TIME_RE.match(text)
    if not match:
        raise ValidationError("slot_time must be in HH:MM (24-hour) format")
    return f"{int(match.group(1)):02d}:{int(match.group(2)):02d}"


def _normalize_repeat_type(value: str, allowed: tuple[str, ...]) -> str:
    cleaned = (value or "once").strip().lower()
    if cleaned not in VALID_REPEAT_TYPES or cleaned not in allowed:
        raise ValidationError(f"repeat_type must be one of: {', '.join(allowed)}")
    return cleaned


def _normalize_repeat_days(
    repeat_type: str,
    raw_days: list[str] | tuple[str, ...],
    schedule_date: str,
) -> tuple[str, ...]:
    if repeat_type != "weekly":
        return ()
    cleaned = sorted(
        {str(day).strip().upper() for day in raw_days if str(day).strip().upper() in VALID_WEEKDAYS},
        key=lambda d: _DAY_ORDER[d],
    )
    if cleaned:
        return tuple(cleaned)
    # Default weekly repeat to the weekday of schedule_date
    weekday_idx = datetime.strptime(schedule_date, "%Y-%m-%d").weekday()
    return (VALID_WEEKDAYS[weekday_idx],)


def _derive_feed_urls(base_url: str, config: RemindersConfig) -> tuple[str, str]:
    resolved_base = (config.public_base_url or base_url or "").strip().rstrip("/")
    if not resolved_base:
        return "/feeds/reminders.ics", "/feeds/reminders.ics"
    feed_url = f"{resolved_base}/feeds/reminders.ics"
    if feed_url.startswith("https://"):
        webcal_url = "webcal://" + feed_url[len("https://") :]
    elif feed_url.startswith("http://"):
        webcal_url = "webcal://" + feed_url[len("http://") :]
    else:
        webcal_url = feed_url
    return feed_url, webcal_url


class RemindersService:
    """Pure service managing program reminders and RFC 5545 calendar export."""

    def __init__(
        self,
        repository: RemindersRepositoryProtocol,
        config_provider: RemindersConfigProviderProtocol,
    ) -> None:
        self._repo = repository
        self._config_provider = config_provider

    def get_config(self) -> RemindersConfig:
        return self._config_provider.get_config()

    def _serialize_item(
        self,
        item: ProgramReminder,
        *,
        config: RemindersConfig,
        base_url: str,
    ) -> dict[str, Any]:
        resolved_base = (config.public_base_url or base_url or "").strip().rstrip("/")
        ics_url = (
            f"{resolved_base}/api/reminders/{item.id}.ics"
            if resolved_base
            else f"/api/reminders/{item.id}.ics"
        )
        data = item.to_dict()
        data["ics_url"] = ics_url
        data["google_calendar_url"] = build_google_calendar_url(
            item,
            tz_name=config.timezone,
            base_url=resolved_base,
        )
        return data

    def list_reminders(self, *, base_url: str = "") -> dict[str, Any]:
        cfg = self.get_config()
        items = self._repo.list_all()
        feed_url, webcal_url = _derive_feed_urls(base_url, cfg)
        return {
            "reminders": [self._serialize_item(item, config=cfg, base_url=base_url) for item in items],
            "count": len(items),
            "enabled_count": sum(1 for item in items if item.enabled),
            "feed_url": feed_url,
            "webcal_url": webcal_url,
            "config": cfg.to_dict(),
        }

    def create_reminder(
        self,
        *,
        station_id: str,
        station_name: str = "",
        program_kn: str = "",
        program_en: str = "",
        program_rom: str = "",
        schedule_date: str,
        slot_time: str,
        duration_minutes: int | None = None,
        repeat_type: str = "once",
        repeat_days: list[str] | None = None,
        repeat_until: str = "",
        lead_minutes: int | None = None,
        enabled: bool = True,
        notes: str = "",
        base_url: str = "",
    ) -> dict[str, Any]:
        cfg = self.get_config()
        if self._repo.count_all() >= cfg.max_reminders:
            raise ValidationError(f"Maximum reminder limit ({cfg.max_reminders}) reached")

        clean_station = (station_id or "").strip()
        if not clean_station:
            raise ValidationError("station_id is required")

        norm_date = _normalize_date(schedule_date, "schedule_date")
        norm_time = _normalize_time(slot_time)
        norm_repeat = _normalize_repeat_type(repeat_type, cfg.repeat_types)
        norm_days = _normalize_repeat_days(norm_repeat, repeat_days or [], norm_date)
        norm_until = (
            ""
            if norm_repeat == "once"
            else _normalize_date(repeat_until, "repeat_until", allow_empty=True)
        )
        if norm_until and norm_until < norm_date:
            raise ValidationError("repeat_until cannot be earlier than schedule_date")

        dur = cfg.default_duration_minutes if duration_minutes is None else int(duration_minutes)
        dur = max(cfg.min_duration_minutes, min(cfg.max_duration_minutes, dur))
        lead = cfg.default_lead_minutes if lead_minutes is None else max(0, int(lead_minutes))

        created = self._repo.create(
            ProgramReminder(
                id=0,
                station_id=clean_station,
                station_name=(station_name or "").strip(),
                program_kn=(program_kn or "").strip(),
                program_en=(program_en or "").strip(),
                program_rom=(program_rom or "").strip(),
                schedule_date=norm_date,
                slot_time=norm_time,
                duration_minutes=dur,
                repeat_type=norm_repeat,
                repeat_days=norm_days,
                repeat_until=norm_until,
                lead_minutes=lead,
                enabled=bool(enabled),
                notes=(notes or "").strip(),
                sequence=0,
            )
        )
        all_items = self._repo.list_all()
        feed_url, webcal_url = _derive_feed_urls(base_url, cfg)
        return {
            "reminder": self._serialize_item(created, config=cfg, base_url=base_url),
            "deleted_id": None,
            "count": len(all_items),
            "enabled_count": sum(1 for item in all_items if item.enabled),
            "feed_url": feed_url,
            "webcal_url": webcal_url,
        }

    def update_reminder(
        self,
        reminder_id: int,
        *,
        updates: dict[str, Any],
        base_url: str = "",
    ) -> dict[str, Any]:
        existing = self._repo.get_by_id(reminder_id)
        if existing is None:
            raise NotFoundError(f"Reminder {reminder_id} not found")

        cfg = self.get_config()
        station_id = (
            str(updates["station_id"]).strip()
            if updates.get("station_id") is not None
            else existing.station_id
        )
        if not station_id:
            raise ValidationError("station_id is required")

        norm_date = (
            _normalize_date(str(updates["schedule_date"]), "schedule_date")
            if updates.get("schedule_date") is not None
            else existing.schedule_date
        )
        norm_time = (
            _normalize_time(str(updates["slot_time"]))
            if updates.get("slot_time") is not None
            else existing.slot_time
        )
        norm_repeat = (
            _normalize_repeat_type(str(updates["repeat_type"]), cfg.repeat_types)
            if updates.get("repeat_type") is not None
            else existing.repeat_type
        )
        raw_days = (
            updates["repeat_days"]
            if updates.get("repeat_days") is not None
            else list(existing.repeat_days)
        )
        norm_days = _normalize_repeat_days(norm_repeat, raw_days, norm_date)

        raw_until = (
            str(updates["repeat_until"])
            if updates.get("repeat_until") is not None
            else existing.repeat_until
        )
        norm_until = (
            ""
            if norm_repeat == "once"
            else _normalize_date(raw_until, "repeat_until", allow_empty=True)
        )
        if norm_until and norm_until < norm_date:
            raise ValidationError("repeat_until cannot be earlier than schedule_date")

        dur = (
            int(updates["duration_minutes"])
            if updates.get("duration_minutes") is not None
            else existing.duration_minutes
        )
        dur = max(cfg.min_duration_minutes, min(cfg.max_duration_minutes, dur))

        lead = (
            max(0, int(updates["lead_minutes"]))
            if updates.get("lead_minutes") is not None
            else existing.lead_minutes
        )

        updated = self._repo.update(
            ProgramReminder(
                id=existing.id,
                station_id=station_id,
                station_name=(
                    str(updates["station_name"]).strip()
                    if updates.get("station_name") is not None
                    else existing.station_name
                ),
                program_kn=(
                    str(updates["program_kn"]).strip()
                    if updates.get("program_kn") is not None
                    else existing.program_kn
                ),
                program_en=(
                    str(updates["program_en"]).strip()
                    if updates.get("program_en") is not None
                    else existing.program_en
                ),
                program_rom=(
                    str(updates["program_rom"]).strip()
                    if updates.get("program_rom") is not None
                    else existing.program_rom
                ),
                schedule_date=norm_date,
                slot_time=norm_time,
                duration_minutes=dur,
                repeat_type=norm_repeat,
                repeat_days=norm_days,
                repeat_until=norm_until,
                lead_minutes=lead,
                enabled=(
                    bool(updates["enabled"])
                    if updates.get("enabled") is not None
                    else existing.enabled
                ),
                notes=(
                    str(updates["notes"]).strip()
                    if updates.get("notes") is not None
                    else existing.notes
                ),
                sequence=existing.sequence + 1,
                created_at=existing.created_at,
                updated_at=existing.updated_at,
            )
        )
        all_items = self._repo.list_all()
        feed_url, webcal_url = _derive_feed_urls(base_url, cfg)
        return {
            "reminder": self._serialize_item(updated, config=cfg, base_url=base_url),
            "deleted_id": None,
            "count": len(all_items),
            "enabled_count": sum(1 for item in all_items if item.enabled),
            "feed_url": feed_url,
            "webcal_url": webcal_url,
        }

    def delete_reminder(self, reminder_id: int, *, base_url: str = "") -> dict[str, Any]:
        deleted = self._repo.delete(reminder_id)
        if not deleted:
            raise NotFoundError(f"Reminder {reminder_id} not found")
        cfg = self.get_config()
        all_items = self._repo.list_all()
        feed_url, webcal_url = _derive_feed_urls(base_url, cfg)
        return {
            "reminder": None,
            "deleted_id": reminder_id,
            "count": len(all_items),
            "enabled_count": sum(1 for item in all_items if item.enabled),
            "feed_url": feed_url,
            "webcal_url": webcal_url,
        }

    def build_feed_ics(self, *, base_url: str = "") -> str:
        """Render all enabled reminders as a live subscribable RFC 5545 .ics calendar feed."""
        cfg = self.get_config()
        resolved_base = (cfg.public_base_url or base_url or "").strip().rstrip("/")
        enabled_items = [item for item in self._repo.list_all() if item.enabled]
        return build_calendar_ics(enabled_items, config=cfg, base_url=resolved_base)

    def build_single_ics(self, reminder_id: int, *, base_url: str = "") -> tuple[str, str]:
        """Render a single reminder as an importable .ics file and return (ics_text, filename)."""
        item = self._repo.get_by_id(reminder_id)
        if item is None:
            raise NotFoundError(f"Reminder {reminder_id} not found")
        cfg = self.get_config()
        resolved_base = (cfg.public_base_url or base_url or "").strip().rstrip("/")
        ics_text = build_calendar_ics([item], config=cfg, base_url=resolved_base)
        safe_station = re.sub(r"[^a-zA-Z0-9_-]+", "_", item.station_id or "taranga").strip("_")
        filename = f"taranga-reminder-{safe_station}-{item.id}.ics"
        return ics_text, filename
