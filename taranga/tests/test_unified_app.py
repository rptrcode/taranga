"""Tests for the unified FM Radio Suite CLI (organize, convert-wav, extract-schedule, pipeline)."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from taranga.audio import require_ffmpeg_tools
from taranga.cli import main as cli_main
from taranga.config import load_app_config


def _make_sine_mp3(path: Path, duration_sec: float = 2.0) -> None:
    ffmpeg_bin, _ = require_ffmpeg_tools()
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration_sec}",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(path),
        ],
        check=True,
    )


def _probe_audio_stream(path: Path) -> tuple[int, int]:
    _, ffprobe_bin = require_ffmpeg_tools()
    proc = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=sample_rate,channels",
            "-of",
            "csv=p=0",
            str(path),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    sr_str, ch_str = proc.stdout.strip().split(",")
    return int(sr_str), int(ch_str)


def _minimal_extractor_config() -> dict:
    return {
        "input_dir": "transcripts",
        "output_json": "out/radio_schedule.json",
        "output_web_dir": "out/web_data",
        "stations": {
            "AIR_Mysuru": {"name": "AIR Mysuru", "frequency": "100.6", "city": "Mysuru"}
        },
        "min_program_chars": 4,
        "context_window_chars": 35,
        "hour_tokens": {"ಏಳು": 7, "ಎಂಟು": 8, "7": 7, "8": 8},
        "minute_tokens": {"ಮೂವತ್ತು": 30, "30": 30},
        "special_time_phrases": {},
        "hour_patterns": ["ಏಳು", "ಎಂಟು", "7", "8"],
        "minute_patterns": ["ಮೂವತ್ತು", "30"],
        "period_keywords": {
            "tomorrow": ["ನಾಳೆ"],
            "morning": ["ಬೆಳಗ್ಗೆ"],
            "afternoon": ["ಮಧ್ಯಾಹ್ನ"],
            "evening": ["ಸಂಜೆ"],
            "night": ["ರಾತ್ರಿ"],
        },
    }


class UnifiedAppTests(unittest.TestCase):
    def test_unified_config_loading(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "organizer": {
                            "archive_dir": "archive",
                            "output_dir": "organized",
                            "schedule_path": "sched.json",
                            "tolerance_sec": 3.5,
                        },
                        "wav_converter": {
                            "input_dir": "organized",
                            "output_dir": "wavs",
                            "sample_rate": 16000,
                            "channels": 1,
                            "recursive": True,
                        },
                        "schedule_extractor": _minimal_extractor_config(),
                    }
                ),
                encoding="utf-8",
            )

            app_cfg = load_app_config(cfg_path)
            self.assertEqual(app_cfg.organizer.archive_dir, (root / "archive").resolve())
            self.assertEqual(app_cfg.organizer.output_dir, (root / "organized").resolve())
            self.assertEqual(app_cfg.organizer.tolerance_sec, 3.5)
            self.assertEqual(app_cfg.wav_converter.input_dir, (root / "organized").resolve())
            self.assertEqual(app_cfg.wav_converter.output_dir, (root / "wavs").resolve())
            self.assertTrue(app_cfg.wav_converter.recursive)
            self.assertEqual(
                app_cfg.schedule_extractor["output_json"],
                str((root / "out" / "radio_schedule.json").resolve()),
            )

    def test_convert_wav_subcommand_recursive_and_skip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mp3_dir = root / "mp3s"
            wav_dir = root / "wavs"
            _make_sine_mp3(mp3_dir / "AIR_Mysuru" / "Morning_151126_0700.mp3", duration_sec=1.5)

            rc = cli_main(
                [
                    "convert-wav",
                    str(mp3_dir),
                    "-o",
                    str(wav_dir),
                    "--recursive",
                ]
            )
            self.assertEqual(rc, 0)

            expected_wav = wav_dir / "AIR_Mysuru" / "Morning_151126_0700_16k.wav"
            self.assertTrue(expected_wav.exists())
            sr, ch = _probe_audio_stream(expected_wav)
            self.assertEqual((sr, ch), (16000, 1))

            # Second run should skip existing file cleanly
            rc2 = cli_main(
                [
                    "convert-wav",
                    str(mp3_dir),
                    "-o",
                    str(wav_dir),
                    "--recursive",
                ]
            )
            self.assertEqual(rc2, 0)

    def test_convert_wav_defaults_to_wav_subdir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mp3_dir = root / "mp3s"
            _make_sine_mp3(mp3_dir / "clip.mp3", duration_sec=1.0)

            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps({"wav_converter": {"output_dir": str(root / "other_wav")}}),
                encoding="utf-8",
            )

            # Passing input_dir without -o defaults to <input_dir>/wav even when config sets output_dir
            rc = cli_main(["convert-wav", "--config", str(cfg_path), str(mp3_dir)])
            self.assertEqual(rc, 0)
            self.assertTrue((mp3_dir / "wav" / "clip_16k.wav").is_file())
            self.assertFalse((root / "other_wav").exists())

    def test_extract_schedule_single_and_multi_station(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps({"schedule_extractor": _minimal_extractor_config()}),
                encoding="utf-8",
            )

            # Single file mode (explicit raw .txt path works via allow_raw_single)
            txt_file = root / "151126_060000_mysuru.txt"
            txt_file.write_text(
                "ಬೆಳಗ್ಗೆ ಏಳು ಗಂಟೆ ಮೂವತ್ತು ನಿಮಿಷಕ್ಕೆ ಭಕ್ತಿ ಗೀತೆಗಳು ಎಂಟು ಗಂಟೆಗೆ ವಾರ್ತೆಗಳು",
                encoding="utf-8",
            )
            rc = cli_main(
                [
                    "extract-schedule",
                    "--config",
                    str(cfg_path),
                    "-i",
                    str(txt_file),
                ]
            )
            self.assertEqual(rc, 0)
            out_json = root / "out" / "radio_schedule.json"
            self.assertTrue(out_json.exists())
            self.assertFalse((root / "out" / "radio_schedule.csv").exists())
            payload = json.loads(out_json.read_text(encoding="utf-8"))
            self.assertEqual(payload["total_slots"], 2)
            slots = payload["days"]["2026-11-15"]["slots"]
            self.assertEqual([s["time"] for s in slots], ["07:30", "08:00"])

            # Multi-station directory mode (including recursive nested .txt and _combined_ files)
            multi_dir = root / "transcripts" / "AIR_Mysuru"
            (multi_dir / "nested").mkdir(parents=True)
            (multi_dir / "161126_0600_mysuru_clean_kannada.txt").write_text(
                "ಬೆಳಗ್ಗೆ ಏಳು ಗಂಟೆಗೆ ಸುಪ್ರಭಾತ ಎಂಟು ಗಂಟೆಗೆ ವಾರ್ತೆಗಳು",
                encoding="utf-8",
            )
            (multi_dir / "nested" / "171126_0600_mysuru_clean_kannada.txt").write_text(
                "ಬೆಳಗ್ಗೆ ಎಂಟು ಗಂಟೆಗೆ ಜನಪದ ಗೀತೆ",
                encoding="utf-8",
            )
            # Daily-merged DDMMYY_combined_clean_kannada.txt without HHMM must parse date cleanly
            (multi_dir / "191126_combined_clean_kannada.txt").write_text(
                "0730 ಭಕ್ತಿ ಗೀತೆಗಳು 0800 ವಾರ್ತೆಗಳು",
                encoding="utf-8",
            )
            # _wav/ inside transcripts root must be ignored by extract-schedule
            ignored_wav_dir = root / "transcripts" / "_wav" / "AIR_Mysuru"
            ignored_wav_dir.mkdir(parents=True)
            (ignored_wav_dir / "181126_0600_mysuru_clean_kannada.txt").write_text(
                "ಬೆಳಗ್ಗೆ ಎಂಟು ಗಂಟೆಗೆ ignored",
                encoding="utf-8",
            )
            rc_multi = cli_main(["extract-schedule", "--config", str(cfg_path)])
            self.assertEqual(rc_multi, 0)
            self.assertTrue((root / "out" / "web_data" / "stations.json").exists())
            self.assertTrue((root / "out" / "web_data" / ".extract_cache.json").exists())
            station_json = root / "out" / "web_data" / "AIR_Mysuru.json"
            self.assertTrue(station_json.exists())
            station_payload = json.loads(station_json.read_text(encoding="utf-8"))
            self.assertIn("2026-11-16", station_payload["days"])
            self.assertIn("2026-11-17", station_payload["days"])
            self.assertIn("2026-11-19", station_payload["days"])
            self.assertNotIn("UnknownDate", station_payload["days"])
            self.assertNotIn("2026-11-18", station_payload["days"])

    def test_end_to_end_pipeline(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "fm_archive"
            organized = root / "organized"
            wav_out = root / "wav_out"
            _make_sine_mp3(archive / "151126_Sunday" / "AIR_Mysuru" / "0700_151126.mp3", 10.0)

            sched_path = root / "schedule.json"
            sched_path.write_text(
                json.dumps(
                    {
                        "streams": [
                            {
                                "name": "AIR_Mysuru",
                                "program_schedule": [
                                    {"program_name": "Morning", "program_time": "0700:0710"}
                                ],
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )

            transcript_dir = root / "transcripts"
            transcript_dir.mkdir()
            (transcript_dir / "151126_0600_mysuru_clean_kannada.txt").write_text(
                "ಬೆಳಗ್ಗೆ ಏಳು ಗಂಟೆಗೆ ಭಕ್ತಿ ಗೀತೆಗಳು",
                encoding="utf-8",
            )

            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "organizer": {
                            "archive_dir": "fm_archive",
                            "output_dir": "organized",
                            "schedule_path": "schedule.json",
                        },
                        "wav_converter": {
                            "output_dir": "wav_out",
                            "sample_rate": 16000,
                            "channels": 1,
                            "recursive": True,
                        },
                        "schedule_extractor": {
                            **_minimal_extractor_config(),
                            "input_dir": "transcripts",
                        },
                    }
                ),
                encoding="utf-8",
            )

            rc = cli_main(["pipeline", "--config", str(cfg_path), "--apply"])
            self.assertEqual(rc, 0)

            organized_mp3 = organized / "AIR_Mysuru" / "Morning" / "Morning_151126_0700.mp3"
            converted_wav = wav_out / "AIR_Mysuru" / "Morning" / "Morning_151126_0700_16k.wav"
            extracted_json = root / "out" / "radio_schedule.json"

            self.assertTrue(organized_mp3.exists())
            self.assertTrue(converted_wav.exists())
            self.assertTrue(extracted_json.exists())
            # Default organize/pipeline retains original source MP3 untouched
            self.assertTrue((archive / "151126_Sunday" / "AIR_Mysuru" / "0700_151126.mp3").exists())

    def test_daily_command_dry_run_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "fm_archive"
            day_dir = archive / "011226_Tuesday"
            _make_sine_mp3(day_dir / "AIR_Mysuru" / "0600_011226.mp3", duration_sec=600.0)
            _make_sine_mp3(day_dir / "AIR_Mysuru" / "0745_011226.mp3", duration_sec=900.0)
            _make_sine_mp3(day_dir / "VB_Kannada" / "0600_011226.mp3", duration_sec=600.0)

            mysuru_orig_bytes = (day_dir / "AIR_Mysuru" / "0600_011226.mp3").read_bytes()
            songs_orig_bytes = (day_dir / "AIR_Mysuru" / "0745_011226.mp3").read_bytes()
            vb_orig_bytes = (day_dir / "VB_Kannada" / "0600_011226.mp3").read_bytes()

            sched_file = root / "schedule.json"
            sched_file.write_text(
                json.dumps(
                    {
                        "streams": [
                            {
                                "name": "AIR_Mysuru",
                                "program_schedule": [
                                    {"program_name": "Kannada_Songs", "program_time": "0745:0800"},
                                    {"program_name": "Schedule", "program_time": "0600:0605"},
                                ],
                            },
                            {
                                "name": "VB_Kannada",
                                "program_schedule": [
                                    {"program_name": "Schedule", "program_time": "0604:0610"}
                                ],
                            },
                        ]
                    }
                ),
                encoding="utf-8",
            )

            # Dry-run does not create organized/ or fm_schedules/_wav/
            org_dir = archive / "organized"
            rc_dry = cli_main(
                ["daily", str(day_dir), "--schedule", str(sched_file), "--output", str(org_dir)]
            )
            self.assertEqual(rc_dry, 0)
            self.assertFalse((root / "fm_schedules" / "_wav").exists())

            # --apply extracts ONLY 'Schedule' (not Kannada_Songs), retains originals untouched,
            # converts to WAV, and moves WAVs into ../fm_schedules/_wav/<station>/
            rc_apply = cli_main(
                [
                    "daily",
                    str(day_dir),
                    "--schedule",
                    str(sched_file),
                    "--output",
                    str(org_dir),
                    "--apply",
                ]
            )
            self.assertEqual(rc_apply, 0)
            wav_root = root / "fm_schedules" / "_wav"
            self.assertTrue((wav_root / "AIR_Mysuru" / "Schedule_011226_0600_16k.wav").is_file())
            self.assertTrue((wav_root / "VB_Kannada" / "Schedule_011226_0604_16k.wav").is_file())
            # Kannada_Songs must NOT be extracted
            self.assertFalse((archive / "organized" / "AIR_Mysuru" / "Kannada_Songs").exists())
            # Original source files must remain untouched on disk
            self.assertEqual((day_dir / "AIR_Mysuru" / "0600_011226.mp3").read_bytes(), mysuru_orig_bytes)
            self.assertEqual((day_dir / "AIR_Mysuru" / "0745_011226.mp3").read_bytes(), songs_orig_bytes)
            self.assertEqual((day_dir / "VB_Kannada" / "0600_011226.mp3").read_bytes(), vb_orig_bytes)
            # WAVs were moved (not left behind in organized/*/Schedule/wav/)
            self.assertFalse(
                (archive / "organized" / "AIR_Mysuru" / "Schedule" / "wav" / "Schedule_011226_0600_16k.wav").exists()
            )

    def test_server_start_status_stop(self) -> None:
        import socket
        import urllib.request

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            web_dir = root / "web"
            web_dir.mkdir(parents=True)
            (web_dir / "index.html").write_text("<h1>FM Schedule</h1>", encoding="utf-8")
            archive_dir = root / "fm_archive"
            archive_dir.mkdir(parents=True)

            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.bind(("127.0.0.1", 0))
                free_port = s.getsockname()[1]

            # Ensure clean slate before starting
            cli_main(["server", "stop"])
            try:
                rc_start = cli_main(
                    [
                        "server",
                        "start",
                        "--port",
                        str(free_port),
                        "--web-dir",
                        str(web_dir),
                        "--archive-dir",
                        str(archive_dir),
                    ]
                )
                self.assertEqual(rc_start, 0)
                with urllib.request.urlopen(f"http://127.0.0.1:{free_port}/", timeout=3) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertIn(b"FM Schedule", resp.read())
                self.assertEqual(cli_main(["server", "status"]), 0)
            finally:
                self.assertEqual(cli_main(["server", "stop"]), 0)

    def test_status_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "organizer": {"archive_dir": "fm_archive"},
                        "schedule_extractor": _minimal_extractor_config(),
                    }
                ),
                encoding="utf-8",
            )
            rc = cli_main(["status", "--config", str(cfg_path)])
            self.assertEqual(rc, 0)

    def test_extract_schedule_clean_kannada_priority_and_trilingual_merge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st_dir = root / "transcripts" / "AIR_Dharwad"
            st_dir.mkdir(parents=True)

            # Raw Kannada (must be ignored)
            (st_dir / "Schedule_011226_0650_vaani_kannada.txt").write_text(
                "0835 ಹಳೆಯ ತಪ್ಪು ಪಠ್ಯ",
                encoding="utf-8",
            )
            # Clean Kannada (prioritized)
            (st_dir / "Schedule_011226_0650_vaani_kannada_clean_kannada.txt").write_text(
                "0835 ಕರ್ನಾಟಕಿ ಶಾಸ್ತ್ರೀಯ ಗಾಯನ 0915 ಅರ್ಪಣಾ ಕಾರ್ಯಕ್ರಮ",
                encoding="utf-8",
            )
            # English transcript (merges en into 08:35; unmatched drifted 11:15 fragment skipped)
            (st_dir / "Schedule_011226_0650_vaani_kannada_english.txt").write_text(
                "0835 Karnataka Classical Music 1115 Unmatched Drifted Fragment",
                encoding="utf-8",
            )
            # Romanized transcript (merges rom into 08:35 and 09:15)
            (st_dir / "Schedule_011226_0650_vaani_kannada_romanized.txt").write_text(
                "0835 Karnataki Shastreeya Gayana 0915 Arpana Karyakrama",
                encoding="utf-8",
            )
            # Standalone English-only file on another day (no Kannada file at all)
            (st_dir / "Schedule_021226_0650_vaani_kannada_english.txt").write_text(
                "0900 Morning News Bulletin",
                encoding="utf-8",
            )

            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps({"schedule_extractor": _minimal_extractor_config()}),
                encoding="utf-8",
            )

            rc = cli_main(["extract-schedule", "--config", str(cfg_path)])
            self.assertEqual(rc, 0)

            out_json = root / "out" / "web_data" / "AIR_Dharwad.json"
            payload = json.loads(out_json.read_text(encoding="utf-8"))

            day1_slots = {s["time"]: s for s in payload["days"]["2026-12-01"]["slots"]}
            # 08:35 has clean Kannada (not raw), English, and Romanized
            self.assertIn("ಕರ್ನಾಟಕಿ", day1_slots["08:35"]["program"]["kn"])
            self.assertNotIn("ಹಳೆಯ", day1_slots["08:35"]["program"]["kn"])
            self.assertIn("Karnataka Classical Music", day1_slots["08:35"]["program"]["en"])
            self.assertIn("Karnataki Shastreeya Gayana", day1_slots["08:35"]["program"]["rom"])
            # 09:15 has Kannada + Romanized (no English)
            self.assertIn("ಅರ್ಪಣಾ", day1_slots["09:15"]["program"]["kn"])
            self.assertEqual(day1_slots["09:15"]["program"]["en"], "")
            self.assertIn("Arpana Karyakrama", day1_slots["09:15"]["program"]["rom"])
            # Unmatched 11:15 fragment in paired English file does not spawn a phantom slot
            self.assertNotIn("11:15", day1_slots)

            # Day 2 has standalone English-only slot
            day2_slots = {s["time"]: s for s in payload["days"]["2026-12-02"]["slots"]}
            self.assertEqual(day2_slots["09:00"]["program"]["kn"], "")
            self.assertIn("Morning News Bulletin", day2_slots["09:00"]["program"]["en"])

    def test_extract_schedule_incremental_cache_and_invalidation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st1 = root / "transcripts" / "AIR_Dharwad"
            st2 = root / "transcripts" / "AIR_Mysuru"
            st1.mkdir(parents=True)
            st2.mkdir(parents=True)

            (st1 / "011226_0650_clean_kannada.txt").write_text(
                "0830 ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ", encoding="utf-8"
            )
            (st2 / "011226_0600_clean_kannada.txt").write_text(
                "0730 ಸೇವಾ ವಾಹಿನಿ", encoding="utf-8"
            )

            cfg_dict = {"schedule_extractor": _minimal_extractor_config()}
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps(cfg_dict), encoding="utf-8")

            # Run 1: populates both station JSONs + .extract_cache.json
            self.assertEqual(cli_main(["extract-schedule", "--config", str(cfg_path)]), 0)
            web_dir = root / "out" / "web_data"
            st1_json = web_dir / "AIR_Dharwad.json"
            st2_json = web_dir / "AIR_Mysuru.json"
            cache_file = web_dir / ".extract_cache.json"
            self.assertTrue(st1_json.is_file())
            self.assertTrue(st2_json.is_file())
            self.assertTrue(cache_file.is_file())

            st1_gen1 = json.loads(st1_json.read_text(encoding="utf-8"))["generated_at"]
            st2_gen1 = json.loads(st2_json.read_text(encoding="utf-8"))["generated_at"]
            st1_mtime1 = st1_json.stat().st_mtime_ns
            st2_mtime1 = st2_json.stat().st_mtime_ns

            # Run 2: nothing changed -> both stations skipped (mtimes untouched)
            self.assertEqual(cli_main(["extract-schedule", "--config", str(cfg_path)]), 0)
            self.assertEqual(st1_json.stat().st_mtime_ns, st1_mtime1)
            self.assertEqual(st2_json.stat().st_mtime_ns, st2_mtime1)

            # Run 3: add 1 new file only to AIR_Mysuru -> AIR_Dharwad skipped, AIR_Mysuru updated
            (st2 / "021226_0600_clean_kannada.txt").write_text(
                "0800 ವಾರ್ತೆಗಳು", encoding="utf-8"
            )
            self.assertEqual(cli_main(["extract-schedule", "--config", str(cfg_path)]), 0)
            self.assertEqual(st1_json.stat().st_mtime_ns, st1_mtime1)
            st2_payload = json.loads(st2_json.read_text(encoding="utf-8"))
            self.assertIn("2026-12-01", st2_payload["days"])
            self.assertIn("2026-12-02", st2_payload["days"])
            stations_idx = json.loads((web_dir / "stations.json").read_text(encoding="utf-8"))
            self.assertEqual([s["id"] for s in stations_idx["stations"]], ["AIR_Dharwad", "AIR_Mysuru"])

            # Run 4: --force rebuilds even when up to date
            self.assertEqual(
                cli_main(["extract-schedule", "--config", str(cfg_path), "--force"]), 0
            )
            self.assertGreaterEqual(st1_json.stat().st_mtime_ns, st1_mtime1)

            # Run 5: changing parser config invalidates cache config_hash
            prev_hash = json.loads(cache_file.read_text(encoding="utf-8"))["config_hash"]
            cfg_dict["schedule_extractor"]["min_program_chars"] = 5
            cfg_path.write_text(json.dumps(cfg_dict), encoding="utf-8")
            self.assertEqual(cli_main(["extract-schedule", "--config", str(cfg_path)]), 0)
            new_hash = json.loads(cache_file.read_text(encoding="utf-8"))["config_hash"]
            self.assertNotEqual(prev_hash, new_hash)
            # Keep variables referenced cleanly
            self.assertTrue(st1_gen1 and st2_gen1)

    def test_organize_adhoc_time_across_all_days(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "fm_archive"
            out_dir = root / "out"
            _make_sine_mp3(archive / "011226_Tuesday" / "AIR_Mysuru" / "1200_011226.mp3", 900.0)
            _make_sine_mp3(archive / "011226_Tuesday" / "AIR_Mysuru" / "1215_011226.mp3", 900.0)
            _make_sine_mp3(archive / "021226_Wednesday" / "AIR_Mysuru" / "1200_021226.mp3", 900.0)
            _make_sine_mp3(archive / "021226_Wednesday" / "AIR_Mysuru" / "1215_021226.mp3", 900.0)
            # Other station must not be touched
            _make_sine_mp3(archive / "011226_Tuesday" / "AIR_Dharwad" / "1200_011226.mp3", 900.0)

            rc = cli_main(
                [
                    "organize",
                    "--archive",
                    str(archive),
                    "--output",
                    str(out_dir),
                    "--station",
                    "AIR_Mysuru",
                    "--time",
                    "1200:1230",
                    "--program",
                    "NoonShow",
                    "--apply",
                ]
            )
            self.assertEqual(rc, 0)
            self.assertTrue((out_dir / "AIR_Mysuru" / "NoonShow" / "NoonShow_011226_1200.mp3").is_file())
            self.assertTrue((out_dir / "AIR_Mysuru" / "NoonShow" / "NoonShow_021226_1200.mp3").is_file())
            self.assertFalse((out_dir / "AIR_Dharwad").exists())
            # Originals retained untouched
            self.assertTrue((archive / "011226_Tuesday" / "AIR_Mysuru" / "1200_011226.mp3").is_file())

    def test_organize_skip_existing_and_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "fm_archive"
            out_dir = root / "out"
            _make_sine_mp3(archive / "011226_Tuesday" / "AIR_Mysuru" / "1200_011226.mp3", 10.0)

            out_file = out_dir / "AIR_Mysuru" / "Clip" / "Clip_011226_1200.mp3"
            out_file.parent.mkdir(parents=True, exist_ok=True)
            out_file.write_bytes(b"existing-sentinel")

            # Default run skips existing output file
            rc_skip = cli_main(
                [
                    "organize",
                    "--archive",
                    str(archive),
                    "--output",
                    str(out_dir),
                    "--station",
                    "AIR_Mysuru",
                    "--time",
                    "1200:1205",
                    "--apply",
                ]
            )
            self.assertEqual(rc_skip, 0)
            self.assertEqual(out_file.read_bytes(), b"existing-sentinel")

            # With --overwrite, replaces the existing file
            rc_over = cli_main(
                [
                    "organize",
                    "--archive",
                    str(archive),
                    "--output",
                    str(out_dir),
                    "--station",
                    "AIR_Mysuru",
                    "--time",
                    "1200:1205",
                    "--overwrite",
                    "--apply",
                ]
            )
            self.assertEqual(rc_over, 0)
            self.assertNotEqual(out_file.read_bytes(), b"existing-sentinel")
            self.assertGreater(out_file.stat().st_size, 1000)

    def test_remote_pull_planning_and_commands(self) -> None:
        from datetime import date
        from unittest.mock import patch

        from taranga.remote_pull import (
            build_remote_prune_command,
            build_rsync_command,
            parse_requested_date,
            plan_remote_pull_days,
            pull_remote_archive,
            summarize_rsync_dry_run_by_dir,
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            local_arc = root / "fm_archive"
            local_arc.mkdir()
            # Existing compact folder for 051226 should be reused instead of creating a duplicate
            (local_arc / "051226").mkdir()

            remote_dirs = ["051226", "061226", "071226", "081226", "organized", "misc"]
            cutoff, eligible, skipped = plan_remote_pull_days(
                remote_dirs,
                "/data/hdd/code/scraper/fm_archive",
                local_arc,
                remote_today=date(2026, 12, 7),
                local_today=date(2026, 12, 7),
                normalize_weekday_dir=True,
            )
            self.assertEqual(cutoff, date(2026, 12, 7))
            self.assertEqual([e.remote_name for e in eligible], ["051226", "061226"])
            self.assertEqual([e.local_name for e in eligible], ["051226", "061226_Sunday"])
            skipped_map = dict(skipped)
            self.assertIn("071226", skipped_map)
            self.assertIn("081226", skipped_map)
            self.assertIn("organized", skipped_map)
            self.assertIn("misc", skipped_map)

            # Explicitly requesting today's date must raise ValueError
            with self.assertRaises(ValueError):
                plan_remote_pull_days(
                    remote_dirs,
                    "/data/hdd/code/scraper/fm_archive",
                    local_arc,
                    remote_today=date(2026, 12, 7),
                    local_today=date(2026, 12, 7),
                    target_dates={parse_requested_date("071226")},
                )

            # Verify rsync dry-run (default directory-level) vs verbose (file-level) + station filter flags
            dry_cmd = build_rsync_command(
                "colorcode-vm",
                "/data/hdd/code/scraper/fm_archive/061226",
                local_arc / "061226_Sunday",
                apply=False,
                delete_remote=True,
                verify_checksum=True,
                stations=("AIR_Mysuru",),
                verbose=False,
            )
            self.assertIn("--dry-run", dry_cmd)
            self.assertIn("--out-format=%i\t%l\t%n", dry_cmd)
            self.assertNotIn("-v", dry_cmd)
            self.assertNotIn("--itemize-changes", dry_cmd)
            self.assertIn("--checksum", dry_cmd)
            self.assertIn("--remove-source-files", dry_cmd)
            self.assertIn("AIR_Mysuru/", dry_cmd)
            self.assertIn("--exclude", dry_cmd)

            verbose_dry_cmd = build_rsync_command(
                "colorcode-vm",
                "/data/hdd/code/scraper/fm_archive/061226",
                local_arc / "061226_Sunday",
                apply=False,
                verbose=True,
            )
            self.assertIn("-v", verbose_dry_cmd)
            self.assertIn("--itemize-changes", verbose_dry_cmd)
            self.assertIn("--stats", verbose_dry_cmd)

            apply_keep_cmd = build_rsync_command(
                "colorcode-vm",
                "/data/hdd/code/scraper/fm_archive/061226",
                local_arc / "061226_Sunday",
                apply=True,
                delete_remote=False,
                verify_checksum=False,
                bwlimit_kbps=5000,
                verbose=False,
            )
            self.assertNotIn("--dry-run", apply_keep_cmd)
            self.assertNotIn("-v", apply_keep_cmd)
            self.assertNotIn("--remove-source-files", apply_keep_cmd)
            self.assertNotIn("--checksum", apply_keep_cmd)
            self.assertIn("--bwlimit=5000", apply_keep_cmd)
            self.assertIn("--info=progress2,stats1", apply_keep_cmd)

            # Verify directory-level dry-run aggregator
            sample_out = (
                "cd+++++++++\t4096\tAIR_Mysuru/\n"
                ">f+++++++++\t1000\tAIR_Mysuru/0600_061226.mp3\n"
                ">f+++++++++\t2500\tAIR_Mysuru/0615_061226.mp3\n"
                ">f+++++++++\t4000\tVB_Kannada/0600_061226.mp3\n"
            )
            rows, t_files, t_bytes = summarize_rsync_dry_run_by_dir(sample_out)
            self.assertEqual(rows, [("AIR_Mysuru/", 2, 3500), ("VB_Kannada/", 1, 4000)])
            self.assertEqual((t_files, t_bytes), (3, 7500))

            prune_cmd = build_remote_prune_command(
                "colorcode-vm", "/data/hdd/code/scraper/fm_archive/061226"
            )
            self.assertIn("-empty -delete", prune_cmd[-1])

            # Verify mocked pull_remote_archive: apply prunes only when rsync succeeds
            calls: list[list[str]] = []

            def _fake_run(cmd, *args, **kwargs):
                calls.append(list(cmd))
                return subprocess.CompletedProcess(cmd, 0, "", "")

            with (
                patch("taranga.remote_pull.require_pull_tools", return_value=("ssh", "rsync")),
                patch(
                    "taranga.remote_pull.inspect_remote_archive",
                    return_value=(date(2026, 12, 7), ["061226", "071226"]),
                ),
                patch("taranga.remote_pull.subprocess.run", side_effect=_fake_run),
            ):
                # Dry-run: runs rsync --dry-run, does NOT prune remote dir
                summary_dry = pull_remote_archive(
                    "colorcode-vm",
                    "/data/hdd/code/scraper/fm_archive",
                    local_arc,
                    apply=False,
                )
                self.assertEqual(summary_dry.transferred, 1)
                self.assertEqual(len(calls), 1)
                self.assertIn("--dry-run", calls[0])
                self.assertFalse((local_arc / "061226_Sunday").exists())

                # Apply: creates local dir, runs rsync, then prunes empty remote dir
                calls.clear()
                summary_apply = pull_remote_archive(
                    "colorcode-vm",
                    "/data/hdd/code/scraper/fm_archive",
                    local_arc,
                    apply=True,
                )
                self.assertEqual(summary_apply.transferred, 1)
                self.assertEqual(summary_apply.failed, 0)
                self.assertTrue((local_arc / "061226_Sunday").is_dir())
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0][0], "rsync")
                self.assertEqual(calls[1][0], "ssh")
                self.assertIn("-empty -delete", calls[1][-1])

            # Verify remote_pull config section parsing
            cfg_path = root / "config.json"
            cfg_path.write_text(
                json.dumps(
                    {
                        "remote_pull": {
                            "ssh_host": "colorcode-vm",
                            "remote_archive_dir": "/data/hdd/code/scraper/fm_archive",
                            "delete_remote": True,
                            "normalize_weekday_dir": False,
                            "bwlimit_kbps": 2500,
                        }
                    }
                ),
                encoding="utf-8",
            )
            loaded = load_app_config(cfg_path)
            self.assertEqual(loaded.remote_pull.ssh_host, "colorcode-vm")
            self.assertEqual(
                loaded.remote_pull.remote_archive_dir, "/data/hdd/code/scraper/fm_archive"
            )
            self.assertFalse(loaded.remote_pull.normalize_weekday_dir)
            self.assertEqual(loaded.remote_pull.bwlimit_kbps, 2500)


if __name__ == "__main__":
    unittest.main()
