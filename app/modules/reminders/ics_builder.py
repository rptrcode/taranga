"""Pure RFC 5545 iCalendar (.ics) and Google Calendar URL builders for Taranga reminders."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from .models import ProgramReminder, RemindersConfig, VALID_WEEKDAYS

_CRLF = "\r\n"


def escape_ics_text(value: str) -> str:
    """Escape special RFC 5545 TEXT characters."""
    text = (value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\\", "\\\\")
    text = text.replace(";", "\\;")
    text = text.replace(",", "\\,")
    text = text.replace("\n", "\\n")
    return text


def fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Fold a single iCalendar content line to <= 75 UTF-8 octets per RFC 5545 §3.1."""
    raw = line.encode("utf-8")
    if len(raw) <= max_octets:
        return line
    chunks: list[str] = []
    current = ""
    current_bytes = 0
    limit = max_octets
    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if current and current_bytes + ch_bytes > limit:
            chunks.append(current)
            current = ch
            current_bytes = ch_bytes
            limit = max_octets - 1  # account for leading space on continuation lines
        else:
            current += ch
            current_bytes += ch_bytes
    if current:
        chunks.append(current)
    return f"{_CRLF} ".join(chunks)


def build_rrule(reminder: ProgramReminder, tz_name: str = "Asia/Kolkata") -> str:
    """Build an RFC 5545 RRULE value (without the 'RRULE:' prefix), or '' for one-time reminders."""
    repeat_type = (reminder.repeat_type or "once").strip().lower()
    if repeat_type == "once":
        return ""

    parts: list[str] = []
    if repeat_type == "daily":
        parts.append("FREQ=DAILY")
    elif repeat_type == "weekdays":
        parts.append("FREQ=WEEKLY")
        parts.append("BYDAY=MO,TU,WE,TH,FR")
    elif repeat_type == "weekends":
        parts.append("FREQ=WEEKLY")
        parts.append("BYDAY=SA,SU")
    elif repeat_type == "weekly":
        parts.append("FREQ=WEEKLY")
        days = [d for d in reminder.repeat_days if d in VALID_WEEKDAYS]
        if days:
            parts.append(f"BYDAY={','.join(days)}")
    elif repeat_type == "monthly":
        parts.append("FREQ=MONTHLY")
    else:
        return ""

    until_raw = (reminder.repeat_until or "").strip()
    if until_raw:
        try:
            tz = ZoneInfo(tz_name)
            end_local = datetime.strptime(until_raw, "%Y-%m-%d").replace(
                hour=23, minute=59, second=59, tzinfo=tz
            )
            end_utc = end_local.astimezone(timezone.utc)
            parts.append(f"UNTIL={end_utc.strftime('%Y%m%dT%H%M%SZ')}")
        except ValueError:
            pass

    return ";".join(parts)


def build_deep_link(reminder: ProgramReminder, base_url: str) -> str:
    """Build a Taranga deep link URL for a reminder's broadcast slot."""
    clean_base = (base_url or "").strip().rstrip("/")
    query = urlencode(
        {
            "station": reminder.station_id,
            "date": reminder.schedule_date,
            "time": reminder.slot_time,
        }
    )
    if not clean_base:
        return f"/?{query}"
    return f"{clean_base}/?{query}"


def _parse_start_end_local(reminder: ProgramReminder) -> tuple[datetime, datetime]:
    hour_str, minute_str = reminder.slot_time.split(":")
    start_dt = datetime.strptime(reminder.schedule_date, "%Y-%m-%d").replace(
        hour=int(hour_str),
        minute=int(minute_str),
        second=0,
    )
    end_dt = start_dt + timedelta(minutes=max(1, int(reminder.duration_minutes or 30)))
    return start_dt, end_dt


def _format_dtstamp(iso_value: str) -> str:
    text = (iso_value or "").strip()
    if text:
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            return parsed.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        except ValueError:
            pass
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _summary_text(reminder: ProgramReminder) -> str:
    title = reminder.display_title()
    station = (reminder.station_name or reminder.station_id or "").strip()
    if station:
        return f"{title} — {station}"
    return title


def _description_text(reminder: ProgramReminder, base_url: str) -> str:
    lines: list[str] = []
    if reminder.station_name or reminder.station_id:
        lines.append(f"Station: {reminder.station_name or reminder.station_id}")
    if reminder.program_kn and reminder.program_en and reminder.program_kn != reminder.program_en:
        lines.append(f"Program: {reminder.program_kn} / {reminder.program_en}")
    else:
        lines.append(f"Program: {reminder.display_title()}")
    if reminder.notes:
        lines.append(f"Notes: {reminder.notes}")
    deep_link = build_deep_link(reminder, base_url)
    if deep_link.startswith("http"):
        lines.append(f"Listen in Taranga: {deep_link}")
    return "\n".join(lines)


def _vtimezone_lines(tz_name: str) -> list[str]:
    if tz_name == "Asia/Kolkata":
        return [
            "BEGIN:VTIMEZONE",
            "TZID:Asia/Kolkata",
            "X-LIC-LOCATION:Asia/Kolkata",
            "BEGIN:STANDARD",
            "TZOFFSETFROM:+0530",
            "TZOFFSETTO:+0530",
            "TZNAME:IST",
            "DTSTART:19700101T000000",
            "END:STANDARD",
            "END:VTIMEZONE",
        ]
    return []


def _vevent_lines(reminder: ProgramReminder, *, tz_name: str, base_url: str) -> list[str]:
    start_dt, end_dt = _parse_start_end_local(reminder)
    dtstamp = _format_dtstamp(reminder.updated_at or reminder.created_at)
    summary = _summary_text(reminder)
    description = _description_text(reminder, base_url)
    deep_link = build_deep_link(reminder, base_url)
    rrule = build_rrule(reminder, tz_name=tz_name)

    lines = [
        "BEGIN:VEVENT",
        f"UID:taranga-reminder-{reminder.id}@taranga",
        f"DTSTAMP:{dtstamp}",
        f"SEQUENCE:{max(0, int(reminder.sequence or 0))}",
        "STATUS:CONFIRMED",
        f"SUMMARY:{escape_ics_text(summary)}",
        f"DESCRIPTION:{escape_ics_text(description)}",
        f"DTSTART;TZID={tz_name}:{start_dt.strftime('%Y%m%dT%H%M%S')}",
        f"DTEND;TZID={tz_name}:{end_dt.strftime('%Y%m%dT%H%M%S')}",
        "CATEGORIES:Taranga,Radio",
    ]
    if deep_link.startswith("http"):
        lines.append(f"URL:{deep_link}")
    if rrule:
        lines.append(f"RRULE:{rrule}")

    lead = max(0, int(reminder.lead_minutes or 0))
    trigger = f"-PT{lead}M" if lead > 0 else "PT0M"
    lines.extend(
        [
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{escape_ics_text(summary)}",
            f"TRIGGER:{trigger}",
            "END:VALARM",
            "END:VEVENT",
        ]
    )
    return lines


def build_calendar_ics(
    reminders: list[ProgramReminder],
    *,
    config: RemindersConfig,
    base_url: str = "",
) -> str:
    """Build a complete RFC 5545 VCALENDAR document for one or more reminders."""
    tz_name = config.timezone or "Asia/Kolkata"
    refresh_mins = max(5, int(config.calendar_refresh_minutes or 30))
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Taranga//Program Reminders//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-CALNAME:{escape_ics_text(config.calendar_name)}",
        f"X-WR-CALDESC:{escape_ics_text(config.calendar_description)}",
        f"X-WR-TIMEZONE:{tz_name}",
        f"X-PUBLISHED-TTL:PT{refresh_mins}M",
        f"REFRESH-INTERVAL;VALUE=DURATION:PT{refresh_mins}M",
    ]
    lines.extend(_vtimezone_lines(tz_name))
    for item in reminders:
        lines.extend(_vevent_lines(item, tz_name=tz_name, base_url=base_url))
    lines.append("END:VCALENDAR")
    return _CRLF.join(fold_ics_line(line) for line in lines) + _CRLF


def build_google_calendar_url(
    reminder: ProgramReminder,
    *,
    tz_name: str = "Asia/Kolkata",
    base_url: str = "",
) -> str:
    """Build a Google Calendar quick-add URL that opens natively in the Android Google Calendar app."""
    start_dt, end_dt = _parse_start_end_local(reminder)
    params: dict[str, str] = {
        "action": "TEMPLATE",
        "text": _summary_text(reminder),
        "dates": f"{start_dt.strftime('%Y%m%dT%H%M%S')}/{end_dt.strftime('%Y%m%dT%H%M%S')}",
        "ctz": tz_name,
        "details": _description_text(reminder, base_url),
    }
    rrule = build_rrule(reminder, tz_name=tz_name)
    if rrule:
        params["recur"] = f"RRULE:{rrule}"
    return f"https://calendar.google.com/calendar/render?{urlencode(params)}"
