"""Unit tests for the tags service, rule engine, exclusions, rename, and guest redaction."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from app.core.database import SQLiteDatabase
from app.core.exceptions import NotFoundError, ValidationError
from app.modules.tags import (
    FileSystemScheduleCorpusProvider,
    TagsRepository,
    TagsService,
)


class _FakeVisibilityProvider:
    def __init__(self, hidden: set[str]) -> None:
        self._hidden = {item.lower() for item in hidden}

    def get_hidden_tags(self) -> set[str]:
        return set(self._hidden)


def _write_sample_schedule(web_dir: Path) -> None:
    data_dir = web_dir / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "station_id": "AIR_Mysuru",
        "station_name": "Mysuru",
        "days": [
            {
                "date": "2026-04-12",  # Sunday
                "slots": [
                    {
                        "time": "08:00",
                        "program_kn": "ಭಕ್ತಿಗೀತೆಗಳು",
                        "program_en": "Devotional Songs",
                        "heading": {"kn": "ಭಕ್ತಿಗೀತೆಗಳು", "en": "Devotional Songs"},
                        "subheading": {"kn": "ಬೆಳಗಿನ ಭಕ್ತಿಗೀತೆಗಳು", "en": "Morning devotional songs"},
                        "archive_files": [{"rel_path": "Week15/devotional.mp3"}],
                    },
                    {
                        "time": "09:00",
                        "program_kn": "ವಾರ್ತೆಗಳು",
                        "program_en": "News Bulletin",
                        "archive_files": [],
                    },
                ],
            },
            {
                "date": "2026-04-13",  # Monday
                "slots": [
                    {
                        "time": "08:03",
                        "program_kn": "ಭಕ್ತಿಗೀತೆ",
                        "program_en": "Morning Devotional",
                        "archive_files": [],
                    }
                ],
            },
        ],
    }
    (data_dir / "AIR_Mysuru.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class TagsServiceTests(unittest.TestCase):
    def test_manual_tags_and_guest_hidden_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_sample_schedule(root / "web")
            service = TagsService(
                repository=TagsRepository(SQLiteDatabase(root / "tags.db")),
                corpus_provider=FileSystemScheduleCorpusProvider(root / "web"),
                visibility_provider=_FakeVisibilityProvider({"internal"}),
            )

            service.add_tags(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-12",
                slot_time="08:00",
                raw_tags="Music, Internal",
            )

            admin_view = service.list_tags(is_admin=True)
            self.assertEqual({t["tag"] for t in admin_view["tags"]}, {"Music", "Internal"})

            guest_view = service.list_tags(is_admin=False)
            self.assertEqual([t["tag"] for t in guest_view["tags"]], ["Music"])
            tagged_program = service.list_tagged_programs(tag_filter="Music", is_admin=True)["programs"][0]
            self.assertEqual(tagged_program["heading"]["en"], "Devotional Songs")
            self.assertEqual(tagged_program["subheading"]["en"], "Morning devotional songs")
            self.assertEqual(
                service.list_tagged_programs(tag_filter="Internal", is_admin=False),
                {"tag": "", "programs": []},
            )

    def test_auto_tag_rules_preview_exclusion_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_sample_schedule(root / "web")
            service = TagsService(
                repository=TagsRepository(SQLiteDatabase(root / "tags.db")),
                corpus_provider=FileSystemScheduleCorpusProvider(root / "web"),
            )

            preview = service.preview_rule(
                tag="Bhakti",
                keywords="ಭಕ್ತಿಗೀತೆ",
                station_id="AIR_Mysuru",
                slot_time="08:00",
                time_tolerance_min=5,
            )
            self.assertEqual(preview["match_count"], 2)

            created = service.create_rule(
                tag="Bhakti",
                keywords="ಭಕ್ತಿಗೀತೆ",
                station_id="AIR_Mysuru",
                slot_time="08:00",
                time_tolerance_min=5,
            )
            rule_id = created["rule"]["id"]
            self.assertEqual(created["rule"]["match_count"], 2)

            # Removing an auto-matched tag suppresses that single broadcast via exclusion.
            removed = service.remove_tag(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-12",
                slot_time="08:00",
                tag="Bhakti",
            )
            self.assertTrue(removed["suppressed_auto"])
            self.assertEqual(len(service.list_exclusions()), 1)
            self.assertEqual(service.list_rules_with_counts()[0]["match_count"], 1)

            # Disabling or deleting the rule makes the exclusion stale and cleanable.
            service.delete_rule(rule_id)
            cleaned = service.cleanup_stale_exclusions()
            self.assertEqual(cleaned["removed"], 1)
            self.assertEqual(service.list_exclusions(), [])

    def test_atomic_rename_across_manual_rules_and_exclusions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_sample_schedule(root / "web")
            service = TagsService(
                repository=TagsRepository(SQLiteDatabase(root / "tags.db")),
                corpus_provider=FileSystemScheduleCorpusProvider(root / "web"),
            )
            service.add_tags(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-12",
                slot_time="09:00",
                raw_tags="OldNews",
            )
            service.create_rule(tag="OldNews", keywords="News")
            service.add_exclusion(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-12",
                slot_time="09:00",
                tag="OldNews",
            )

            result = service.rename_tag(old_tag="OldNews", new_tag="Samachara")
            self.assertEqual(result["programs_updated"], 1)
            self.assertEqual(result["rules_updated"], 1)
            self.assertEqual(result["exclusions_updated"], 1)
            self.assertEqual(service.list_rules_with_counts()[0]["tag"], "Samachara")
            self.assertEqual(service.list_exclusions()[0]["tag"], "Samachara")

    def test_rule_validation_and_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = TagsService(
                repository=TagsRepository(SQLiteDatabase(root / "tags.db")),
                corpus_provider=FileSystemScheduleCorpusProvider(root / "web"),
            )
            with self.assertRaises(ValidationError):
                service.create_rule(tag="EmptyRule")
            with self.assertRaises(NotFoundError):
                service.delete_rule(999)
            with self.assertRaises(NotFoundError):
                service.delete_exclusion(999)

    def test_list_tags_includes_recorded_count_for_archive_files_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_sample_schedule(root / "web")
            service = TagsService(
                repository=TagsRepository(SQLiteDatabase(root / "tags.db")),
                corpus_provider=FileSystemScheduleCorpusProvider(root / "web"),
            )
            service.create_rule(tag="Bhakti", keywords="ಭಕ್ತಿಗೀತೆ", station_id="AIR_Mysuru", slot_time="08:00")
            service.add_tags(
                station_id="AIR_Mysuru",
                schedule_date="2026-04-12",
                slot_time="09:00",
                raw_tags="News",
            )
            listed = service.list_tags(is_admin=False)
            by_tag = {item["tag"]: item for item in listed["tags"]}
            self.assertEqual(by_tag["Bhakti"]["count"], 2)
            self.assertEqual(by_tag["Bhakti"]["recorded_count"], 1)
            self.assertEqual(by_tag["News"]["count"], 1)
            self.assertEqual(by_tag["News"]["recorded_count"], 0)


if __name__ == "__main__":
    unittest.main()
