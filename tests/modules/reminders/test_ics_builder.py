"""Unit tests for the pure RFC 5545 iCalendar and Google Calendar URL builders."""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from app.modules.reminders.ics_builder import (
    build_calendar_ics,
    build_google_calendar_url,
    build_rrule,
    escape_ics_text,
    fold_ics_line,
)
from app.modules.reminders.models import ProgramReminder, RemindersConfig


def _sample_reminder(**overrides) -> ProgramReminder:
    base = dict(
        id=7,
        station_id="mysuru",
        station_name="Mysuru",
        program_kn="ಭಕ್ತಿ ಗೀತೆಗಳು",
        program_en="Bhakti Geethegalu",
        program_rom="",
        schedule_date="2026-12-27",
        slot_time="07:30",
        duration_minutes=30,
        repeat_type="once",
        repeat_days=(),
        repeat_until="",
        lead_minutes=10,
        enabled=True,
        notes="Morning devotional",
        sequence=2,
        created_at="2026-12-26T00:00:00Z",
        updated_at="2026-12-26T01:00:00Z",
    )
    base.update(overrides)
    return ProgramReminder(**base)


def test_escape_and_fold_ics_line() -> None:
    assert escape_ics_text("A, B; C\\D\nE") == "A\\, B\\; C\\\\D\\nE"
    long_line = "SUMMARY:" + ("ಕ" * 40)
    folded = fold_ics_line(long_line, max_octets=75)
    assert "\r\n " in folded
    for part in folded.split("\r\n"):
        assert len(part.encode("utf-8")) <= 75


def test_rrule_variants_and_until() -> None:
    assert build_rrule(_sample_reminder(repeat_type="once")) == ""
    assert build_rrule(_sample_reminder(repeat_type="daily")) == "FREQ=DAILY"
    assert build_rrule(_sample_reminder(repeat_type="weekdays")) == "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"
    assert build_rrule(_sample_reminder(repeat_type="weekends")) == "FREQ=WEEKLY;BYDAY=SA,SU"
    assert (
        build_rrule(_sample_reminder(repeat_type="weekly", repeat_days=("MO", "WE", "FR")))
        == "FREQ=WEEKLY;BYDAY=MO,WE,FR"
    )
    assert build_rrule(_sample_reminder(repeat_type="monthly")) == "FREQ=MONTHLY"

    rrule_until = build_rrule(
        _sample_reminder(repeat_type="daily", repeat_until="2027-01-15"),
        tz_name="Asia/Kolkata",
    )
    assert rrule_until.startswith("FREQ=DAILY;UNTIL=")
    assert rrule_until.endswith("Z")


def test_build_calendar_ics_contains_vtimezone_valarm_and_midnight_rollover() -> None:
    reminder = _sample_reminder(
        slot_time="23:45",
        duration_minutes=30,
        repeat_type="weekdays",
        lead_minutes=15,
    )
    ics = build_calendar_ics(
        [reminder],
        config=RemindersConfig(),
        base_url="https://taranga.example.com",
    )
    assert "\r\n" in ics
    assert "BEGIN:VCALENDAR\r\n" in ics
    assert "BEGIN:VTIMEZONE\r\nTZID:Asia/Kolkata\r\n" in ics
    assert "UID:taranga-reminder-7@taranga\r\n" in ics
    assert "SEQUENCE:2\r\n" in ics
    assert "DTSTART;TZID=Asia/Kolkata:20261227T234500\r\n" in ics
    assert "DTEND;TZID=Asia/Kolkata:20261228T001500\r\n" in ics
    assert "RRULE:FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR\r\n" in ics
    assert "BEGIN:VALARM\r\n" in ics
    assert "TRIGGER:-PT15M\r\n" in ics
    assert "END:VCALENDAR\r\n" in ics


def test_build_calendar_ics_zero_lead_uses_pt0m() -> None:
    ics = build_calendar_ics([_sample_reminder(lead_minutes=0)], config=RemindersConfig())
    assert "TRIGGER:PT0M\r\n" in ics


def test_google_calendar_url_includes_recurrence() -> None:
    url = build_google_calendar_url(
        _sample_reminder(repeat_type="weekly", repeat_days=("TU", "TH")),
        tz_name="Asia/Kolkata",
        base_url="https://taranga.example.com",
    )
    parsed = urlparse(url)
    qs = parse_qs(parsed.query)
    assert parsed.netloc == "calendar.google.com"
    assert qs["action"] == ["TEMPLATE"]
    assert qs["ctz"] == ["Asia/Kolkata"]
    assert qs["dates"] == ["20261227T073000/20261227T080000"]
    assert qs["recur"] == ["RRULE:FREQ=WEEKLY;BYDAY=TU,TH"]
