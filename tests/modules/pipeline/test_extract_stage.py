"""Unit tests for the native modular schedule extractor (`app/modules/pipeline/extractor/`)."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from app.modules.pipeline.extract_stage import extract_schedules
from app.modules.pipeline.extractor import extract_timed_segments
from app.modules.pipeline.models import BulletinWindow


class ExtractStageTests(unittest.TestCase):
    """Covers trilingual parsing, bulletin-only filtering, next-day resolution, and regular slots."""

    def test_extract_timed_segments_parses_4digit_colon_ampm_and_skips_noise(self) -> None:
        text = (
            "ಆಕಾಶವಾಣಿ ಮೈಸೂರು fm 106 ಸಮಯವಾಗಿದೆ 0600 ಇಂದು ನಮ್ಮ ನಿಲಯದಿಂದ ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯ.\n"
            "0610 ಗೀತಾರಾಧನ.\n"
            "0630 ಬೆಂಗಳೂರು ಕೇಂದ್ರದಿಂದ ಚಿಂತನ.\n"
            "0745.\n"
            "ಕಥೆ ಹೇಳ್ತಿಯೋ 1030 ಮುಂಮುಷೆಗೆ ಮಕ್ಕಳ ಮಂಟಪ ಕಾರ್ಯಕ್ರಮ.\n"
            "ಸಂಜೆ 1830 ಬೆಂಗಳೂರು ಕೇಂದ್ರದಿಂದ ಜಿಲ್ಲಾ ವಾರ್ತಾ ಪತ್ರ.\n"
            "2026ರಲ್ಲಿ ವಿಶೇಷ ಕಾರ್ಯಕ್ರಮ 7:30 PM ಚಿತ್ರಗೀತೆಗಳು.\n"
        )
        segs = extract_timed_segments(text)
        by_time = dict(segs)
        self.assertNotIn("06:00", by_time)
        self.assertNotIn("07:45", by_time)
        self.assertNotIn("20:26", by_time)
        self.assertEqual(by_time["06:10"], "ಗೀತಾರಾಧನ.")
        self.assertEqual(by_time["06:30"], "ಬೆಂಗಳೂರು ಕೇಂದ್ರದಿಂದ ಚಿಂತನ.")
        self.assertIn("ಮಕ್ಕಳ ಮಂಟಪ", by_time["10:30"])
        self.assertIn("ಜಿಲ್ಲಾ ವಾರ್ತಾ ಪತ್ರ", by_time["18:30"])
        self.assertEqual(by_time["19:30"], "ಚಿತ್ರಗೀತೆಗಳು.")

    def test_bulletin_only_filtering_trilingual_merge_and_next_day(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts" / "AIR_Mysuru"
            transcripts.mkdir(parents=True)
            archive = root / "fm_archive" / "Week52" / "201226_Sunday" / "AIR_Mysuru"
            archive.mkdir(parents=True)
            (archive / "0600_201226.m4a").write_bytes(b"a")
            (archive / "0615_201226.m4a").write_bytes(b"a")

            # Dec 21 has archive audio but NO transcript yet.
            dec21_arch = root / "fm_archive" / "Week52" / "211226_Monday" / "AIR_Mysuru"
            dec21_arch.mkdir(parents=True)
            (dec21_arch / "0600_211226.m4a").write_bytes(b"a")

            # Combined trilingual bulletin for Dec 20.
            (transcripts / "201226_combined_clean_kannada.txt").write_text(
                "0610 ಗೀತಾರಾಧನ.\n0630 ಚಿಂತನ.\n",
                encoding="utf-8",
            )
            (transcripts / "201226_combined_english.txt").write_text(
                "0610 Geetharadhana.\nAt 0630, Chinthana.\n",
                encoding="utf-8",
            )
            (transcripts / "201226_combined_romanized.txt").write_text(
                "0610 Geetharadhana.\n0630 Chinthana.\n",
                encoding="utf-8",
            )

            # Non-bulletin transcript at 14:00 should be ignored by bulletin-only filter.
            (transcripts / "201226_1400_16k_clean_kannada.txt").write_text(
                "1415 ತಪ್ಪು ಕಾರ್ಯಕ್ರಮ.\n",
                encoding="utf-8",
            )

            # 23:00 night bulletin on Dec 19 has includes_next_day=True -> maps to Dec 20.
            (transcripts / "191226_2300_16k_clean_kannada.txt").write_text(
                "0715 ಕಾದಂಬರಿ ವಿಹಾರ.\n",
                encoding="utf-8",
            )

            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text(
                "stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n    name_kn: ಮೈಸೂರು\n",
                encoding="utf-8",
            )
            headings_yaml = root / "program_headings.yaml"
            headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")
            reg_dir = root / "regular_programs"
            reg_dir.mkdir()
            (reg_dir / "AIR_Mysuru.yaml").write_text(
                "station_id: AIR_Mysuru\nprograms:\n"
                "  - time: '06:00'\n    title:\n      kn: 'ಕಾರ್ಯಕ್ರಮಗಳು'\n      en: 'Schedule'\n",
                encoding="utf-8",
            )

            web_dir = root / "web"
            windows = {
                "AIR_Mysuru": (
                    BulletinWindow.parse("06:00-06:05", includes_next_day=False),  # type: ignore[arg-type]
                    BulletinWindow.parse("23:00-23:05", includes_next_day=True),  # type: ignore[arg-type]
                )
            }
            res = extract_schedules(
                transcripts_dir=root / "transcripts",
                archive_dir=root / "fm_archive",
                output_web_dir=web_dir,
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                readonly_legacy_prefix=root / "legacy",
                regular_programs_dir=reg_dir,
                bulletin_windows_by_station=windows,
                bulletin_tolerance_minutes=20,
                chunk_duration_min=15,
                apply=True,
            )

            self.assertEqual(res.stations_written, ["AIR_Mysuru"])
            payload = json.loads((web_dir / "data" / "AIR_Mysuru.json").read_text(encoding="utf-8"))
            dec20_slots = {s["time"]: s for s in payload["days"]["2026-12-20"]["slots"]}

            # Trilingual combined slots extracted cleanly with archive coverage.
            self.assertEqual(dec20_slots["06:10"]["program"]["kn"], "ಗೀತಾರಾಧನ.")
            self.assertEqual(dec20_slots["06:10"]["program"]["en"], "Geetharadhana.")
            self.assertEqual(dec20_slots["06:10"]["program"]["rom"], "Geetharadhana.")
            self.assertTrue(dec20_slots["06:10"]["archived"])

            # Non-bulletin 14:00 transcript was skipped.
            self.assertNotIn("14:15", dec20_slots)

            # 23:00 night bulletin on Dec 19 mapped to Dec 20.
            self.assertEqual(dec20_slots["07:15"]["program"]["kn"], "ಕಾದಂಬರಿ ವಿಹಾರ.")

            # Dec 21 (untranscribed) got configured regular show instead of Broadcast (06:00).
            dec21_slots = {s["time"]: s for s in payload["days"]["2026-12-21"]["slots"]}
            self.assertEqual(dec21_slots["06:00"]["program"]["en"], "Schedule")
            self.assertTrue(dec21_slots["06:00"]["expected_from_schedule"])
            self.assertTrue(dec21_slots["06:00"]["archived"])

    def test_regular_yaml_heading_with_transcript_subheading_and_dedup(self) -> None:
        from app.modules.pipeline.extractor.regular_slots import apply_configured_regular_programs
        from app.modules.schedules.title_normalizer import normalize_program_title

        days = {
            "2026-12-19": {  # Saturday
                "slots": [
                    {
                        "time": "10:00",
                        "program": {
                            "kn": "ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತದಲ್ಲಿ ಟಿ.ಬಿ. ಶಂಕರನಾರಾಯಣ ಅವರ ಗಾಯನ.",
                            "en": "Carnatic Classical Music: T.B. Shankara Narayana vocal.",
                            "rom": "",
                        },
                    },
                    {
                        "time": "07:15",
                        "program": {
                            "kn": "ಬೆಂಗಳೂರು ಕೇಂದ್ರದಿಂದ ಯುವಜನತೆ ಕುರಿತು ಕಾರ್ಯಕ್ರಮ.",
                            "en": "a program sponsored by Bengaluru center about youth.",
                            "rom": "",
                        },
                    },
                    {
                        "time": "06:30",
                        "program": {
                            "kn": "ಚಿಂತನ.",
                            "en": "Chintana.",
                            "rom": "",
                        },
                    },
                ]
            }
        }
        configured = [
            {
                "time": "10:00",
                "days": ["Saturday"],
                "title": {"kn": "ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ", "en": "Carnatic Classical Music"},
            },
            {
                "time": "07:15",
                "days": ["Saturday"],
                "title": {"kn": "ಜೀವನ ಜೋಪಾನ", "en": "Jeevana Jopana"},
            },
            {
                "time": "06:30",
                "title": {"kn": "ಚಿಂತನ", "en": "Chintana"},
            },
        ]

        apply_configured_regular_programs(days, configured, inject_missing=False)
        by_time = {s["time"]: s for s in days["2026-12-19"]["slots"]}

        # Leading YAML prefix (including Kannada `ದಲ್ಲಿ`) stripped from subheading
        self.assertEqual(
            by_time["10:00"]["program"]["kn"],
            "ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ\nಟಿ.ಬಿ. ಶಂಕರನಾರಾಯಣ ಅವರ ಗಾಯನ.",
        )
        self.assertEqual(
            by_time["10:00"]["program"]["en"],
            "Carnatic Classical Music\nT.B. Shankara Narayana vocal.",
        )

        # Non-matching transcript details preserved intact in subheading
        self.assertEqual(
            by_time["07:15"]["program"]["kn"],
            "ಜೀವನ ಜೋಪಾನ\nಬೆಂಗಳೂರು ಕೇಂದ್ರದಿಂದ ಯುವಜನತೆ ಕುರಿತು ಕಾರ್ಯಕ್ರಮ.",
        )
        self.assertEqual(
            by_time["07:15"]["program"]["en"],
            "Jeevana Jopana\na program sponsored by Bengaluru center about youth.",
        )

        # Identical transcript title produces no redundant subheading
        self.assertEqual(by_time["06:30"]["program"]["kn"], "ಚಿಂತನ")
        self.assertEqual(by_time["06:30"]["program"]["en"], "Chintana")

        # Live overlay with updated YAML title replaces heading while preserving subheading
        configured[1]["title"]["en"] = "Jeevana Jopana (Updated)"
        apply_configured_regular_programs(days, configured, inject_missing=False)
        self.assertEqual(
            by_time["07:15"]["program"]["en"],
            "Jeevana Jopana (Updated)\na program sponsored by Bengaluru center about youth.",
        )

        # Title normalizer preserves \n heading/subheading split
        norm = normalize_program_title(by_time["07:15"]["program"]["en"], "en")
        self.assertIn("\n", norm)
        self.assertTrue(norm.startswith("Jeevana Jopana (Updated)\n"))

    def test_regular_time_range_parsing_and_exact_archive_boundary(self) -> None:
        from app.modules.pipeline.extractor.archive_matcher import attach_archive_coverage
        from app.modules.pipeline.extractor.regular_slots import apply_configured_regular_programs
        from app.modules.pipeline.extractor.time_parser import parse_time_slot_spec

        self.assertEqual(parse_time_slot_spec("06:55-07:00"), ("06:55", "07:00"))
        self.assertEqual(parse_time_slot_spec("0655:0700"), ("06:55", "07:00"))
        self.assertEqual(parse_time_slot_spec("0655-0700"), ("06:55", "07:00"))
        self.assertEqual(parse_time_slot_spec("06:55"), ("06:55", None))

        days = {"2026-12-19": {"date": "2026-12-19", "slots": []}}
        configured = [
            {"time": "06:55-07:00", "title": {"kn": "ಸಂಸ್ಕೃತದಲ್ಲಿ ವಾರ್ತಾ ಪ್ರಸಾರ", "en": "Sanskrit News"}},
            {"time": "07:05", "title": {"kn": "ಪ್ರದೇಶ ಸಮಾಚಾರ", "en": "Pradesha Samachara"}},
        ]
        apply_configured_regular_programs(days, configured)
        slots = days["2026-12-19"]["slots"]
        recordings = [
            (375, "Week51/191226_Saturday/AIR_Dharwad/0615_191226_45m.m4a"),  # 06:15-07:00
            (420, "Week51/191226_Saturday/AIR_Dharwad/0700_191226_60m.m4a"),  # 07:00-08:00
        ]
        attach_archive_coverage(slots, recordings)
        by_time = {s["time"]: s for s in slots}
        self.assertEqual(by_time["06:55"]["end_time"], "07:00")
        self.assertEqual(
            by_time["06:55"]["archive_files"],
            ["Week51/191226_Saturday/AIR_Dharwad/0615_191226_45m.m4a"],
        )
        self.assertEqual(
            by_time["07:05"]["archive_files"],
            ["Week51/191226_Saturday/AIR_Dharwad/0700_191226_60m.m4a"],
        )


if __name__ == "__main__":
    unittest.main()
