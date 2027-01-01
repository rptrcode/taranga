from __future__ import annotations

from datetime import datetime, timezone
import unittest

from app.core.timezone import format_ist_timestamp, now_ist


class IstTimezoneTests(unittest.TestCase):
    def test_now_ist_returns_india_timezone(self) -> None:
        self.assertEqual(now_ist().tzname(), "IST")

    def test_format_ist_timestamp_converts_utc_input(self) -> None:
        value = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)
        self.assertEqual(format_ist_timestamp(value), "2027-01-01 15:30:00 IST")

    def test_format_ist_timestamp_accepts_legacy_naive_input_as_ist(self) -> None:
        self.assertEqual(format_ist_timestamp("2027-01-01T15:30:00"), "2027-01-01 15:30:00 IST")
