"""Unit tests for declarative bulletin audit, 0-WAV recombine, pull delete guard, and watcher reconciliation."""

from __future__ import annotations

from datetime import date, datetime
import json
from pathlib import Path
import tempfile
import unittest

from app.modules.pipeline import (
    BulletinEventCoordinator,
    BulletinWindow,
    PipelineConfig,
    PipelineService,
    audit_bulletins,
)
from app.modules.pipeline.colab import build_colab_batches, build_remote_batch_exec_code


class _StaticConfigProvider:
    def __init__(self, cfg: PipelineConfig) -> None:
        self._cfg = cfg

    def get_config(self) -> PipelineConfig:
        return self._cfg


class _RecordingTransfer:
    def __init__(self, remote_today: date, files_by_day: dict[str, list[str]]) -> None:
        self._remote_today = remote_today
        self._files_by_day = files_by_day
        self.sync_calls: list[tuple[str, list[str], bool]] = []
        self.pruned_days: list[str] = []

    def get_remote_today(self, config: PipelineConfig) -> date:
        _ = config
        return self._remote_today

    def list_remote_date_dirs(self, config: PipelineConfig) -> list[str]:
        _ = config
        return sorted(self._files_by_day.keys())

    def list_eligible_remote_files(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        min_age_minutes: int | None,
        stations: list[str],
    ) -> list[str]:
        _ = (config, min_age_minutes, stations)
        return list(self._files_by_day.get(remote_day_dir, []))

    def sync_day(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        local_day_dir: Path,
        rel_files: list[str] | None,
        apply: bool,
        keep_remote: bool,
        skip_existing: bool,
    ) -> list[Path]:
        _ = (config, apply, skip_existing)
        batch = list(rel_files or [])
        self.sync_calls.append((remote_day_dir, batch, keep_remote))
        out: list[Path] = []
        for rel in batch:
            dst = local_day_dir / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(b"audio")
            out.append(dst)
        return out

    def prune_empty_remote_day(self, config: PipelineConfig, *, remote_day_dir: str) -> bool:
        _ = config
        self.pruned_days.append(remote_day_dir)
        return True

    def sync_transcripts(
        self,
        config: PipelineConfig,
        *,
        local_transcripts_dir: Path,
        stations: list[str],
        apply: bool,
    ) -> list[Path]:
        _ = (config, local_transcripts_dir, stations, apply)
        return []


class _FakeTranscoder:
    def __init__(self) -> None:
        self.converted: list[tuple[Path, Path]] = []

    def convert_to_wav(
        self,
        src: Path,
        dst: Path,
        *,
        sample_rate: int,
        channels: int,
        start_sec: int | None = None,
        duration_sec: int | None = None,
    ) -> bool:
        _ = (sample_rate, channels, start_sec, duration_sec)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"RIFF")
        self.converted.append((src, dst))
        return True


class _RecordingColabRunner:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def batch_limit(self) -> int:
        return 30

    def run_colab(self, **kwargs: object) -> dict[str, object]:
        self.calls.append(dict(kwargs))
        return {"status": "completed", "batches_completed": 1}


def _mysuru_cfg(pending_dir: Path) -> PipelineConfig:
    return PipelineConfig(
        bulletin_windows={
            "AIR_Mysuru": (
                BulletinWindow.parse("06:00-06:05", includes_next_day=False),  # type: ignore[arg-type]
                BulletinWindow.parse("18:00-18:05", includes_next_day=True),  # type: ignore[arg-type]
                BulletinWindow.parse("23:00-23:05", includes_next_day=True),  # type: ignore[arg-type]
            ),
        },
        pending_wavs_dir=pending_dir,
        remote_pending_wavs_dir=str(pending_dir),
        watcher_reconcile_grace_min=60,
        watcher_reconcile_max_retries=2,
    )


class BulletinAuditTests(unittest.TestCase):
    def test_audit_detects_missing_2300_raw_and_stale_29dec_combined(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts"
            archive = root / "fm_archive"
            st_dir = transcripts / "AIR_Mysuru"
            st_dir.mkdir(parents=True)

            # Raw transcripts: Dec 28 18:00 and Dec 29 06:00 exist; Dec 28 23:00 is missing (audio exists).
            (st_dir / "281226_1800_281226_16k_vaani_medium_kannada.txt").write_text("0610 ಗೀತಾರಾಧನ", encoding="utf-8")
            (st_dir / "291226_0600_291226_16k_vaani_medium_kannada.txt").write_text("0610 ಗೀತಾರಾಧನ", encoding="utf-8")
            for suf in ("_combined_kannada.txt", "_combined_clean_kannada.txt", "_combined_english.txt", "_combined_romanized.txt"):
                (st_dir / f"291226{suf}").write_text("0610", encoding="utf-8")
            (st_dir / ".combined_manifest.json").write_text(
                json.dumps({"291226_combined_kannada.txt": ["291226_0600_291226_16k_vaani_medium_kannada.txt"]}),
                encoding="utf-8",
            )

            audio_2300 = archive / "Week53" / "281226_Monday" / "AIR_Mysuru" / "2300_281226.m4a"
            audio_2300.parent.mkdir(parents=True)
            audio_2300.write_bytes(b"m4a")

            cfg = _mysuru_cfg(root / "pending")
            report = audit_bulletins(
                cfg,
                transcripts_dir=transcripts,
                archive_dir=archive,
                target_dates=[date(2026, 12, 29)],
                now_local=datetime(2026, 12, 29, 12, 0),
            )

            self.assertTrue(report.has_gaps)
            self.assertEqual(len(report.missing_raw), 1)
            self.assertEqual(report.missing_raw[0].ddmmyy, "281226")
            self.assertEqual(report.missing_raw[0].window_label, "23:00-23:05")
            self.assertEqual(report.missing_raw[0].audio_path, audio_2300)

            self.assertEqual(len(report.stale_combined), 1)
            self.assertEqual(report.stale_combined[0].ddmmyy, "291226")
            self.assertEqual(
                report.stale_combined[0].missing_sources,
                ("281226_1800_281226_16k_vaani_medium_kannada.txt",),
            )

    def test_audit_reports_clean_when_all_3_bulletins_present_and_combined(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts"
            st_dir = transcripts / "AIR_Mysuru"
            st_dir.mkdir(parents=True)

            raws = [
                "281226_1800_281226_16k_vaani_medium_kannada.txt",
                "281226_2300_281226_16k_vaani_medium_kannada.txt",
                "291226_0600_291226_16k_vaani_medium_kannada.txt",
            ]
            for name in raws:
                (st_dir / name).write_text("0610 ಗೀತಾರಾಧನ", encoding="utf-8")
            for suf in ("_combined_kannada.txt", "_combined_clean_kannada.txt", "_combined_english.txt", "_combined_romanized.txt"):
                (st_dir / f"291226{suf}").write_text("0610", encoding="utf-8")
            (st_dir / ".combined_manifest.json").write_text(
                json.dumps({"291226_combined_kannada.txt": raws}),
                encoding="utf-8",
            )

            cfg = _mysuru_cfg(root / "pending")
            report = audit_bulletins(
                cfg,
                transcripts_dir=transcripts,
                target_dates=[date(2026, 12, 29)],
                now_local=datetime(2026, 12, 29, 12, 0),
            )
            self.assertFalse(report.has_gaps)
            self.assertEqual(report.station_days[0].expected_count, 3)
            self.assertEqual(report.station_days[0].present_raw_count, 3)

    def test_zero_wav_recombine_batch_and_remote_script(self) -> None:
        batches = build_colab_batches([], recombine_day_keys=[("AIR_Mysuru", "291226")])
        self.assertEqual(len(batches), 1)
        self.assertEqual(batches[0].day_keys, (("AIR_Mysuru", "291226"),))
        self.assertEqual(batches[0].wav_items, ())

        code = build_remote_batch_exec_code(1, ["291226"], wav_bundle_count=0)
        self.assertIn('"/content/batch_1_meta.tar.gz"', code)
        self.assertNotIn("batch_1_wav_", code)
        self.assertIn('"--file-group-size"', code)
        self.assertIn('"1"', code)
        self.assertLess(code.index('with tarfile.open(results_tar, "w:gz")'), code.index("if rc != 0:"))

    def test_pull_preserves_untranscribed_remote_bulletin_chunks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts"
            (transcripts / "AIR_Mysuru").mkdir(parents=True)
            # Only 06:00 has a raw transcript; 23:00 is NOT transcribed yet.
            (transcripts / "AIR_Mysuru" / "281226_0600_281226_16k_vaani_medium_kannada.txt").write_text(
                "0610", encoding="utf-8"
            )

            transfer = _RecordingTransfer(
                remote_today=date(2026, 12, 29),
                files_by_day={
                    "281226": [
                        "AIR_Mysuru/0600_281226.m4a",
                        "AIR_Mysuru/1000_281226.m4a",
                        "AIR_Mysuru/2300_281226.m4a",
                    ]
                },
            )
            service = PipelineService(
                config_provider=_StaticConfigProvider(_mysuru_cfg(root / "pending")),
                transfer=transfer,
                transcoder=_FakeTranscoder(),
                colab_runner=_RecordingColabRunner(),
                archive_dir=root / "fm_archive",
                transcripts_dir=transcripts,
                web_dir=root / "web",
                station_config_path=root / "stations.yaml",
                program_headings_path=root / "headings.yaml",
            )

            service.run_pull(
                date_mode="last_days",
                last_days=1,
                apply=True,
                keep_remote=False,
                local_today=date(2026, 12, 29),
            )

            # 2300_281226.m4a must be copied with keep_remote=True; 0600 & 1000 with keep_remote=False.
            self.assertEqual(len(transfer.sync_calls), 2)
            self.assertEqual(transfer.sync_calls[0], ("281226", ["AIR_Mysuru/2300_281226.m4a"], True))
            self.assertEqual(
                transfer.sync_calls[1],
                ("281226", ["AIR_Mysuru/0600_281226.m4a", "AIR_Mysuru/1000_281226.m4a"], False),
            )
            self.assertEqual(transfer.pruned_days, [])

    def test_watcher_reconcile_slices_missing_raw_and_queues_zero_wav_recombine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            transcripts = root / "transcripts"
            archive = root / "fm_archive"
            st_dir = transcripts / "AIR_Mysuru"
            st_dir.mkdir(parents=True)

            # Dec 28 18:00 + Dec 29 06:00 raw exist; Dec 28 combined is up to date for 18:00,
            # Dec 29 combined omitted 281226_1800, and Dec 28 23:00 raw is missing while its audio exists.
            (st_dir / "281226_1800_281226_16k_vaani_medium_kannada.txt").write_text("0610", encoding="utf-8")
            (st_dir / "291226_0600_291226_16k_vaani_medium_kannada.txt").write_text("0610", encoding="utf-8")
            for dd in ("281226", "291226"):
                for suf in (
                    "_combined_kannada.txt",
                    "_combined_clean_kannada.txt",
                    "_combined_english.txt",
                    "_combined_romanized.txt",
                ):
                    (st_dir / f"{dd}{suf}").write_text("0610", encoding="utf-8")
            (st_dir / ".combined_manifest.json").write_text(
                json.dumps(
                    {
                        "281226_combined_kannada.txt": ["281226_1800_281226_16k_vaani_medium_kannada.txt"],
                        "291226_combined_kannada.txt": ["291226_0600_291226_16k_vaani_medium_kannada.txt"],
                    }
                ),
                encoding="utf-8",
            )
            audio_2300 = archive / "Week53" / "281226_Monday" / "AIR_Mysuru" / "2300_281226.m4a"
            audio_2300.parent.mkdir(parents=True)
            audio_2300.write_bytes(b"m4a")

            transcoder = _FakeTranscoder()
            colab_runner = _RecordingColabRunner()
            service = PipelineService(
                config_provider=_StaticConfigProvider(_mysuru_cfg(root / "pending")),
                transfer=_RecordingTransfer(date(2026, 12, 29), {}),
                transcoder=transcoder,
                colab_runner=colab_runner,
                archive_dir=archive,
                transcripts_dir=transcripts,
                web_dir=root / "web",
                station_config_path=root / "stations.yaml",
                program_headings_path=root / "headings.yaml",
            )
            coord = BulletinEventCoordinator(
                service,
                apply=True,
                reconcile_interval_sec=0,
                reconcile_max_retries=2,
            )
            try:
                queued = coord.reconcile_recent_bulletins(now_local=datetime(2026, 12, 29, 12, 0))
                self.assertEqual(queued, 2)
                self.assertEqual(len(transcoder.converted), 1)
                self.assertEqual(transcoder.converted[0][0], audio_2300)

                # Manually trigger drain to verify recombine_day_keys is passed to Colab runner.
                coord._drain_colab_queue()
                self.assertEqual(len(colab_runner.calls), 1)
                self.assertEqual(colab_runner.calls[0].get("recombine_day_keys"), [("AIR_Mysuru", "291226")])
            finally:
                coord.stop()


if __name__ == "__main__":
    unittest.main()
