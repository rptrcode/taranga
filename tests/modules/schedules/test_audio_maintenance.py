"""Unit & real-ffmpeg integration tests for #44 cleanup, Option A 1-hour combine, and #47 ID3/MP4 tagging."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from app.modules.pipeline.extractor.archive_matcher import attach_archive_coverage
from app.modules.pipeline.models import parse_chunk_duration_minutes
from app.modules.schedules.audio_maintenance import (
    AudioMaintenanceConfig,
    FfmpegAudioBackend,
    cleanup_bad_audio_files,
    combine_hourly_chunks,
    find_contiguous_hour_runs,
    tag_archive_files,
)


def _generate_tone_file(path: Path, *, duration_sec: float = 1.0, silent: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    src = f"anullsrc=r=16000:cl=mono" if silent else f"sine=frequency=440:sample_rate=16000"
    codec = "libmp3lame" if path.suffix.lower() == ".mp3" else "aac"
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        src,
        "-t",
        str(duration_sec),
        "-c:a",
        codec,
        str(path),
    ]
    subprocess.run(cmd, check=True, capture_output=True)


class TestOptionAContiguousLogic(unittest.TestCase):
    def test_contiguous_runs_handle_full_hour_tail_missing_and_non_contiguous_gaps(self) -> None:
        # Full hour: 1000, 1015, 1030, 1045 -> single 60m run
        full = [
            (Path("1000_251226.m4a"), 600, "251226", 15, ".m4a"),
            (Path("1015_251226.m4a"), 615, "251226", 15, ".m4a"),
            (Path("1030_251226.m4a"), 630, "251226", 15, ".m4a"),
            (Path("1045_251226.m4a"), 645, "251226", 15, ".m4a"),
        ]
        runs = find_contiguous_hour_runs(full)
        self.assertEqual(len(runs), 1)
        self.assertEqual([c[1] for c in runs[0]], [600, 615, 630, 645])

        # Tail missing (1045 missing): 1000, 1015, 1030 -> single 45m run starting at 1000
        tail_missing = full[:3]
        runs_tail = find_contiguous_hour_runs(tail_missing)
        self.assertEqual(len(runs_tail), 1)
        self.assertEqual([c[1] for c in runs_tail[0]], [600, 615, 630])

        # Non-contiguous gap (1000 and 1030 missing; only 1015 and 1045 present) -> NO merge!
        gapped = [full[1], full[3]]
        self.assertEqual(find_contiguous_hour_runs(gapped), [])

    def test_archive_matcher_uses_combined_duration_suffix(self) -> None:
        self.assertEqual(parse_chunk_duration_minutes("1000_251226_60m.m4a"), 60)
        self.assertEqual(parse_chunk_duration_minutes("1000_251226_45m.mp3"), 45)
        self.assertEqual(parse_chunk_duration_minutes("1000_251226.m4a"), 15)

        slots = [
            {"time": "10:00", "program": {"kn": "ಶೋ 1"}},
            {"time": "10:30", "program": {"kn": "ಶೋ 2"}},
        ]
        recs = [(600, "Week52/251226_Thursday/AIR_Mysuru/1000_251226_60m.m4a")]
        attach_archive_coverage(slots, recs, chunk_duration_min=15)
        self.assertEqual(slots[0]["archive_coverage"], "full")
        self.assertEqual(slots[1]["archive_coverage"], "full")
        self.assertEqual(slots[1]["archive_files"], [recs[0][1]])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg/ffprobe required")
class TestFfmpegAudioMaintenance(unittest.TestCase):
    def test_cleanup_combine_and_tag_round_trip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive_dir = Path(tmp) / "fm_archive"
            station_dir = archive_dir / "Week52" / "251226_Thursday" / "AIR_Mysuru"
            station_dir.mkdir(parents=True)

            # Create bad files: 0-byte, corrupt text, and silent audio
            zero_file = station_dir / "0600_251226.m4a"
            zero_file.write_bytes(b"")
            corrupt_file = station_dir / "0615_251226.m4a"
            corrupt_file.write_text("not-audio-bytes", encoding="utf-8")
            silent_file = station_dir / "0630_251226.m4a"
            _generate_tone_file(silent_file, duration_sec=2.0, silent=True)

            # Create 2 valid contiguous chunks in 10:00 hour (1000 + 1015)
            good_1000 = station_dir / "1000_251226.m4a"
            good_1015 = station_dir / "1015_251226.m4a"
            _generate_tone_file(good_1000, duration_sec=2.0, silent=False)
            _generate_tone_file(good_1015, duration_sec=2.0, silent=False)

            cfg = AudioMaintenanceConfig(
                bad_file_action="delete",
                min_duration_seconds=1.0,
                check_silence=True,
                silence_db_threshold=-60.0,
                cleanup_skip_today=True,
                combine_only_past_days=True,
            )
            backend = FfmpegAudioBackend(cfg)

            # 1. Cleanup deletes zero, corrupt, and silent files; keeps valid 1000 & 1015
            clean_res = cleanup_bad_audio_files(
                archive_dir,
                cfg=cfg,
                backend=backend,
                dry_run=False,
                today_ist="2026-12-26",
            )
            self.assertEqual(clean_res["bad_count"], 3)
            self.assertFalse(zero_file.exists())
            self.assertFalse(corrupt_file.exists())
            self.assertFalse(silent_file.exists())
            self.assertTrue(good_1000.is_file())
            self.assertTrue(good_1015.is_file())

            # 2. Combine merges 1000 + 1015 -> 1000_251226_30m.m4a and removes source chunks
            comb_res = combine_hourly_chunks(
                archive_dir,
                cfg=cfg,
                backend=backend,
                dry_run=False,
                today_ist="2026-12-26",
            )
            self.assertEqual(comb_res["combined_count"], 1)
            merged = station_dir / "1000_251226_30m.m4a"
            self.assertTrue(merged.is_file())
            self.assertFalse(good_1000.exists())
            self.assertFalse(good_1015.exists())

            # 3. Tag embeds Kannada station + program metadata and verifies via ffprobe
            rel_merged = merged.relative_to(archive_dir).as_posix()
            sched_payload = {
                "days": {
                    "2026-12-25": {
                        "slots": [
                            {
                                "time": "10:00",
                                "program": {"kn": "ಸಂಗೀತ ಸುಧಾ", "en": "Sangeetha Sudha"},
                                "archive_files": [rel_merged],
                            }
                        ]
                    }
                }
            }
            tag_res = tag_archive_files(
                archive_dir,
                schedules_loader=lambda _st: sched_payload,
                station_labels={"AIR_Mysuru": "ಮೈಸೂರು"},
                cfg=cfg,
                backend=backend,
                dry_run=False,
            )
            self.assertEqual(tag_res["tagged_count"], 1)

            probe = backend.probe(merged)
            self.assertTrue(probe.ok)
            assert probe.tags is not None
            self.assertEqual(probe.tags.get("artist"), "ಮೈಸೂರು")
            self.assertIn("ಸಂಗೀತ ಸುಧಾ", probe.tags.get("title", ""))
            self.assertEqual(probe.tags.get("date"), "2026-12-25")

            # Re-running without force skips the already-tagged file!
            tag_res_2 = tag_archive_files(
                archive_dir,
                schedules_loader=lambda _st: sched_payload,
                station_labels={"AIR_Mysuru": "ಮೈಸೂರು"},
                cfg=cfg,
                backend=backend,
                dry_run=False,
            )
            self.assertEqual(tag_res_2["tagged_count"], 0)
            self.assertEqual(tag_res_2["skipped_count"], 1)


class _CountingBackend:
    """Stub AudioBackendProtocol counting probe and volumedetect invocations."""

    def __init__(self) -> None:
        self.probe_calls = 0
        self.volume_calls = 0

    def probe(self, path: Path):
        from app.modules.schedules.audio_maintenance import AudioProbeResult

        self.probe_calls += 1
        return AudioProbeResult(ok=True, duration_sec=900.0, tags={})

    def detect_mean_volume_db(self, path: Path) -> float | None:
        self.volume_calls += 1
        return -20.0

    def concat_lossless(self, sources: list[Path], target: Path) -> bool:
        return True

    def write_tags_lossless(self, source: Path, dest: Path, tags: dict[str, str]) -> bool:
        return True


class TestAudioMaintenanceCachingAndScoping(unittest.TestCase):
    def test_verified_state_cache_skips_unchanged_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            archive_dir = Path(tmp) / "fm_archive"
            state_path = Path(tmp) / "state" / "audio_maintenance_state.json"
            station_dir = archive_dir / "Week52" / "251226_Thursday" / "AIR_Mysuru"
            station_dir.mkdir(parents=True)
            f1 = station_dir / "1000_251226.m4a"
            f1.write_bytes(b"fake-audio-payload")

            cfg = AudioMaintenanceConfig(check_silence=False, state_path=state_path)
            backend = _CountingBackend()

            res1 = cleanup_bad_audio_files(
                archive_dir,
                cfg=cfg,
                backend=backend,
                dry_run=False,
                today_ist="2026-12-26",
                state_path=state_path,
            )
            self.assertEqual(res1["scanned"], 1)
            self.assertEqual(res1["skipped_cached"], 0)
            self.assertEqual(backend.probe_calls, 1)
            self.assertEqual(backend.volume_calls, 0)
            self.assertTrue(state_path.is_file())

            # Second run with unchanged file must skip probe completely
            res2 = cleanup_bad_audio_files(
                archive_dir,
                cfg=cfg,
                backend=backend,
                dry_run=False,
                today_ist="2026-12-26",
                state_path=state_path,
            )
            self.assertEqual(res2["scanned"], 0)
            self.assertEqual(res2["skipped_cached"], 1)
            self.assertEqual(backend.probe_calls, 1)

            # Force re-check probes again
            res3 = cleanup_bad_audio_files(
                archive_dir,
                cfg=cfg,
                backend=backend,
                dry_run=False,
                today_ist="2026-12-26",
                force=True,
                state_path=state_path,
            )
            self.assertEqual(res3["scanned"], 1)
            self.assertEqual(res3["skipped_cached"], 0)
            self.assertEqual(backend.probe_calls, 2)

            # File modification invalidates cached fingerprint
            f1.write_bytes(b"fake-audio-payload-modified")
            res4 = cleanup_bad_audio_files(
                archive_dir,
                cfg=cfg,
                backend=backend,
                dry_run=False,
                today_ist="2026-12-26",
                state_path=state_path,
            )
            self.assertEqual(res4["scanned"], 1)
            self.assertEqual(backend.probe_calls, 3)

    def test_resolve_maintenance_iso_dates(self) -> None:
        from datetime import date
        from app.modules.pipeline.service import _resolve_maintenance_iso_dates

        today = date(2026, 12, 26)
        self.assertIsNone(_resolve_maintenance_iso_dates(date_mode="all", dates=[], last_days=2, today=today))
        self.assertEqual(
            _resolve_maintenance_iso_dates(date_mode="last_days", dates=[], last_days=2, today=today),
            {"2026-12-25", "2026-12-24"},
        )
        self.assertEqual(
            _resolve_maintenance_iso_dates(date_mode="custom", dates=["251226", "2026-12-24"], last_days=2, today=today),
            {"2026-12-25", "2026-12-24"},
        )


if __name__ == "__main__":
    unittest.main()
