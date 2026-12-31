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
        self.assertEqual(
            by_time["10:00"]["heading"],
            {"kn": "ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ", "en": "Carnatic Classical Music"},
        )
        self.assertEqual(
            by_time["10:00"]["subheading"],
            {"kn": "ಟಿ.ಬಿ. ಶಂಕರನಾರಾಯಣ ಅವರ ಗಾಯನ.", "en": "T.B. Shankara Narayana vocal."},
        )

        # Space-separated prefix is also stripped without duplicating the regular title
        space_days = {
            "2026-12-28": {
                "slots": [
                    {
                        "time": "12:05",
                        "program": {
                            "kn": "ವನಿತಾ ವಿಹಾರ ನನ್ನ ನಲ್ಲಿಮೆಯ ಪುಸ್ತಕ ವಿದ್ಯಾಶಿರಹಟ್ಟಿ.",
                            "en": "Vanita Vihara writer Vidya Shirahatti speaks.",
                            "rom": "",
                        },
                    }
                ]
            }
        }
        apply_configured_regular_programs(
            space_days,
            [{"time": "12:05-12:35", "title": {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"}}],
            inject_missing=False,
        )
        s1205 = space_days["2026-12-28"]["slots"][0]
        self.assertEqual(s1205["heading"], {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"})
        self.assertEqual(
            s1205["subheading"],
            {"kn": "ನನ್ನ ನಲ್ಲಿಮೆಯ ಪುಸ್ತಕ ವಿದ್ಯಾಶಿರಹಟ್ಟಿ.", "en": "writer Vidya Shirahatti speaks."},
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

    def test_regular_heading_falls_back_when_transcript_names_different_known_program(self) -> None:
        from app.modules.pipeline.extractor.regular_slots import apply_configured_regular_programs

        configured = [
            {"time": "06:40-06:50", "title": {"kn": "ಪದ ಸಂಸ್ಕೃತಿ", "en": "Pada Samskruthi"}},
            {"time": "06:50-06:55", "title": {"kn": "ರೈತರಿಗೆ ಸಲಹೆಗಳು", "en": "Advice for Farmers"}},
            {"time": "08:30-08:35", "title": {"kn": "ಆಯುಷ್ವಾಣಿ", "en": "Ayushvani"}},
            {
                "time": "09:00-09:30",
                "days": ["Monday"],
                "title": {
                    "kn": "ನಾರಾಯಣ ಆಸ್ಪತ್ರೆ ಪ್ರಾಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕ್ರಮ",
                    "en": "Narayana Hospital Sponsored Health Program",
                },
                "cleanup_kn_prefixes": ["ನಮ್ಮ ಆರೋಗ್ಯ"],
            },
            {"time": "12:35-12:45", "title": {"kn": "ಭಕ್ತಿ ಗೀತೆಗಳು", "en": "Devotional Songs"}},
            {"time": "12:45-13:00", "title": {"kn": "ಜಾನಪದ ಸಂಗೀತ", "en": "Folk Songs"}},
            {"time": "20:00-20:15", "title": {"kn": "ಯುವವಾಣಿ", "en": "Yuvavani"}},
            {"time": "20:15-20:30", "title": {"kn": "ಕನ್ನಡ ಚಿತ್ರಗೀತೆಗಳು", "en": "Kannada Film Songs"}},
            {"time": "20:30-20:45", "title": {"kn": "ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು", "en": "Hindi Film Songs"}},
        ]
        days = {
            "2026-12-28": {  # Monday
                "slots": [
                    {
                        # Matches configured slot (ಪದ ಸಂಸ್ಕೃತಿ) even though ರೈತರಿಗೆ ಸಲಹೆಗಳು appears later
                        "time": "06:40",
                        "program": {
                            "kn": "ಪದ ಸಂಸ್ಕೃತಿ, ಕನ್ನಡ ಪದಗಳ ಬಳಕೆ ಕಲಿಕೆಯ ವಿಶಿಷ್ಟ ಬಾನುಲಿ ಸರಣಿ, ರೈತರಿಗೆ ಸಲಹೆಗಳು.",
                            "en": "Pada Samskruthi, a special series on Kannada words.",
                            "rom": "",
                        },
                    },
                    {
                        # Generic additive description -> keep configured Devotional Songs heading
                        "time": "12:35",
                        "program": {"kn": "ದೇವರ ನಾಮಗಳು.", "en": "Devaranamas.", "rom": ""},
                    },
                    {
                        # Explicitly names Narayana Hospital health program via cleanup_kn_prefixes -> fallback
                        "time": "12:45",
                        "program": {
                            "kn": "ನಮ್ಮ ಆರೋಗ್ಯ ಕಾರ್ಯಕ್ರಮದಲ್ಲಿ ಚಳಿಕಾಲದಲ್ಲಿ ಶ್ವಾಸಕೋಶ ತೊಂದರೆಗಳು.",
                            "en": "in our health program, respiratory problems during winter.",
                            "rom": "",
                        },
                    },
                    {
                        # Already had Kannada Film Songs stamped previously, but subheading names Yuvavani -> fallback
                        "time": "20:15",
                        "heading": {"kn": "ಕನ್ನಡ ಚಿತ್ರಗೀತೆಗಳು", "en": "Kannada Film Songs"},
                        "subheading": {
                            "kn": "ಯುವವಾಣಿ ಯುವ ಸೆಲೆಬ್ರಿಟಿ ರಮಿಕಾ ಶಿವ ಅವರೊಂದಿಗೆ ಮಾತುಕತೆ.",
                            "en": "in Yuvavani, a conversation with Ramika Shiva.",
                        },
                        "program": {
                            "kn": "ಕನ್ನಡ ಚಿತ್ರಗೀತೆಗಳು\nಯುವವಾಣಿ ಯುವ ಸೆಲೆಬ್ರಿಟಿ ರಮಿಕಾ ಶಿವ ಅವರೊಂದಿಗೆ ಮಾತುಕತೆ.",
                            "en": "Kannada Film Songs\nin Yuvavani, a conversation with Ramika Shiva.",
                            "rom": "",
                        },
                    },
                    {
                        # Morning +12h shifted Ayushvani landed on 20:30 Hindi Film Songs -> fallback to Ayushvani
                        "time": "20:30",
                        "program": {
                            "kn": "ಆಯುಷ್ವಾಣಿ ಪ್ರಾಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕ್ರಮ ವಿಷಯ ಅಮೃತಬಳ್ಳಿ.",
                            "en": "in the program sponsored by Ayushvani, topic Amruthaballi.",
                            "rom": "",
                        },
                    },
                ]
            }
        }

        apply_configured_regular_programs(days, configured, inject_missing=False)
        by_time = {s["time"]: s for s in days["2026-12-28"]["slots"]}

        self.assertEqual(by_time["06:40"]["heading"]["kn"], "ಪದ ಸಂಸ್ಕೃತಿ")
        self.assertEqual(by_time["12:35"]["heading"]["kn"], "ಭಕ್ತಿ ಗೀತೆಗಳು")
        self.assertEqual(by_time["12:35"]["subheading"]["kn"], "ದೇವರ ನಾಮಗಳು.")

        self.assertEqual(
            by_time["12:45"]["heading"]["kn"],
            "ನಾರಾಯಣ ಆಸ್ಪತ್ರೆ ಪ್ರಾಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕ್ರಮ",
        )
        self.assertEqual(
            by_time["12:45"]["heading"]["en"],
            "Narayana Hospital Sponsored Health Program",
        )
        self.assertEqual(by_time["12:45"]["subheading"]["kn"], "ಚಳಿಕಾಲದಲ್ಲಿ ಶ್ವಾಸಕೋಶ ತೊಂದರೆಗಳು.")

        self.assertEqual(by_time["20:15"]["heading"], {"kn": "ಯುವವಾಣಿ", "en": "Yuvavani"})
        self.assertEqual(by_time["20:15"]["configured_program_tag"], "ಯುವವಾಣಿ")
        self.assertEqual(by_time["20:15"]["subheading"]["kn"], "ಯುವ ಸೆಲೆಬ್ರಿಟಿ ರಮಿಕಾ ಶಿವ ಅವರೊಂದಿಗೆ ಮಾತುಕತೆ.")

        self.assertEqual(by_time["20:30"]["heading"], {"kn": "ಆಯುಷ್ವಾಣಿ", "en": "Ayushvani"})
        self.assertEqual(by_time["20:30"]["configured_program_tag"], "ಆಯುಷ್ವಾಣಿ")

    def test_extract_aliases_and_hourly_unscheduled_slots_for_empty_and_partial_days(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts"
            archive = root / "archive"
            web_dir = root / "web"
            cfg_dir = root / "config"
            cfg_dir.mkdir(parents=True)

            # Bulletin-less station using archive folder alias `Amrutvarshini` -> `FM_Amrutvarshini`
            amrut_day = archive / "Week53" / "281226_Monday" / "Amrutvarshini"
            amrut_day.mkdir(parents=True)
            for fname in ("0600_281226.m4a", "0615_281226.m4a", "0630_281226.m4a", "0700_281226_60m.m4a"):
                (amrut_day / fname).write_bytes(b"audio")

            # Scheduled station with a morning slot and unmatched afternoon recordings
            mys_tx = transcripts / "AIR_Mysuru"
            mys_tx.mkdir(parents=True)
            (mys_tx / "281226_combined_clean_kannada.txt").write_text("0600 ಕಾರ್ಯಕ್ರಮಗಳು\n", encoding="utf-8")
            (mys_tx / "281226_combined_english.txt").write_text("0600 Schedule\n", encoding="utf-8")
            mys_day = archive / "Week53" / "281226_Monday" / "AIR_Mysuru"
            mys_day.mkdir(parents=True)
            for fname in ("0600_281226.m4a", "1400_281226.m4a", "1415_281226.m4a", "1500_281226.m4a"):
                (mys_day / fname).write_bytes(b"audio")

            stations_yaml = cfg_dir / "stations.yaml"
            stations_yaml.write_text(
                "stations:\n"
                "  FM_Amrutvarshini:\n"
                "    display_name: Amrutvarshini\n"
                "    name_kn: ಅಮೃತವರ್ಷಿಣಿ\n"
                "    archive_aliases:\n"
                "      - Amrutvarshini\n"
                "  AIR_Mysuru:\n"
                "    display_name: Mysuru\n"
                "    name_kn: ಮೈಸೂರು\n",
                encoding="utf-8",
            )
            headings_yaml = cfg_dir / "program_headings.yaml"
            headings_yaml.write_text("headings: []\n", encoding="utf-8")
            ui_strings_yaml = cfg_dir / "ui_strings.yaml"
            ui_strings_yaml.write_text(
                "kn:\n  unscheduled_recording_title: ಧ್ವನಿಮುದ್ರಿತ ಕಾರ್ಯಕ್ರಮ\n"
                "en:\n  unscheduled_recording_title: Recorded Broadcast\n",
                encoding="utf-8",
            )

            res = extract_schedules(
                transcripts_dir=transcripts,
                archive_dir=archive,
                output_web_dir=web_dir,
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                readonly_legacy_prefix=root / "legacy_ro",
                apply=True,
            )
            self.assertEqual(set(res.stations_written), {"FM_Amrutvarshini", "AIR_Mysuru"})

            amrut_payload = json.loads((web_dir / "data" / "FM_Amrutvarshini.json").read_text(encoding="utf-8"))
            self.assertEqual(amrut_payload["regular_programs"], [])
            amrut_slots = amrut_payload["days"]["2026-12-28"]["slots"]
            self.assertEqual([(s["time"], s["end_time"]) for s in amrut_slots], [("06:00", "06:45"), ("07:00", "08:00")])
            self.assertTrue(all(s["unscheduled"] for s in amrut_slots))
            self.assertEqual(len(amrut_slots[0]["archive_files"]), 3)
            self.assertEqual(len(amrut_slots[1]["archive_files"]), 1)

            mys_payload = json.loads((web_dir / "data" / "AIR_Mysuru.json").read_text(encoding="utf-8"))
            mys_slots = mys_payload["days"]["2026-12-28"]["slots"]
            self.assertEqual(
                [(s["time"], bool(s.get("unscheduled"))) for s in mys_slots],
                [("06:00", False), ("14:00", True), ("15:00", True)],
            )
            self.assertEqual(mys_slots[1]["end_time"], "14:30")
            self.assertEqual(len(mys_slots[1]["archive_files"]), 2)
            self.assertEqual(mys_slots[2]["end_time"], "15:15")

    def test_extract_syndicated_audio_fallback_and_subheading_enrichment(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts"
            archive = root / "archive"
            web_dir = root / "web"
            cfg_dir = root / "config"
            cfg_dir.mkdir(parents=True)

            # Mysuru has Vanitha Vihara at 12:05 with NO local audio and NO subheading
            mys_tx = transcripts / "AIR_Mysuru"
            mys_tx.mkdir(parents=True)
            (mys_tx / "281226_combined_clean_kannada.txt").write_text("1205 ವನಿತಾ ವಿಹಾರ\n", encoding="utf-8")
            (mys_tx / "281226_combined_english.txt").write_text("1205 Vanitha Vihara\n", encoding="utf-8")

            # Dharwad has Vanita Vihara at 12:05 WITH local audio AND a rich subheading
            dwr_tx = transcripts / "AIR_Dharwad"
            dwr_tx.mkdir(parents=True)
            (dwr_tx / "281226_combined_clean_kannada.txt").write_text("1205 ವನಿತಾ ವಿಹಾರ: ಆರೋಗ್ಯಕರ ಆಹಾರ\n", encoding="utf-8")
            (dwr_tx / "281226_combined_english.txt").write_text("1205 Vanita Vihara: Healthy Nutrition\n", encoding="utf-8")
            dwr_day = archive / "Week53" / "281226_Monday" / "AIR_Dharwad"
            dwr_day.mkdir(parents=True)
            (dwr_day / "1200_281226_60m.m4a").write_bytes(b"audio")

            stations_yaml = cfg_dir / "stations.yaml"
            stations_yaml.write_text(
                "stations:\n"
                "  AIR_Mysuru:\n    display_name: Mysuru\n    name_kn: ಮೈಸೂರು\n"
                "  AIR_Dharwad:\n    display_name: Dharwad\n    name_kn: ಧಾರವಾಡ\n",
                encoding="utf-8",
            )
            headings_yaml = cfg_dir / "program_headings.yaml"
            headings_yaml.write_text("headings: []\n", encoding="utf-8")
            (cfg_dir / "syndicated_programs.yaml").write_text(
                "default_preferred_stations: [AIR_Mysuru, AIR_Dharwad]\n"
                "programs:\n"
                "  vanita_vihara:\n"
                "    title: { kn: 'ವನಿತಾ ವಿಹಾರ', en: 'Vanita Vihara' }\n"
                "    aliases_en: ['Vanitha Vihara']\n",
                encoding="utf-8",
            )
            reg_dir = cfg_dir / "regular_programs"
            reg_dir.mkdir()
            (reg_dir / "AIR_Mysuru.yaml").write_text(
                "station_id: AIR_Mysuru\nprograms:\n"
                "  - time: '12:05-12:35'\n    title: { kn: 'ವನಿತಾ ವಿಹಾರ', en: 'Vanitha Vihara' }\n",
                encoding="utf-8",
            )
            (reg_dir / "AIR_Dharwad.yaml").write_text(
                "station_id: AIR_Dharwad\nprograms:\n"
                "  - time: '12:05-12:35'\n    title: { kn: 'ವನಿತಾ ವಿಹಾರ', en: 'Vanita Vihara' }\n",
                encoding="utf-8",
            )

            extract_schedules(
                transcripts_dir=transcripts,
                archive_dir=archive,
                output_web_dir=web_dir,
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                regular_programs_dir=reg_dir,
                readonly_legacy_prefix=root / "legacy_ro",
                apply=True,
            )

            mys_payload = json.loads((web_dir / "data" / "AIR_Mysuru.json").read_text(encoding="utf-8"))
            mys_slot = mys_payload["days"]["2026-12-28"]["slots"][0]
            self.assertEqual(mys_slot["syndicated_id"], "vanita_vihara")
            self.assertEqual(mys_slot["fallback_station"], "AIR_Dharwad")
            self.assertTrue(mys_slot["archived"])
            self.assertEqual(mys_slot["archive_files"], ["Week53/281226_Monday/AIR_Dharwad/1200_281226_60m.m4a"])
            self.assertIn("ಆರೋಗ್ಯಕರ ಆಹಾರ", mys_slot["subheading"]["kn"])
            self.assertIn("Healthy Nutrition", mys_slot["subheading"]["en"])


if __name__ == "__main__":
    unittest.main()
