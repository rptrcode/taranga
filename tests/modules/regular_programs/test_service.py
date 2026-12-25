"""Unit tests for the pure YAML-only RegularProgramsService and YamlRegularCatalogProvider."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
from typing import Any
import unittest

from app.modules.regular_programs.models import RegularScheduleCorpus, RegularScheduleSlot
from app.modules.regular_programs.repository import (
    FileSystemRegularScheduleProvider,
    YamlRegularCatalogProvider,
)
from app.modules.regular_programs.service import RegularProgramsService


class FakeScheduleProvider:
    def __init__(self, corpus: RegularScheduleCorpus) -> None:
        self.corpus = corpus

    def load_corpus(self) -> RegularScheduleCorpus:
        return self.corpus


class FakeCatalogProvider:
    def __init__(self, slots: dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]]) -> None:
        self.slots = slots

    def load_station_slots(self) -> dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
        return self.slots


def _make_sample_corpus() -> RegularScheduleCorpus:
    slots = {
        "AIR_Mysuru|2026-04-10|06:30": RegularScheduleSlot(
            key="AIR_Mysuru|2026-04-10|06:30",
            station_id="AIR_Mysuru",
            station_name="AIR Mysuru",
            schedule_date="2026-04-10",
            weekday="Friday",
            slot_time="06:30",
            program_kn="ಚಿಂತನ\nಭಕ್ತಿ ಗೀತೆ",
            program_en="Chintana\nDevotional",
            program_rom="",
        ),
        "AIR_Mysuru|2026-04-11|06:30": RegularScheduleSlot(
            key="AIR_Mysuru|2026-04-11|06:30",
            station_id="AIR_Mysuru",
            station_name="AIR Mysuru",
            schedule_date="2026-04-11",
            weekday="Saturday",
            slot_time="06:30",
            program_kn="ಇಂದು ಚಿಂತನ\nಶುಭೋದಯ",
            program_en="Chintana\nMorning",
            program_rom="",
        ),
        "AIR_Mysuru|2026-04-10|15:30": RegularScheduleSlot(
            key="AIR_Mysuru|2026-04-10|15:30",
            station_id="AIR_Mysuru",
            station_name="AIR Mysuru",
            schedule_date="2026-04-10",
            weekday="Friday",
            slot_time="15:30",
            program_kn="ಉಮಂಗ್",
            program_en="Umang",
            program_rom="",
        ),
        "AIR_Mysuru|2026-04-11|15:30": RegularScheduleSlot(
            key="AIR_Mysuru|2026-04-11|15:30",
            station_id="AIR_Mysuru",
            station_name="AIR Mysuru",
            schedule_date="2026-04-11",
            weekday="Saturday",
            slot_time="15:30",
            program_kn="ಉಮಂಗ್",
            program_en="Umang",
            program_rom="",
        ),
        "AIR_Dharwad|2026-04-10|06:30": RegularScheduleSlot(
            key="AIR_Dharwad|2026-04-10|06:30",
            station_id="AIR_Dharwad",
            station_name="AIR Dharwad",
            schedule_date="2026-04-10",
            weekday="Friday",
            slot_time="06:30",
            program_kn="ಚಿಂತನ",
            program_en="Chintana",
            program_rom="",
        ),
    }
    regular_programs = {
        "AIR_Mysuru": [
            {
                "time": "06:30",
                "program": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": ""},
                "dates": ["2026-04-10"],
                "days_count": 1,
            },
            {
                "time": "06:30",
                "program": {"kn": "ಇಂದು ಚಿಂತನ", "en": "Chintana", "rom": ""},
                "dates": ["2026-04-11"],
                "days_count": 1,
            },
            {
                "time": "09:00",
                "program": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanitha Vihara", "rom": ""},
                "dates": ["2026-04-10"],
                "days_count": 1,
            },
        ]
    }
    return RegularScheduleCorpus(slots_by_key=slots, regular_programs=regular_programs)


class TestRegularProgramsService(unittest.TestCase):
    def setUp(self) -> None:
        self.schedule = FakeScheduleProvider(_make_sample_corpus())
        self.catalog = FakeCatalogProvider(
            {
                "AIR_Mysuru": (
                    [
                        {
                            "time_min": 390,
                            "slot_time": "06:30",
                            "kn": "ಚಿಂತನ",
                            "en": "Chintana",
                            "rom": "",
                            "cleanup_kn_prefixes": (),
                            "tags": ("Bhakti", "SecretTag"),
                        }
                    ],
                    [
                        {
                            "time_min": 930,
                            "slot_time": "15:30",
                            "weekday": "Friday",
                            "kn": "ಉಮಂಗ್",
                            "en": "Umang",
                            "rom": "",
                            "cleanup_kn_prefixes": (),
                            "tags": ("ಉಮಂಗ್",),
                        },
                        {
                            "time_min": 930,
                            "slot_time": "15:30",
                            "weekday": "Sunday",
                            "kn": "ಉಮಂಗ್",
                            "en": "Umang",
                            "rom": "",
                            "cleanup_kn_prefixes": (),
                            "tags": ("ಉಮಂಗ್",),
                        },
                    ],
                )
            }
        )
        self.service = RegularProgramsService(self.schedule, self.catalog)

    def test_yaml_unifies_variants_preserves_subheadings_and_propagates_tags(self) -> None:
        snapshot = self.service.get_resolved_snapshot()
        # Both 06:30 spelling variants match the single YAML Chintana slot and keep their subheadings
        self.assertEqual(
            snapshot["regular_episodes"]["AIR_Mysuru|2026-04-10|06:30"]["kn"],
            "ಚಿಂತನ\nಭಕ್ತಿ ಗೀತೆ",
        )
        self.assertEqual(
            snapshot["regular_episodes"]["AIR_Mysuru|2026-04-11|06:30"]["kn"],
            "ಚಿಂತನ\nಶುಭೋದಯ",
        )
        self.assertEqual(
            snapshot["episode_tags"]["AIR_Mysuru|2026-04-10|06:30"],
            ["Bhakti", "SecretTag"],
        )
        self.assertEqual(
            snapshot["episode_tags"]["AIR_Mysuru|2026-04-11|06:30"],
            ["Bhakti", "SecretTag"],
        )

    def test_weekday_restriction_and_station_isolation(self) -> None:
        snapshot = self.service.get_resolved_snapshot()
        # Friday 15:30 matches Umang; Saturday 15:30 does not
        self.assertEqual(snapshot["episode_tags"]["AIR_Mysuru|2026-04-10|15:30"], ["ಉಮಂಗ್"])
        self.assertNotIn("AIR_Mysuru|2026-04-11|15:30", snapshot["episode_tags"])
        # AIR_Dharwad 06:30 is not tagged by AIR_Mysuru's YAML
        self.assertNotIn("AIR_Dharwad|2026-04-10|06:30", snapshot["episode_tags"])

    def test_list_regular_programs_collapses_weekdays_and_redacts_hidden_tags(self) -> None:
        listed = self.service.list_regular_programs(
            station_id="AIR_Mysuru",
            hidden_tags={"secrettag"},
        )
        by_time = {item["time"]: item for item in listed["programs"]}
        # Two 06:30 raw clusters collapse into one YAML Chintana item; 09:00 unmatched cluster remains
        self.assertEqual(len(listed["programs"]), 3)
        self.assertEqual(by_time["06:30"]["dates"], ["2026-04-10", "2026-04-11"])
        self.assertEqual(by_time["06:30"]["tags"], ["Bhakti"])
        self.assertTrue(by_time["06:30"]["yaml_configured"])
        # Multi-weekday Umang collapses into a single card at 15:30
        self.assertEqual(by_time["15:30"]["dates"], ["2026-04-10"])
        self.assertEqual(by_time["15:30"]["tags"], ["ಉಮಂಗ್"])
        # Unmatched raw cluster at 09:00 stays visible as read-only
        self.assertFalse(by_time["09:00"]["yaml_configured"])
        self.assertEqual(by_time["09:00"]["tags"], [])

    def test_yaml_provider_parses_default_explicit_empty_tags_and_time_lists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            reg_dir = root / "regular_programs"
            reg_dir.mkdir()
            (reg_dir / "VB_Kannada.yaml").write_text(
                "\n".join(
                    [
                        "station_id: VB_Kannada",
                        "programs:",
                        '  - time: ["10:02", "17:02"]',
                        "    title:",
                        '      kn: "ಹೊನ್ನ ತೇರು"',
                        '      en: "Honna Theru"',
                        '  - time: "07:15"',
                        "    title:",
                        '      kn: "ಶುಭೋದಯ ಕರ್ನಾಟಕ"',
                        '      en: "Shubhodaya Karnataka"',
                        "    tags: [Morning, Bhakti, bhakti]",
                        '  - time: "06:00"',
                        "    title:",
                        '      kn: "ಕಾರ್ಯಕ್ರಮಗಳು"',
                        '      en: "Schedule"',
                        "    tags: []",
                    ]
                ),
                encoding="utf-8",
            )
            provider = YamlRegularCatalogProvider(root / "stations.yaml", reg_dir)
            slots = provider.load_station_slots()
            daily, weekly = slots["VB_Kannada"]
            self.assertEqual(weekly, [])
            by_time = {item["slot_time"]: item for item in daily}
            self.assertEqual(by_time["10:02"]["tags"], ("ಹೊನ್ನ ತೇರು",))
            self.assertEqual(by_time["17:02"]["tags"], ("ಹೊನ್ನ ತೇರು",))
            self.assertEqual(by_time["07:15"]["tags"], ("Morning", "Bhakti"))
            self.assertEqual(by_time["06:00"]["tags"], ())

    def test_recorded_dates_only_counts_slots_with_archive_files(self) -> None:
        corpus = _make_sample_corpus()
        recorded_slot = corpus.slots_by_key["AIR_Mysuru|2026-04-10|06:30"]
        corpus.slots_by_key["AIR_Mysuru|2026-04-10|06:30"] = RegularScheduleSlot(
            key=recorded_slot.key,
            station_id=recorded_slot.station_id,
            station_name=recorded_slot.station_name,
            schedule_date=recorded_slot.schedule_date,
            weekday=recorded_slot.weekday,
            slot_time=recorded_slot.slot_time,
            program_kn=recorded_slot.program_kn,
            program_en=recorded_slot.program_en,
            program_rom=recorded_slot.program_rom,
            archive_files=({"rel_path": "Week15/chintana.mp3"},),
        )
        svc = RegularProgramsService(FakeScheduleProvider(corpus), self.catalog)
        listed = svc.list_regular_programs(station_id="AIR_Mysuru")
        by_time = {item["time"]: item for item in listed["programs"]}
        self.assertEqual(by_time["06:30"]["dates"], ["2026-04-10", "2026-04-11"])
        self.assertEqual(by_time["06:30"]["recorded_dates"], ["2026-04-10"])
        self.assertEqual(by_time["06:30"]["recorded_days_count"], 1)
        self.assertEqual(by_time["15:30"]["recorded_dates"], [])
        self.assertEqual(by_time["15:30"]["recorded_days_count"], 0)

    def test_filesystem_schedule_provider_accepts_string_and_dict_archive_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            web_dir = Path(tmp)
            data_dir = web_dir / "data"
            data_dir.mkdir(parents=True, exist_ok=True)
            (data_dir / "stations.json").write_text(
                json.dumps(
                    {
                        "stations": [
                            {"id": "AIR_Mysuru", "name": "AIR Mysuru", "file": "AIR_Mysuru.json"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            (data_dir / "AIR_Mysuru.json").write_text(
                json.dumps(
                    {
                        "station": {"id": "AIR_Mysuru", "name": "AIR Mysuru"},
                        "days": {
                            "2026-12-20": {
                                "date": "2026-12-20",
                                "slots": [
                                    {
                                        "time": "06:30",
                                        "program": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": ""},
                                        "archive_files": [
                                            "Week51/201226_Sunday/AIR_Mysuru/0630_201226.m4a",
                                            "",
                                        ],
                                    }
                                ],
                            },
                            "2026-12-21": {
                                "date": "2026-12-21",
                                "slots": [
                                    {
                                        "time": "06:30",
                                        "program": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": ""},
                                        "archive_files": [
                                            {"rel_path": "Week52/211226_Monday/AIR_Mysuru/0630_211226.m4a"}
                                        ],
                                    }
                                ],
                            },
                            "2026-12-22": {
                                "date": "2026-12-22",
                                "slots": [
                                    {
                                        "time": "06:30",
                                        "program": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": ""},
                                        "archive_files": [],
                                    }
                                ],
                            },
                        },
                        "regular_programs": [],
                    }
                ),
                encoding="utf-8",
            )

            provider = FileSystemRegularScheduleProvider(web_dir)
            svc = RegularProgramsService(provider, self.catalog)
            listed = svc.list_regular_programs(station_id="AIR_Mysuru")
            by_time = {item["time"]: item for item in listed["programs"]}
            self.assertEqual(by_time["06:30"]["dates"], ["2026-12-20", "2026-12-21", "2026-12-22"])
            self.assertEqual(by_time["06:30"]["recorded_dates"], ["2026-12-20", "2026-12-21"])
            self.assertEqual(by_time["06:30"]["recorded_days_count"], 2)

    def test_detected_clusters_with_title_key_deduplicate_yaml_and_preserve_headings(self) -> None:
        corpus = _make_sample_corpus()
        corpus = RegularScheduleCorpus(
            slots_by_key=corpus.slots_by_key,
            regular_programs={
                "AIR_Mysuru": [
                    # Matches YAML entry at 06:30 using legacy/extractor `title` + `count` keys
                    {
                        "time": "06:30",
                        "title": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": ""},
                        "dates": ["2026-04-10", "2026-04-11", "2026-04-12"],
                        "count": 3,
                    },
                    # Unconfigured recurring cluster using `title` + `count` keys
                    {
                        "time": "07:15",
                        "title": {"kn": "ವಚನಾಮೃತ", "en": "Vachanamrutha", "rom": ""},
                        "dates": ["2026-04-10", "2026-04-11"],
                        "count": 2,
                    },
                    # Blank title cluster should be skipped
                    {
                        "time": "08:00",
                        "title": {"kn": "", "en": "", "rom": ""},
                        "dates": ["2026-04-10", "2026-04-11"],
                        "count": 2,
                    },
                ]
            },
        )
        svc = RegularProgramsService(FakeScheduleProvider(corpus), self.catalog)
        listed = svc.list_regular_programs(station_id="AIR_Mysuru")

        chintana_items = [p for p in listed["programs"] if p["time"] == "06:30"]
        self.assertEqual(len(chintana_items), 1)
        self.assertTrue(chintana_items[0]["yaml_configured"])

        vachana_items = [p for p in listed["programs"] if p["time"] == "07:15"]
        self.assertEqual(len(vachana_items), 1)
        self.assertEqual(vachana_items[0]["program"]["kn"], "ವಚನಾಮೃತ")
        self.assertEqual(vachana_items[0]["program"]["en"], "Vachanamrutha")
        self.assertEqual(vachana_items[0]["days_count"], 2)

        blank_items = [p for p in listed["programs"] if p["time"] == "08:00"]
        self.assertEqual(blank_items, [])


if __name__ == "__main__":
    unittest.main()
