"""Unit tests for the favorites service and SQLite repository."""

from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from app.core.database import SQLiteDatabase
from app.core.exceptions import ValidationError
from app.modules.favorites import FavoritesRepository, FavoritesService


class _FakeScheduleLookup:
    def __init__(self, data: dict[str, dict]) -> None:
        self._data = data

    def load_station_schedule(self, station_id: str) -> dict | None:
        return self._data.get(station_id)


class FavoritesServiceTests(unittest.TestCase):
    def test_add_toggle_and_remove_favorites(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = SQLiteDatabase(Path(tmp) / "tags.db")
            service = FavoritesService(FavoritesRepository(db))

            initial = service.list_favorites()
            self.assertEqual(initial, {"favorites": [], "keys": []})

            added = service.add_favorite(
                station_id="AIR_Mysuru",
                station_name="Mysuru",
                schedule_date="2026-04-10",
                slot_time="08:00",
                program_kn="ಭಕ್ತಿಗೀತೆ",
                program_en="Devotional Songs",
            )
            self.assertTrue(added["favorited"])
            self.assertEqual(added["key"], "AIR_Mysuru|2026-04-10|08:00")
            self.assertEqual(added["keys"], ["AIR_Mysuru|2026-04-10|08:00"])

            toggled_off = service.toggle_favorite(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-10",
                slot_time="08:00",
            )
            self.assertFalse(toggled_off["favorited"])
            self.assertEqual(toggled_off["favorites"], [])

            toggled_on = service.toggle_favorite(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-10",
                slot_time="08:00",
                program_en="Devotional Songs",
            )
            self.assertTrue(toggled_on["favorited"])
            self.assertEqual(len(toggled_on["favorites"]), 1)

            removed = service.remove_favorite(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-10",
                slot_time="08:00",
            )
            self.assertTrue(removed["removed"])
            self.assertEqual(removed["keys"], [])

    def test_schedule_enrichment_fills_missing_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = SQLiteDatabase(Path(tmp) / "tags.db")
            lookup = _FakeScheduleLookup(
                {
                    "AIR_Mysuru": {
                        "station_name": "Mysuru",
                        "days": [
                            {
                                "date": "2026-04-10",
                                "slots": [
                                    {
                                        "time": "08:00",
                                        "program_kn": "ಸುಪ್ರಭಾತ",
                                        "program_en": "Suprabhata",
                                        "heading": {"kn": "ಸುಪ್ರಭಾತ", "en": "Morning Prayer"},
                                        "subheading": {"kn": "ಬೆಳಗಿನ ಭಕ್ತಿಗೀತೆ", "en": "Morning devotional songs"},
                                        "archive_files": [{"rel_path": "Week1/a.mp3"}],
                                    }
                                ],
                            }
                        ],
                    }
                }
            )
            service = FavoritesService(FavoritesRepository(db), schedule_lookup=lookup)
            res = service.add_favorite(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-10",
                slot_time="08:00",
            )
            fav = res["favorites"][0]
            self.assertEqual(fav["station_name"], "Mysuru")
            self.assertEqual(fav["program_kn"], "ಸುಪ್ರಭಾತ")
            self.assertEqual(fav["heading"]["en"], "Morning Prayer")
            self.assertEqual(fav["subheading"]["en"], "Morning devotional songs")
            self.assertEqual(fav["archive_files"], [{"rel_path": "Week1/a.mp3"}])

    def test_validation_rejects_bad_date_and_time(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = SQLiteDatabase(Path(tmp) / "tags.db")
            service = FavoritesService(FavoritesRepository(db))
            with self.assertRaises(ValidationError):
                service.add_favorite(station_id="AIR_Mysuru", schedule_date="bad-date", slot_time="08:00")
            with self.assertRaises(ValidationError):
                service.add_favorite(station_id="AIR_Mysuru", schedule_date="2026-04-10", slot_time="25:99")


if __name__ == "__main__":
    unittest.main()
