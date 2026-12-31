"""Unit tests for Feature 3 (schedules): SchedulesService and filesystem repositories."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

import yaml

from app.core.exceptions import NotFoundError, ValidationError
from app.modules.schedules import (
    FileSystemScheduleDataRepository,
    FileSystemTranscriptRepository,
    SchedulesService,
    StationConfigCatalogRepository,
)


class TestSchedulesService(unittest.TestCase):
    def _build_service(self, root: Path) -> SchedulesService:
        return SchedulesService(
            catalog_provider=StationConfigCatalogRepository(
                root / "config" / "stations.yaml",
                root / "config" / "program_headings.yaml",
                root / "config" / "carousel_topics.yaml",
                root / "config" / "tag_translations.yaml",
            ),
            transcript_repository=FileSystemTranscriptRepository(root / "config" / "app.yaml"),
            schedule_data_repository=FileSystemScheduleDataRepository(root / "web"),
        )

    def test_program_catalog_extracts_slots_headings_and_common_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(parents=True)
            cfg_path = root / "config" / "stations.yaml"
            headings_path = root / "config" / "program_headings.yaml"
            headings_path.write_text(
                yaml.safe_dump(
                    {
                        "common_program_headings": {
                            "ಮಿರ್ಚಿ ಮಂಡಕ್ಕಿ": ["ಮಿರ್ಚಿ ಮಂಡಕ್ಕೆ"],
                            "ಆರೋಗ್ಯಬಿಂದು": [],
                        }
                    },
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            cfg_path.write_text(
                yaml.safe_dump(
                    {
                        "stations": {
                            "mysuru": {
                                "display_name": "AIR Mysuru",
                                "name_kn": "ಎಐಆರ್ ಮೈಸೂರು",
                                "regular_slots": [
                                    {"time": "06:30", "kn": "ಚಿಂತನ", "en": "Chintana"},
                                    {"time": "07:00", "kn": "ಶುಭೋದಯ ಕರ್ನಾಟಕ", "en": "Shubhodaya Karnataka"},
                                ],
                                "weekly_slots": [
                                    {
                                        "weekday": "Sunday",
                                        "time": "10:15",
                                        "kn": "ಮಕ್ಕಳ ಮಂಟಪ",
                                        "en": "Makkala Mantapa",
                                    }
                                ],
                            }
                        },
                    },
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            svc = self._build_service(root)
            catalog = svc.get_program_catalog()

            self.assertIn("mysuru", catalog.stations)
            reg_slots = catalog.stations["mysuru"]["regular_slots"]
            self.assertEqual(reg_slots[0]["time_min"], 390)
            self.assertEqual(reg_slots[1]["time_min"], 420)
            self.assertEqual(catalog.stations["mysuru"]["weekly_slots"][0]["weekday"], "Sunday")
            self.assertEqual(catalog.stations["mysuru"]["weekly_slots"][0]["time_min"], 615)

            # Headings sorted longest-first
            self.assertEqual(catalog.headings[0]["en"], "Shubhodaya Karnataka")
            self.assertEqual(catalog.common_program_headings["ಮಿರ್ಚಿ ಮಂಡಕ್ಕಿ"], ["ಮಿರ್ಚಿ ಮಂಡಕ್ಕೆ"])

            # Station manifest built directly from config/stations.yaml
            manifest = svc.get_stations_manifest()
            self.assertEqual(len(manifest), 1)
            self.assertEqual(manifest[0]["id"], "mysuru")
            self.assertEqual(manifest[0]["name_kn"], "ಎಐಆರ್ ಮೈಸೂರು")

            # Live mtime update reloads without restart
            headings_path.write_text(
                yaml.safe_dump({"common_program_headings": {"ಹೊಸ ಶೋ": []}}, allow_unicode=True),
                encoding="utf-8",
            )
            os.utime(headings_path, (headings_path.stat().st_atime + 2, headings_path.stat().st_mtime + 2))
            refreshed = svc.get_program_catalog()
            self.assertIn("ಹೊಸ ಶೋ", refreshed.common_program_headings)

    def test_transcripts_listing_grouping_security_and_reading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            input_dir = root / "transcripts"
            mysuru_dir = input_dir / "mysuru" / "2026-04"
            mysuru_dir.mkdir(parents=True)

            # Valid bulletin with all three variants
            (mysuru_dir / "2026-04-10_0600_clean_kannada.txt").write_text("ಶುಭೋದಯ", encoding="utf-8")
            (mysuru_dir / "2026-04-10_0600_english.txt").write_text("Good morning", encoding="utf-8")
            (mysuru_dir / "2026-04-10_0600_vaani_medium_kannada.txt").write_text("raw kn", encoding="utf-8")

            # Bookkeeping folder copy should be ignored (must not make basename ambiguous)
            hidden_dir = input_dir / "mysuru" / "_backup"
            hidden_dir.mkdir(parents=True)
            (hidden_dir / "2026-04-10_0600_clean_kannada.txt").write_text("backup copy", encoding="utf-8")

            # Ambiguous duplicate across two active subfolders must be excluded
            dup_a = input_dir / "mysuru" / "a"
            dup_b = input_dir / "mysuru" / "b"
            dup_a.mkdir(parents=True)
            dup_b.mkdir(parents=True)
            (dup_a / "2026-04-09_dup_clean_kannada.txt").write_text("copy A", encoding="utf-8")
            (dup_b / "2026-04-09_dup_clean_kannada.txt").write_text("copy B", encoding="utf-8")

            # Second station
            dharwad_dir = input_dir / "dharwad"
            dharwad_dir.mkdir(parents=True)
            (dharwad_dir / "2026-04-11_0700_english.txt").write_text("Dharwad EN", encoding="utf-8")

            (root / "config").mkdir(parents=True, exist_ok=True)
            (root / "config" / "app.yaml").write_text(
                yaml.safe_dump({"schedule_extractor": {"input_dir": str(input_dir)}}),
                encoding="utf-8",
            )
            svc = self._build_service(root)

            all_bulletins = svc.list_transcripts()
            # 2026-04-11 (dharwad) first, then 2026-04-10 (mysuru) + raw vaani stem; ambiguous dup excluded
            self.assertEqual(all_bulletins[0].station_id, "dharwad")
            self.assertEqual(all_bulletins[0].date, "2026-04-11")
            self.assertEqual(all_bulletins[0].variants, {"en": "2026-04-11_0700_english.txt"})

            mysuru_only = svc.list_transcripts(station_id="mysuru")
            by_name = {b.name: b for b in mysuru_only}
            self.assertIn("2026-04-10_0600", by_name)
            self.assertEqual(
                by_name["2026-04-10_0600"].variants,
                {
                    "kn": "2026-04-10_0600_clean_kannada.txt",
                    "en": "2026-04-10_0600_english.txt",
                },
            )
            self.assertIn("2026-04-10_0600_vaani_medium_kannada", by_name)
            self.assertNotIn("2026-04-09_dup", by_name)

            # Reading valid transcript succeeds
            self.assertEqual(
                svc.get_transcript_text("mysuru", "2026-04-10_0600_clean_kannada.txt"),
                "ಶುಭೋದಯ",
            )

            # Reading ambiguous or missing transcript raises NotFoundError
            with self.assertRaises(NotFoundError):
                svc.get_transcript_text("mysuru", "2026-04-09_dup_clean_kannada.txt")
            with self.assertRaises(NotFoundError):
                svc.get_transcript_text("mysuru", "2026-04-01_missing_english.txt")

            # Invalid patterns raise ValidationError
            with self.assertRaises(ValidationError):
                svc.get_transcript_text("../etc", "2026-04-10_0600_english.txt")
            with self.assertRaises(ValidationError):
                svc.get_transcript_text("mysuru", "secret.txt")

    def test_schedule_data_file_resolution_and_security(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "web" / "data"
            data_dir.mkdir(parents=True)
            stations_file = data_dir / "stations.json"
            stations_file.write_text('{"stations": []}', encoding="utf-8")
            (data_dir / ".extract_cache.json").write_text("{}", encoding="utf-8")
            (root / "web" / "tags.db").write_text("sqlite", encoding="utf-8")

            svc = self._build_service(root)
            self.assertEqual(svc.resolve_schedule_data_file("stations.json"), stations_file.resolve())

            for bad in (".extract_cache.json", "../tags.db", "missing.json", "stations.txt"):
                with self.assertRaises(NotFoundError):
                    svc.resolve_schedule_data_file(bad)

    def test_tag_translations_and_topic_label_kn_live_reload(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(parents=True)
            (root / "config" / "stations.yaml").write_text(
                yaml.safe_dump({"stations": {}}, allow_unicode=True),
                encoding="utf-8",
            )
            (root / "config" / "carousel_topics.yaml").write_text(
                yaml.safe_dump(
                    {"topics": [{"id": "bhakti", "label": "Bhakti", "label_kn": "ಭಕ್ತಿ", "keywords": []}]},
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            tags_path = root / "config" / "tag_translations.yaml"
            tags_path.write_text(
                yaml.safe_dump({"tags": {"Music": {"kn": "ಸಂಗೀತ", "en": "Music"}}}, allow_unicode=True),
                encoding="utf-8",
            )

            svc = self._build_service(root)
            catalog = svc.get_program_catalog()
            self.assertEqual(catalog.carousel_topics[0]["label_kn"], "ಭಕ್ತಿ")
            self.assertEqual(catalog.tag_translations["Music"], {"kn": "ಸಂಗೀತ", "en": "Music"})

            # Live mtime update reloads tag_translations without restart
            tags_path.write_text(
                yaml.safe_dump(
                    {"tags": {"Music": {"kn": "ಸಂಗೀತ", "en": "Music"}, "News": {"kn": "ವಾರ್ತೆ", "en": "News"}}},
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            os.utime(tags_path, (tags_path.stat().st_atime + 2, tags_path.stat().st_mtime + 2))
            refreshed = svc.get_program_catalog()
            self.assertEqual(refreshed.tag_translations["News"], {"kn": "ವಾರ್ತೆ", "en": "News"})

    def test_get_on_now_resolves_current_and_next_slots(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(parents=True)
            (root / "web" / "data").mkdir(parents=True)
            (root / "config" / "stations.yaml").write_text(
                yaml.safe_dump(
                    {
                        "stations": {
                            "mysuru": {
                                "display_name": "Mysuru",
                                "name_kn": "ಮೈಸೂರು",
                                "live_stream_url": "https://example.test/mysuru.m3u8",
                            },
                            "dharwad": {
                                "display_name": "Dharwad",
                                "name_kn": "ಧಾರವಾಡ",
                            },
                        }
                    },
                    allow_unicode=True,
                ),
                encoding="utf-8",
            )
            (root / "web" / "data" / "mysuru.json").write_text(
                '{"days": {"2026-12-25": {"slots": ['
                '{"time": "06:00", "program": {"kn": "ಸುಪ್ರಭಾತ", "en": "Suprabhata"}},'
                '{"time": "07:00", "program": {"kn": "ವಾರ್ತೆಗಳು", "en": "News"}},'
                '{"time": "08:30", "program": {"kn": "ಸಂಗೀತ", "en": "Music\\nClassical concert"}}'
                ']}}}',
                encoding="utf-8",
            )

            svc = self._build_service(root)
            res = svc.get_on_now(date_str="2026-12-25", time_str="07:15")
            self.assertEqual(res["date"], "2026-12-25")
            self.assertEqual(res["time"], "07:15")
            by_id = {st["station_id"]: st for st in res["stations"]}

            self.assertTrue(by_id["mysuru"]["has_live_stream"])
            self.assertEqual(by_id["mysuru"]["current"]["time"], "07:00")
            self.assertEqual(by_id["mysuru"]["current"]["en"], "News")
            self.assertEqual(by_id["mysuru"]["next"]["time"], "08:30")
            self.assertEqual(by_id["mysuru"]["next"]["en"], "Music")
            self.assertEqual(by_id["mysuru"]["next"]["subheading"], {"en": "Classical concert"})

            self.assertFalse(by_id["dharwad"]["has_live_stream"])
            self.assertIsNone(by_id["dharwad"]["current"])
            self.assertIsNone(by_id["dharwad"]["next"])

    def test_search_transcripts_deduplicates_same_slot_preferring_combined(self) -> None:
        from app.modules.schedules.service import SchedulesService

        class _StubTranscriptRepo:
            def sync_index(self, *_args, **_kwargs):
                return {"total_files": 2, "total_segments": 3}

            def search(self, *_args, **_kwargs):
                return [
                    {
                        "station_id": "AIR_Dharwad",
                        "broadcast_date": "2026-11-27",
                        "slot_time": "09:05",
                        "lang": "en",
                        "filename": "271126_0650_16k_english.txt",
                        "line_no": 4,
                        "content": "Information on lung cancer. Sponsor: Indian Cancer Society.",
                    },
                    {
                        "station_id": "AIR_Dharwad",
                        "broadcast_date": "2026-11-27",
                        "slot_time": "09:05",
                        "lang": "en",
                        "filename": "271126_combined_english.txt",
                        "line_no": 8,
                        "content": "At 0905, information on lung cancer, sponsored by Indian Cancer Society.",
                    },
                    {
                        "station_id": "AIR_Dharwad",
                        "broadcast_date": "2026-11-27",
                        "slot_time": "18:15",
                        "lang": "en",
                        "filename": "271126_combined_english.txt",
                        "line_no": 12,
                        "content": "At 1815, information about lung cancer.",
                    },
                ]

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "web" / "data").mkdir(parents=True)
            (root / "config").mkdir(parents=True)
            (root / "config" / "stations.yaml").write_text(
                yaml.safe_dump({"stations": {"AIR_Dharwad": {"display_name": "Dharwad", "name_kn": "ಧಾರವಾಡ"}}}),
                encoding="utf-8",
            )
            (root / "web" / "data" / "AIR_Dharwad.json").write_text(
                '{"days": {"2026-11-27": {"slots": ['
                '{"time": "09:05", "program": {"en": "Health"}, "archive_files": ["0900_271126.m4a"]},'
                '{"time": "18:15", "program": {"en": "Health"}, "archive_files": ["1800_271126.m4a"]}'
                ']}}}',
                encoding="utf-8",
            )
            svc = self._build_service(root)
            svc._transcript_search_repo = _StubTranscriptRepo()
            res = svc.search_transcripts("lung cancer", recorded_only=True, limit=10)
            self.assertEqual(res["count"], 2)
            self.assertEqual([r["time"] for r in res["results"]], ["09:05", "18:15"])
            self.assertEqual(res["results"][0]["filename"], "271126_combined_english.txt")

    def test_rss_feed_and_search_handle_dict_shaped_days(self) -> None:
        from app.modules.schedules.rss_feed import build_station_rss_xml

        payload = {
            "station": {"id": "AIR_Mysuru", "name": "Mysuru", "name_kn": "ಮೈಸೂರು"},
            "days": {
                "2026-12-28": {
                    "date": "2026-12-28",
                    "slots": [
                        {
                            "time": "12:05",
                            "program": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"},
                            "archive_files": ["Week53/281226_Monday/AIR_Mysuru/1200_281226_60m.m4a"],
                        }
                    ],
                }
            },
        }
        xml_text = build_station_rss_xml(payload, base_url="https://taranga.siritech.cc", lang="kn")
        self.assertIn("<item>", xml_text)
        self.assertIn("ವನಿತಾ ವಿಹಾರ (2026-12-28 12:05)", xml_text)
        self.assertIn('type="audio/mp4"', xml_text)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "web" / "data").mkdir(parents=True)
            (root / "config").mkdir(parents=True)
            (root / "config" / "stations.yaml").write_text(
                yaml.safe_dump({"stations": {"AIR_Mysuru": {"display_name": "Mysuru", "name_kn": "ಮೈಸೂರು"}}}),
                encoding="utf-8",
            )
            (root / "web" / "data" / "AIR_Mysuru.json").write_text(
                '{"days": {"2026-12-28": {"date": "2026-12-28", "slots": ['
                '{"time": "12:05", "program": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"}, '
                '"archive_files": ["1200_281226_60m.m4a"]}]}}}',
                encoding="utf-8",
            )
            svc = self._build_service(root)
            hits = svc.search_schedules("Vanita Vihara", recorded_only=True)
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0]["date"], "2026-12-28")
            self.assertEqual(hits[0]["time"], "12:05")

    def test_all_stations_rss_deduplicates_syndicated_and_opml_lists_all(self) -> None:
        from app.modules.schedules.rss_feed import build_all_stations_rss_xml, build_stations_opml

        st_mys = {"id": "AIR_Mysuru", "name": "Mysuru", "name_kn": "ಮೈಸೂರು"}
        st_dwr = {"id": "AIR_Dharwad", "name": "Dharwad", "name_kn": "ಧಾರವಾಡ"}
        p_mys = {
            "days": {
                "2026-12-28": {
                    "slots": [
                        {
                            "time": "12:05",
                            "syndicated_id": "vanita_vihara",
                            "program": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"},
                            "archive_files": ["AIR_Mysuru/1200_281226_60m.m4a"],
                        }
                    ]
                }
            }
        }
        p_dwr = {
            "days": {
                "2026-12-28": {
                    "slots": [
                        {
                            "time": "12:05",
                            "syndicated_id": "vanita_vihara",
                            "program": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"},
                            "archive_files": ["AIR_Dharwad/1200_281226_60m.m4a"],
                        },
                        {
                            "time": "18:30",
                            "program": {"kn": "ಜಿಲ್ಲಾ ವಾರ್ತಾ ಪತ್ರ", "en": "Jilla Vartha Patra"},
                            "archive_files": ["AIR_Dharwad/1800_281226_60m.m4a"],
                        },
                    ]
                }
            }
        }
        xml_text = build_all_stations_rss_xml(
            [(st_mys, p_mys), (st_dwr, p_dwr)],
            base_url="https://taranga.siritech.cc",
            lang="en",
        )
        self.assertEqual(xml_text.count("<item>"), 2)
        self.assertIn("2 stations", xml_text)
        self.assertIn("Jilla Vartha Patra", xml_text)

        opml_text = build_stations_opml([st_mys, st_dwr], base_url="https://taranga.siritech.cc", lang="kn")
        self.assertIn('xmlUrl="https://taranga.siritech.cc/feeds/AIR_Mysuru.xml?lang=kn"', opml_text)
        self.assertIn('xmlUrl="https://taranga.siritech.cc/feeds/AIR_Dharwad.xml?lang=kn"', opml_text)


if __name__ == "__main__":
    unittest.main()
