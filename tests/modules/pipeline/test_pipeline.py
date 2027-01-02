"""Unit tests for Step 11 (`app/modules/pipeline/` & `app/pipeline/cli.py`)."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import tempfile
import time
from typing import Any
import unittest

from click.testing import CliRunner
from unittest.mock import patch
import subprocess

from app.core.exceptions import ServiceUnavailableError, ValidationError
from app.modules.pipeline import (
    BulletinEventCoordinator,
    BulletinWindow,
    PipelineConfig,
    PipelineService,
    RsyncSshTransfer,
    YamlPipelineConfigProvider,
    compute_bulletin_slice_bounds,
    overlaps_bulletin_windows,
    parse_chunk_time_minutes,
    parse_date_dir,
)
from app.pipeline.cli import pipeline_cli


class _StubPipelineConfigProvider:
    def __init__(self, pending_dir: Path, readonly_legacy: Path) -> None:
        self._cfg = PipelineConfig(
            today_min_age_min=20,
            bulletin_windows={
                "default": (BulletinWindow.parse("05:50-07:15"),),  # type: ignore[arg-type]
                "AIR_Mysuru": (BulletinWindow.parse("05:50-07:15"),),  # type: ignore[arg-type]
            },
            pending_wavs_dir=pending_dir,
            readonly_legacy_prefix=readonly_legacy,
        )

    def get_config(self) -> PipelineConfig:
        return self._cfg


class _FakeTransfer:
    def __init__(self, *, remote_today: date, remote_dirs: list[str], files_by_day: dict[str, list[str]]) -> None:
        self.remote_today = remote_today
        self.remote_dirs = remote_dirs
        self.files_by_day = files_by_day
        self.sync_calls: list[dict[str, Any]] = []
        self.list_calls: list[dict[str, Any]] = []
        self.pruned: list[str] = []
        self.pending_wav_syncs: list[dict[str, Any]] = []

    def get_remote_today(self, config: PipelineConfig) -> date:
        return self.remote_today

    def list_remote_date_dirs(self, config: PipelineConfig) -> list[str]:
        return list(self.remote_dirs)

    def list_eligible_remote_files(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        min_age_minutes: int | None,
        stations: list[str],
    ) -> list[str]:
        self.list_calls.append({"day": remote_day_dir, "min_age": min_age_minutes, "stations": stations})
        return list(self.files_by_day.get(remote_day_dir, []))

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
        self.sync_calls.append({
            "day": remote_day_dir,
            "apply": apply,
            "keep_remote": keep_remote,
            "skip_existing": skip_existing,
            "rel_files": list(rel_files or []),
        })
        out: list[Path] = []
        for rel in rel_files or []:
            dst = local_day_dir / rel
            if apply:
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(b"fake-audio")
            out.append(dst)
        return out

    def prune_empty_remote_day(self, config: PipelineConfig, *, remote_day_dir: str) -> bool:
        self.pruned.append(remote_day_dir)
        return True

    def sync_transcripts(
        self,
        config: PipelineConfig,
        *,
        local_transcripts_dir: Path,
        stations: list[str],
        apply: bool,
    ) -> list[Path]:
        _ = (config, stations)
        out = local_transcripts_dir / "AIR_Mysuru" / "211226_combined_clean_kannada.txt"
        if apply:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text("0600 ಚಿಂತನ\n", encoding="utf-8")
        return [out]

    def sync_pending_wavs(
        self,
        config: PipelineConfig,
        *,
        local_pending_wavs_dir: Path,
        wav_paths: list[Path] | None = None,
        apply: bool,
    ) -> list[Path]:
        _ = config
        wavs = sorted(wav_paths if wav_paths is not None else local_pending_wavs_dir.rglob("*.wav"))
        self.pending_wav_syncs.append({"paths": wavs, "apply": apply})
        if apply:
            for wav in wavs:
                wav.unlink()
        return wavs


class _FakeTranscoder:
    def __init__(self) -> None:
        self.converted: list[tuple[Path, Path]] = []
        self.slices: list[tuple[int | None, int | None]] = []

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
        _ = (sample_rate, channels)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(b"RIFF-fake-wav")
        self.converted.append((src, dst))
        self.slices.append((start_sec, duration_sec))
        return True


class _FakeColabRunner:
    def __init__(self) -> None:
        self.calls = 0
        self.call_args: list[dict[str, Any]] = []

    def batch_limit(self) -> int:
        return 30

    def run_colab(
        self,
        *,
        pending_wavs_dir: Path,
        transcripts_dir: Path,
        gpu: str | None,
        apply: bool,
        **kwargs: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        self.call_args.append(dict(kwargs))
        has_pending_wavs = any(pending_wavs_dir.rglob("*.wav"))
        return {"status": "ok" if has_pending_wavs else "no_pending_wavs", "gpu": gpu or "T4", "apply": apply}


class PipelineServiceTests(unittest.TestCase):
    def test_colab_drain_cooldown_is_relative_to_session_completion(self) -> None:
        from app.modules.pipeline.watcher import colab_drain_delay_seconds

        self.assertEqual(colab_drain_delay_seconds(10), 600)

    def test_watcher_rotates_one_station_per_drain(self) -> None:
        svc, _transcoder, colab = self._make_service(
            _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        )
        pending = self.root / "bulletin_wavs"
        for station in ("AIR_Mysuru", "AIR_Dharwad"):
            station_dir = pending / station
            station_dir.mkdir(parents=True)
            (station_dir / "211226_0600_16k.wav").write_bytes(b"RIFF")
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            pending_wavs_dir=pending,
            remote_pending_wavs_dir=str(pending),
            readonly_legacy_prefix=self.legacy_dir,
        )
        run_ids = iter((1501, 1502))
        coord = BulletinEventCoordinator(svc, run_id_allocator=lambda: next(run_ids), idle_reaper_interval_sec=0)
        try:
            coord._drain_colab_queue()
            coord._drain_colab_queue()
            self.assertEqual([call["stations"] for call in colab.call_args], [["AIR_Dharwad"], ["AIR_Mysuru"]])
        finally:
            coord.stop()

    def test_watcher_prioritizes_today_wavs_before_older_backlog(self) -> None:
        from app.core.timezone import now_ist

        svc, _transcoder, colab = self._make_service(
            _FakeTransfer(remote_today=date(2027, 1, 2), remote_dirs=[], files_by_day={})
        )
        pending = self.root / "bulletin_wavs"
        station_dir = pending / "AIR_Mysuru"
        station_dir.mkdir(parents=True)
        today_token = now_ist().strftime("%d%m%y")
        older_token = (now_ist().date() - timedelta(days=1)).strftime("%d%m%y")
        (station_dir / f"{older_token}_0600_16k.wav").write_bytes(b"RIFF-old")
        (station_dir / f"{today_token}_0600_16k.wav").write_bytes(b"RIFF-today")
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            pending_wavs_dir=pending,
            remote_pending_wavs_dir=str(pending),
            readonly_legacy_prefix=self.legacy_dir,
        )
        coord = BulletinEventCoordinator(svc, run_id_allocator=lambda: 1599, idle_reaper_interval_sec=0)
        try:
            coord._drain_colab_queue()
            self.assertEqual(colab.call_args[0]["stations"], ["AIR_Mysuru"])
            self.assertEqual(colab.call_args[0]["date_mode"], "custom")
            self.assertEqual(colab.call_args[0]["dates"], [today_token])
            run_log = self.root / "logs" / "oci_runs" / "oci_run_1599.jsonl"
            contents = run_log.read_text(encoding="utf-8")
            self.assertIn(f"priority=today:{today_token}", contents)
        finally:
            coord.stop()

    def test_prunes_oci_run_logs_older_than_seven_days_and_keeps_active_log(self) -> None:
        svc, _transcoder, _colab = self._make_service(_FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={}))
        coord = BulletinEventCoordinator(svc, idle_reaper_interval_sec=0)
        run_dir = self.root / "logs" / "oci_runs"
        run_dir.mkdir(parents=True)
        old = run_dir / "oci_run_1001.jsonl"
        active = run_dir / "oci_run_1002.jsonl"
        recent = run_dir / "oci_run_1003.jsonl"
        for path in (old, active, recent):
            path.write_text("{}\n", encoding="utf-8")
        eight_days_ago = time.time() - 8 * 24 * 60 * 60
        os.utime(old, (eight_days_ago, eight_days_ago))
        os.utime(active, (eight_days_ago, eight_days_ago))
        with coord._run_log_lock:
            coord._run_log = active
        try:
            self.assertEqual(coord._prune_oci_run_logs(), 1)
            self.assertFalse(old.exists())
            self.assertTrue(active.exists())
            self.assertTrue(recent.exists())
        finally:
            coord.stop()

    def test_oci_run_ids_wrap_from_999_to_1(self) -> None:
        svc, _transcoder, _colab = self._make_service(_FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={}))
        coord = BulletinEventCoordinator(svc, idle_reaper_interval_sec=0)
        run_dir = self.root / "logs" / "oci_runs"
        run_dir.mkdir(parents=True)
        (run_dir / "oci_run_1999.jsonl").write_text("{}\n", encoding="utf-8")
        (run_dir / "next_run_id.txt").write_text("999", encoding="utf-8")
        try:
            self.assertEqual(coord._allocate_oci_run(), 1001)
            self.assertEqual((run_dir / "next_run_id.txt").read_text(encoding="utf-8"), "2")
        finally:
            coord.stop()

    def test_checked_in_today_age_floor_is_20_minutes(self) -> None:
        project_root = Path(__file__).resolve().parents[3]
        from app.modules.pipeline.repository import YamlPipelineConfigProvider

        cfg = YamlPipelineConfigProvider(project_root / "config/pipeline.yaml").get_config()
        self.assertEqual(cfg.today_min_age_min, 20)

    def test_remote_file_filter_includes_files_at_20_minutes(self) -> None:
        transfer = RsyncSshTransfer()
        result = subprocess.CompletedProcess([], 0, "AIR_Mysuru/recording.mp3\n", "")
        with patch("app.modules.pipeline.repository.subprocess.run", return_value=result) as run:
            files = transfer.list_eligible_remote_files(
                PipelineConfig(), remote_day_dir="281226", min_age_minutes=20, stations=[]
            )
        self.assertEqual(files, ["AIR_Mysuru/recording.mp3"])
        self.assertIn("-mmin +19", run.call_args.args[0][-1])

    def test_host_pull_excludes_remote_wav_work_files(self) -> None:
        transfer = RsyncSshTransfer()
        result = subprocess.CompletedProcess(
            [], 0, "AIR_Mysuru/recording.m4a\nAIR_Mysuru/processed_16k.wav\n", ""
        )
        with patch("app.modules.pipeline.repository.subprocess.run", return_value=result):
            files = transfer.list_eligible_remote_files(
                PipelineConfig(), remote_day_dir="211226", min_age_minutes=None, stations=[]
            )
        self.assertEqual(files, ["AIR_Mysuru/recording.m4a"])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.archive_dir = self.root / "fm_archive"
        self.transcripts_dir = self.root / "transcripts"
        self.web_dir = self.root / "web"
        self.legacy_dir = self.root / "readonly_legacy"
        self.legacy_dir.mkdir(parents=True, exist_ok=True)

        self.stations_yaml = self.root / "stations.yaml"
        self.stations_yaml.write_text(
            "stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n    name_kn: ಮೈಸೂರು\n",
            encoding="utf-8",
        )
        self.headings_yaml = self.root / "program_headings.yaml"
        self.headings_yaml.write_text(
            "common_program_headings:\n  ಆರೋಗ್ಯವಾಣಿ:\n    - ಆರೋಗ್ಯ ವಾಣಿ\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _make_service(self, transfer: _FakeTransfer) -> tuple[PipelineService, _FakeTranscoder, _FakeColabRunner]:
        transcoder = _FakeTranscoder()
        colab = _FakeColabRunner()
        config_provider = _StubPipelineConfigProvider(self.root / "pending_wavs", self.legacy_dir)
        config_provider._root = self.root  # type: ignore[attr-defined]
        svc = PipelineService(
            config_provider=config_provider,
            transfer=transfer,
            transcoder=transcoder,
            colab_runner=colab,
            archive_dir=self.archive_dir,
            transcripts_dir=self.transcripts_dir,
            web_dir=self.web_dir,
            station_config_path=self.stations_yaml,
            program_headings_path=self.headings_yaml,
            emit=lambda _msg: None,
        )
        return svc, transcoder, colab

    def test_today_sync_retries_pending_colab_when_no_new_bulletin_overlap(self) -> None:
        today = date(2026, 12, 21)
        transfer = _FakeTransfer(
            remote_today=today,
            remote_dirs=["211226"],
            files_by_day={"211226": ["AIR_Mysuru/211226_1100.mp3"]},  # 11:00 does not overlap 05:50-07:15
        )
        svc, transcoder, colab = self._make_service(transfer)
        pending = self.root / "pending_wavs" / "AIR_Mysuru" / "211226_0600_16k.wav"
        pending.parent.mkdir(parents=True)
        pending.write_bytes(b"RIFF-pending")

        res = svc.run_sync(
            stages=["pull", "prep", "colab", "extract"],
            date_mode="today",
            apply=True,
            today_min_age_min=10,  # Should be clamped up to the configured 20m floor.
            colab_only_on_bulletin_overlap=True,
            local_today=today,
        )
        self.assertEqual(transfer.list_calls[0]["min_age"], 20)
        self.assertTrue(transfer.sync_calls[0]["keep_remote"])
        self.assertTrue(transfer.sync_calls[0]["skip_existing"])
        self.assertEqual(transfer.pruned, [])
        self.assertIn("prep", res.stages_skipped)
        self.assertNotIn("colab", res.stages_skipped)
        self.assertEqual(res.colab["status"], "queued_on_oci")
        self.assertEqual(colab.calls, 0)
        self.assertEqual(len(transfer.pending_wav_syncs), 1)
        self.assertFalse(pending.exists())
        self.assertEqual(len(transcoder.converted), 0)
        self.assertEqual(res.stages_executed, ["pull", "colab", "extract"])

        # Extract wrote valid station JSON with the newly pulled 11:00 recording
        st_json = json.loads((self.web_dir / "data" / "AIR_Mysuru.json").read_text(encoding="utf-8"))
        self.assertIn("2026-12-21", st_json["days"])
        self.assertEqual(len(st_json["days"]["2026-12-21"]["slots"]), 1)

    def test_host_sync_delegates_wav_preparation_and_colab_to_oci(self) -> None:
        today = date(2026, 12, 21)
        transfer = _FakeTransfer(
            remote_today=today,
            remote_dirs=["211226"],
            files_by_day={"211226": ["AIR_Mysuru/211226_0600.mp3"]},  # 06:00 overlaps 05:50-07:15
        )
        svc, transcoder, colab = self._make_service(transfer)

        res = svc.run_sync(
            stages=["pull", "prep", "colab", "extract"],
            date_mode="today",
            apply=True,
            colab_only_on_bulletin_overlap=True,
            local_today=today,
        )
        self.assertEqual(res.stages_executed, ["pull", "colab", "extract"])
        self.assertEqual(res.stages_skipped, {"prep": "WAV preparation is owned by the OCI watcher"})
        self.assertEqual(res.colab["status"], "queued_on_oci")
        self.assertEqual(len(transcoder.converted), 0)
        self.assertEqual(colab.calls, 0)
        self.assertEqual(len(transfer.pending_wav_syncs), 0)

    def test_legacy_wav_handoff_skips_and_cleans_files_with_matching_transcripts(self) -> None:
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, _, _ = self._make_service(transfer)
        pending_dir = svc._config_provider.get_config().pending_wavs_dir
        completed_wav = pending_dir / "AIR_Mysuru" / "211226_0600_211226_16k.wav"
        missing_wav = pending_dir / "AIR_Mysuru" / "221226_0600_221226_16k.wav"
        completed_wav.parent.mkdir(parents=True)
        completed_wav.write_bytes(b"completed wav")
        missing_wav.write_bytes(b"unprocessed wav")
        transcript_dir = self.transcripts_dir / "AIR_Mysuru"
        transcript_dir.mkdir(parents=True)
        (transcript_dir / "211226_0600_211226_16k_vaani_medium_kannada.txt").write_text(
            "completed transcript", encoding="utf-8"
        )

        delegated, transferred = svc.handoff_pending_wavs_to_oci(apply=True)

        self.assertTrue(delegated)
        self.assertEqual(transferred, [missing_wav])
        self.assertEqual(transfer.pending_wav_syncs[0]["paths"], [missing_wav])
        self.assertFalse(completed_wav.exists())
        self.assertFalse(missing_wav.exists())

    def test_legacy_wav_handoff_uses_configured_transfer_batches(self) -> None:
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, _, _ = self._make_service(transfer)
        pending_dir = svc._config_provider.get_config().pending_wavs_dir
        station_dir = pending_dir / "AIR_Mysuru"
        station_dir.mkdir(parents=True)
        wavs = [station_dir / f"{day}_0600_{day}_16k.wav" for day in ("191226", "201226", "211226")]
        for wav in wavs:
            wav.write_bytes(b"unprocessed")
        svc._config_provider._cfg = replace(  # type: ignore[attr-defined]
            svc._config_provider._cfg,  # type: ignore[attr-defined]
            pending_wav_transfer_batch_size=2,
        )

        _delegated, transferred = svc.handoff_pending_wavs_to_oci(apply=False)

        self.assertEqual(transferred, wavs)
        self.assertEqual([len(call["paths"]) for call in transfer.pending_wav_syncs], [2, 1])
        self.assertTrue(all(wav.exists() for wav in wavs))

    def test_oci_queue_owner_prepares_bulletin_slice_and_runs_colab(self) -> None:
        win = BulletinWindow.parse("06:50-06:55")
        assert win is not None
        audio_dir = self.archive_dir / "Week52" / "211226_Monday" / "AIR_Dharwad"
        audio_dir.mkdir(parents=True)
        (audio_dir / "0645_211226.m4a").write_bytes(b"audio")
        pending_dir = self.root / "oci_queue"
        svc, transcoder, colab = self._make_service(
            _FakeTransfer(remote_today=date(2026, 12, 21), remote_dirs=[], files_by_day={})
        )
        svc._config_provider._cfg = replace(  # type: ignore[attr-defined]
            svc._config_provider._cfg,  # type: ignore[attr-defined]
            bulletin_windows={"AIR_Dharwad": (win,)},
            pending_wavs_dir=pending_dir,
            remote_pending_wavs_dir=str(pending_dir),
            trim_to_bulletin_window=True,
            trim_pre_margin_min=1,
            trim_post_margin_min=2,
        )

        result = svc.run_sync(stages=["prep", "colab"], apply=True, local_today=date(2026, 12, 21))

        self.assertEqual(result.stages_executed, ["prep", "colab"])
        self.assertEqual(transcoder.slices, [(240, 480)])
        self.assertEqual(colab.calls, 1)
        self.assertEqual(result.colab["status"], "ok")

    def test_extract_refuses_writing_into_readonly_legacy_dir(self) -> None:
        transfer = _FakeTransfer(remote_today=date(2026, 12, 21), remote_dirs=[], files_by_day={})
        svc, _, _ = self._make_service(transfer)
        svc._web_dir = self.legacy_dir / "web"
        with self.assertRaises(ValidationError):
            svc.run_extract(apply=True)

    def test_glossary_learn_slots_and_helpers(self) -> None:
        self.assertEqual(parse_date_dir("211226_Monday"), date(2026, 12, 21))
        self.assertEqual(parse_chunk_time_minutes("211226_0630.mp3"), 390)
        win = BulletinWindow.parse("05:50-07:15")
        assert win is not None
        self.assertTrue(overlaps_bulletin_windows(360, (win,)))
        self.assertFalse(overlaps_bulletin_windows(660, (win,)))

        transfer = _FakeTransfer(remote_today=date(2026, 12, 21), remote_dirs=[], files_by_day={})
        svc, _, _ = self._make_service(transfer)
        glossary = svc.run_build_glossary()
        self.assertEqual(glossary["canonical_headings_count"], 1)

        # CLI completion smoke test
        runner = CliRunner()
        comp = runner.invoke(pipeline_cli, ["completion", "bash"])
        self.assertEqual(comp.exit_code, 0)
        self.assertIn("_TARANGA_PIPELINE_COMPLETE", comp.output)

    def test_backfill_wavs_requires_explicit_opt_in_flag(self) -> None:
        runner = CliRunner()
        result = runner.invoke(pipeline_cli, ["backfill-wavs", "--apply"])
        self.assertEqual(result.exit_code, 2)
        self.assertIn("--backfill-new-bulletins", result.output)

    def test_list_remote_date_dirs_raises_when_remote_dir_missing(self) -> None:
        transfer = RsyncSshTransfer()
        cfg = PipelineConfig(ssh_host="colorcode-vm", remote_archive_dir="/nonexistent/fm_archive")
        fake_proc = subprocess.CompletedProcess(
            args=["ssh"],
            returncode=1,
            stdout="",
            stderr="ls: cannot access '/nonexistent/fm_archive': No such file or directory",
        )
        with patch("app.modules.pipeline.repository.subprocess.run", return_value=fake_proc):
            with self.assertRaises(ServiceUnavailableError) as ctx:
                transfer.list_remote_date_dirs(cfg)
        self.assertIn("/nonexistent/fm_archive", str(ctx.exception))

    def test_sync_day_runs_parallel_station_batches_and_streams_progress(self) -> None:
        emitted: list[str] = []
        transfer = RsyncSshTransfer(lock_dir=self.root, emit=emitted.append)
        cfg = PipelineConfig(parallel_streams=2)
        local_day = self.archive_dir / "Week52" / "211226_Monday"
        invoked_batches: list[list[str]] = []

        class _FakePopen:
            def __init__(self, args: list[str], **_kwargs: Any) -> None:
                files_from_idx = args.index("--files-from") + 1
                batch = Path(args[files_from_idx]).read_text(encoding="utf-8").splitlines()
                invoked_batches.append(batch)
                self.stdout = iter([f">f+++++++++ {rel}\n" for rel in batch])

            def wait(self) -> int:
                return 0

        rel_files = [
            "AIR_Dharwad/0600_211226.m4a",
            "AIR_Mysuru/0600_211226.m4a",
            "AIR_Mysuru/0615_211226.m4a",
        ]
        with patch("app.modules.pipeline.repository.subprocess.Popen", side_effect=_FakePopen):
            paths = transfer.sync_day(
                cfg,
                remote_day_dir="211226",
                local_day_dir=local_day,
                rel_files=rel_files,
                apply=True,
                keep_remote=False,
                skip_existing=False,
            )

        self.assertEqual(len(invoked_batches), 2)
        self.assertEqual(len(paths), 3)
        self.assertTrue(any("AIR_Mysuru: 1/2 0600_211226.m4a" in line for line in emitted))
        self.assertTrue(any("AIR_Mysuru: 2/2 0615_211226.m4a" in line for line in emitted))
        self.assertTrue(any("AIR_Dharwad: done (1 file(s))" in line for line in emitted))

    def test_sync_day_raises_service_unavailable_on_rsync_failure(self) -> None:
        transfer = RsyncSshTransfer(lock_dir=self.root)
        cfg = PipelineConfig(parallel_streams=1)
        local_day = self.archive_dir / "Week52" / "211226_Monday"

        class _FailingPopen:
            def __init__(self, *_args: Any, **_kwargs: Any) -> None:
                self.stdout = iter(["rsync: connection unexpectedly closed\n"])

            def wait(self) -> int:
                return 255

        with patch("app.modules.pipeline.repository.subprocess.Popen", side_effect=_FailingPopen):
            with self.assertRaises(ServiceUnavailableError) as ctx:
                transfer.sync_day(
                    cfg,
                    remote_day_dir="211226",
                    local_day_dir=local_day,
                    rel_files=["AIR_Mysuru/0600_211226.m4a"],
                    apply=True,
                    keep_remote=False,
                    skip_existing=False,
                )
        self.assertIn("AIR_Mysuru", str(ctx.exception))

    def test_prep_falls_back_to_local_untranscribed_when_pull_empty(self) -> None:
        today = date(2026, 12, 22)
        # Dec 20 already transcribed, Dec 21 untranscribed in local archive.
        for day_folder, fname in (
            ("201226_Sunday", "0600_201226.m4a"),
            ("211226_Monday", "0600_211226.m4a"),
        ):
            st_dir = self.archive_dir / "Week52" / day_folder / "AIR_Mysuru"
            st_dir.mkdir(parents=True, exist_ok=True)
            (st_dir / fname).write_bytes(b"audio")
        tr_dir = self.transcripts_dir / "AIR_Mysuru"
        tr_dir.mkdir(parents=True, exist_ok=True)
        (tr_dir / "201226_combined_clean_kannada.txt").write_text("0610 test\n", encoding="utf-8")

        transfer = _FakeTransfer(remote_today=today, remote_dirs=[], files_by_day={})
        svc, transcoder, _colab = self._make_service(transfer)
        svc._config_provider._cfg = replace(  # type: ignore[attr-defined]
            svc._config_provider._cfg,  # type: ignore[attr-defined]
            remote_pending_wavs_dir=str(svc._config_provider._cfg.pending_wavs_dir),  # type: ignore[attr-defined]
        )

        # Without force: only Dec 21 is prepared.
        res = svc.run_sync(
            stages=["pull", "prep"],
            date_mode="last_days",
            last_days=2,
            apply=True,
            force=False,
            local_today=today,
        )
        self.assertEqual(len(res.prep.created_wavs), 1)  # type: ignore[union-attr]
        self.assertIn("211226_0600_211226_16k.wav", res.prep.created_wavs[0].name)  # type: ignore[union-attr]

        # With force=True: both Dec 20 and Dec 21 are prepared.
        res_force = svc.run_sync(
            stages=["pull", "prep"],
            date_mode="last_days",
            last_days=2,
            apply=True,
            force=True,
            local_today=today,
        )
        self.assertEqual(len(res_force.prep.created_wavs), 2)  # type: ignore[union-attr]

    def test_backfill_skips_bulletins_already_recorded_in_transcript_manifest(self) -> None:
        day = "211226_Monday"
        station_dir = self.archive_dir / "Week52" / day / "AIR_Mysuru"
        station_dir.mkdir(parents=True)
        for name in ("0600_211226.m4a", "2300_211226.m4a"):
            (station_dir / name).write_bytes(b"audio")

        transcript_station_dir = self.transcripts_dir / "AIR_Mysuru"
        transcript_station_dir.mkdir(parents=True)
        (transcript_station_dir / "211226_combined_clean_kannada.txt").write_text("done", encoding="utf-8")
        (transcript_station_dir / ".combined_manifest.json").write_text(
            json.dumps(
                {
                    "211226_combined_kannada.txt": [
                        "211226_0600_211226_16k_vaani_medium_kannada.txt"
                    ]
                }
            ),
            encoding="utf-8",
        )
        windows = tuple(
            win for spec in ("06:00-06:05", "23:00-23:05") if (win := BulletinWindow.parse(spec)) is not None
        )
        svc, transcoder, _colab = self._make_service(
            _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        )
        svc._config_provider._cfg = replace(  # type: ignore[attr-defined]
            svc._config_provider._cfg,  # type: ignore[attr-defined]
            bulletin_windows={"AIR_Mysuru": windows},
            pending_wavs_dir=self.root / "backfill_queue",
            remote_pending_wavs_dir=str(self.root / "backfill_queue"),
        )

        result = svc.run_prep(apply=True, date_mode="all", local_today=date(2026, 12, 22))

        self.assertEqual(len(result.created_wavs), 1)
        self.assertIn("2300_211226_16k.wav", result.created_wavs[0].name)
        self.assertEqual(len(transcoder.converted), 1)

        forced = svc.run_prep(
            apply=True,
            date_mode="all",
            local_today=date(2026, 12, 22),
            force=True,
            only_missing_transcripts=True,
        )
        self.assertEqual(len(forced.created_wavs), 1)
        self.assertIn("2300_211226_16k.wav", forced.created_wavs[0].name)

    def test_bulletin_window_excludes_boundary_and_short_startup_chunks(self) -> None:
        win_18 = BulletinWindow.parse("18:00-18:05")
        win_23 = BulletinWindow.parse("23:00-23:05")
        win_06 = BulletinWindow.parse("06:00-06:05")
        assert win_18 and win_23 and win_06
        # 17:45-18:00, 22:45-23:00, and 06:05-06:20 touch only endpoints -> must NOT overlap.
        self.assertFalse(win_18.overlaps(17 * 60 + 45, 15))
        self.assertTrue(win_18.overlaps(18 * 60, 15))
        self.assertFalse(win_23.overlaps(22 * 60 + 45, 15))
        self.assertTrue(win_23.overlaps(23 * 60, 15))
        self.assertFalse(win_06.overlaps(6 * 60 + 5, 15))

        # Short startup chunk 0558 followed immediately by 0600 only spans [05:58, 06:00).
        st_dir = self.archive_dir / "Week52" / "211226_Monday" / "AIR_Mysuru"
        st_dir.mkdir(parents=True, exist_ok=True)
        (st_dir / "0558_211226.m4a").write_bytes(b"short")
        (st_dir / "0600_211226.m4a").write_bytes(b"bulletin")
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, _transcoder, _colab = self._make_service(transfer)
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            bulletin_windows={"AIR_Mysuru": (win_06,)},
            pending_wavs_dir=self.root / "pending_wavs",
            readonly_legacy_prefix=self.legacy_dir,
        )
        res = svc.run_prep(date_mode="all", apply=False, local_today=date(2026, 12, 22))
        self.assertEqual([p.name for p in res.created_wavs], ["211226_0600_211226_16k.wav"])

    def test_bulletin_slice_bounds_and_trimmed_prep(self) -> None:
        win_dharwad = BulletinWindow.parse("06:50-06:55")
        assert win_dharwad is not None
        # Chunk starts at 06:45 (15 min -> 06:45-07:00); window 06:50-06:55 with -1m/+2m -> 06:49-06:57 (offset 240s, dur 480s).
        bounds = compute_bulletin_slice_bounds(
            6 * 60 + 45, (win_dharwad,), chunk_duration_min=15, pre_margin_min=1, post_margin_min=2
        )
        self.assertEqual(bounds, (240, 480))

        st_dir = self.archive_dir / "Week52" / "211226_Monday" / "AIR_Dharwad"
        st_dir.mkdir(parents=True, exist_ok=True)
        (st_dir / "0645_211226.m4a").write_bytes(b"bulletin")
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, transcoder, _colab = self._make_service(transfer)
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            bulletin_windows={"AIR_Dharwad": (win_dharwad,)},
            pending_wavs_dir=self.root / "pending_wavs",
            readonly_legacy_prefix=self.legacy_dir,
            trim_to_bulletin_window=True,
            trim_pre_margin_min=1,
            trim_post_margin_min=2,
        )
        res = svc.run_prep(date_mode="all", apply=True, local_today=date(2026, 12, 22))
        self.assertEqual(len(res.created_wavs), 1)
        self.assertEqual(transcoder.slices, [(240, 480)])

    def test_pull_transcripts_stage_and_pending_wavs_env_override(self) -> None:
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, _transcoder, _colab = self._make_service(transfer)
        sync_res = svc.run_sync(stages=["pull_transcripts", "extract"], apply=True)
        self.assertEqual(sync_res.stages_executed, ["pull_transcripts", "extract"])
        assert sync_res.pull_transcripts is not None
        self.assertEqual(len(sync_res.pull_transcripts.pulled_files), 1)
        self.assertTrue((self.transcripts_dir / "AIR_Mysuru" / "211226_combined_clean_kannada.txt").is_file())

        custom_queue = self.root / "custom_bulletin_wavs"
        cfg_file = self.root / "pipeline.yaml"
        cfg_file.write_text("prep:\n  pending_wavs_dir: ./web/pending_wavs\n", encoding="utf-8")
        with patch.dict("os.environ", {"TARANGA_PENDING_WAVS_DIR": str(custom_queue)}):
            loaded = YamlPipelineConfigProvider(cfg_file, project_root=self.root).get_config()
        self.assertEqual(loaded.pending_wavs_dir, custom_queue.resolve())

    def test_bulletin_event_coordinator_filters_and_schedules_pending_work(self) -> None:
        import time

        win_06 = BulletinWindow.parse("06:00-06:05")
        assert win_06 is not None
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, transcoder, colab = self._make_service(transfer)
        pending_dir = self.root / "bulletin_wavs"
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            bulletin_windows={"AIR_Mysuru": (win_06,), "FM_Rainbow": ()},
            pending_wavs_dir=pending_dir,
            remote_pending_wavs_dir=str(pending_dir),
            readonly_legacy_prefix=self.legacy_dir,
        )

        # Non-bulletin chunk & bulletin-less station must be ignored immediately.
        day_dir = self.archive_dir / "Week52" / "211226_Monday"
        (day_dir / "AIR_Mysuru").mkdir(parents=True, exist_ok=True)
        (day_dir / "FM_Rainbow").mkdir(parents=True, exist_ok=True)
        non_bulletin = day_dir / "AIR_Mysuru" / "1000_211226.m4a"
        no_window_st = day_dir / "FM_Rainbow" / "0600_211226.m4a"
        bulletin_file = day_dir / "AIR_Mysuru" / "0600_211226.m4a"
        for f in (non_bulletin, no_window_st, bulletin_file):
            f.write_bytes(b"audio")

        coord = BulletinEventCoordinator(svc, apply=True, run_id_allocator=lambda: 1501)
        try:
            self.assertFalse(coord.on_file_closed(non_bulletin))
            self.assertFalse(coord.on_file_closed(no_window_st))
            self.assertEqual(len(transcoder.converted), 0)

            self.assertTrue(coord.on_file_closed(bulletin_file))
            self.assertEqual(len(transcoder.converted), 1)
            self.assertEqual(colab.calls, 0)
            coord._drain_colab_queue()
            self.assertEqual(colab.calls, 1)
            run_log = self.root / "logs" / "oci_runs" / "oci_run_1501.jsonl"
            records = [json.loads(line) for line in run_log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(records[0]["event"], "started")
            self.assertEqual(records[-1]["status"], "succeeded")
            self.assertTrue(any(record.get("event") == "log" for record in records))
        finally:
            coord.stop()

    def test_bulletin_event_coordinator_schedules_pending_wavs_after_cooldown(self) -> None:
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, transcoder, colab = self._make_service(transfer)
        pending_dir = self.root / "bulletin_wavs"
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            pending_wavs_dir=pending_dir,
            remote_pending_wavs_dir=str(pending_dir),
            readonly_legacy_prefix=self.legacy_dir,
        )
        arrived = pending_dir / "AIR_Mysuru" / "211226_0600_16k.wav"
        arrived.parent.mkdir(parents=True)
        arrived.write_bytes(b"RIFF")
        coord = BulletinEventCoordinator(svc, idle_reaper_interval_sec=0)
        try:
            self.assertTrue(coord.on_file_closed(arrived))
            self.assertEqual(len(transcoder.converted), 0)
            self.assertEqual(colab.calls, 0)
            coord._drain_colab_queue()
            self.assertEqual(colab.calls, 1)
        finally:
            coord.stop()

    def test_colab_schedule_uses_ten_minutes_after_run_completion(self) -> None:
        svc, _transcoder, _colab = self._make_service(
            _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        )
        coord = BulletinEventCoordinator(svc, drain_interval_minutes=10, idle_reaper_interval_sec=0)
        try:
            with patch("app.modules.pipeline.watcher.threading.Timer") as timer:
                timer.return_value.is_alive.return_value = False
                coord.schedule_colab()
                timer.assert_called_once_with(600.0, coord._drain_colab_queue)
                timer.return_value.start.assert_called_once()
        finally:
            coord.stop()

    def test_recombine_only_queue_does_not_start_colab_without_pending_wavs(self) -> None:
        svc, _transcoder, colab = self._make_service(
            _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        )
        coord = BulletinEventCoordinator(svc, idle_reaper_interval_sec=0)
        coord._pending_recombine_keys.add(("AIR_Mysuru", "291226"))
        try:
            coord._drain_colab_queue()
            self.assertEqual(colab.calls, 0)
            self.assertEqual(coord._pending_recombine_keys, {("AIR_Mysuru", "291226")})
        finally:
            coord.stop()

    def test_watcher_ignores_hidden_rsync_staging_wavs(self) -> None:
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, _transcoder, colab = self._make_service(transfer)
        pending_dir = self.root / "bulletin_wavs_staging"
        staged = pending_dir / "AIR_Mysuru" / ".~tmp~" / "211226_0600_16k.wav"
        staged.parent.mkdir(parents=True)
        staged.write_bytes(b"partial rsync WAV")
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            pending_wavs_dir=pending_dir,
            remote_pending_wavs_dir=str(pending_dir),
            readonly_legacy_prefix=self.legacy_dir,
        )
        coord = BulletinEventCoordinator(svc, idle_reaper_interval_sec=0)
        try:
            self.assertEqual(coord.pending_wav_count(), 0)
            self.assertFalse(coord.on_file_closed(staged))
            self.assertEqual(colab.calls, 0)
        finally:
            coord.stop()

    def test_sync_transcripts_uses_single_rsync_with_station_filters(self) -> None:
        transfer = RsyncSshTransfer(lock_dir=self.root / "locks")
        cfg = PipelineConfig(
            ssh_host="colorcode-vm",
            remote_transcripts_dir="/data/hdd/code/scraper/transcripts",
            pending_wavs_dir=self.root / "pending_wavs",
            readonly_legacy_prefix=self.legacy_dir,
        )
        captured_cmds: list[list[str]] = []

        class _Proc:
            def __init__(self, rc: int = 0, stdout: str = "", stderr: str = "") -> None:
                self.returncode = rc
                self.stdout = stdout
                self.stderr = stderr

        def _fake_run(cmd: list[str], **_kwargs: Any) -> _Proc:
            captured_cmds.append(cmd)
            return _Proc(0, stdout="AIR_Mysuru/\nAIR_Mysuru/281226_combined_clean_kannada.txt\n")

        with patch("app.modules.pipeline.repository.subprocess.run", side_effect=_fake_run):
            pulled = transfer.sync_transcripts(
                cfg,
                local_transcripts_dir=self.transcripts_dir,
                stations=["AIR_Mysuru", "AIR_Bijapur", "AIR_Hospet"],
                apply=True,
            )

        self.assertEqual(len(captured_cmds), 1)
        cmd = captured_cmds[0]
        self.assertIn("colorcode-vm:/data/hdd/code/scraper/transcripts/", cmd)
        self.assertIn("--include=AIR_Bijapur/", cmd)
        self.assertIn("--include=AIR_Bijapur/*.txt", cmd)
        self.assertIn("--include=AIR_Mysuru/*.txt", cmd)
        self.assertIn("--exclude=*", cmd)
        self.assertEqual(pulled, [self.transcripts_dir / "AIR_Mysuru" / "281226_combined_clean_kannada.txt"])

        with patch(
            "app.modules.pipeline.repository.subprocess.run",
            return_value=_Proc(23, stderr="No such file or directory"),
        ):
            with self.assertRaises(ServiceUnavailableError):
                transfer.sync_transcripts(
                    cfg,
                    local_transcripts_dir=self.transcripts_dir,
                    stations=["AIR_Mysuru"],
                    apply=True,
                )

    def test_sync_pending_wavs_moves_only_wavs_to_remote_queue_after_success(self) -> None:
        queue = self.root / "pending"
        wav = queue / "AIR_Mysuru" / "211226_0600_16k.wav"
        notes = queue / "AIR_Mysuru" / "keep.txt"
        wav.parent.mkdir(parents=True)
        wav.write_bytes(b"RIFF")
        notes.write_text("keep", encoding="utf-8")
        transfer = RsyncSshTransfer(lock_dir=self.root / "locks")

        class _Proc:
            def __init__(self) -> None:
                self.returncode = 0
                self.stdout = ""
                self.stderr = ""

        calls: list[tuple[list[str], dict[str, Any]]] = []
        manifests: list[str] = []

        def _fake_run(cmd: list[str], **kwargs: Any) -> _Proc:
            calls.append((cmd, kwargs))
            if "--files-from" in cmd:
                manifest = Path(cmd[cmd.index("--files-from") + 1])
                relative_wavs = manifest.read_text(encoding="utf-8").splitlines()
                manifests.append("\n".join(relative_wavs) + "\n")
                for relative_wav in relative_wavs:
                    (queue / relative_wav).unlink()
            return _Proc()

        with patch("app.modules.pipeline.repository.subprocess.run", side_effect=_fake_run):
            transferred = transfer.sync_pending_wavs(
                PipelineConfig(remote_pending_wavs_dir="/srv/taranga/bulletin_wavs"),
                local_pending_wavs_dir=queue,
                apply=True,
            )

        self.assertEqual(transferred, [wav.resolve()])
        self.assertEqual(len(calls), 2)
        rsync_args = calls[1][0]
        self.assertIn("--remove-source-files", rsync_args)
        self.assertIn("--delay-updates", rsync_args)
        files_from = Path(rsync_args[rsync_args.index("--files-from") + 1])
        # The adapter removes its temporary files-from manifest even when rsync succeeds.
        self.assertFalse(files_from.exists())
        self.assertEqual(manifests, ["AIR_Mysuru/211226_0600_16k.wav\n"])
        self.assertTrue(any(arg.endswith("colorcode-vm:/srv/taranga/bulletin_wavs/") for arg in rsync_args))
        self.assertFalse(wav.exists())
        self.assertTrue(notes.is_file())

    def test_sync_pending_wavs_keeps_local_files_when_remote_transfer_fails(self) -> None:
        queue = self.root / "pending_failure"
        wav = queue / "AIR_Mysuru" / "211226_0600_16k.wav"
        wav.parent.mkdir(parents=True)
        wav.write_bytes(b"RIFF")
        transfer = RsyncSshTransfer()

        class _Proc:
            def __init__(self, rc: int) -> None:
                self.returncode = rc
                self.stdout = ""
                self.stderr = "network unavailable"

        with patch(
            "app.modules.pipeline.repository.subprocess.run",
            side_effect=[_Proc(0), _Proc(1)],
        ):
            with self.assertRaises(ServiceUnavailableError):
                transfer.sync_pending_wavs(
                    PipelineConfig(remote_pending_wavs_dir="/srv/taranga/bulletin_wavs"),
                    local_pending_wavs_dir=queue,
                    apply=True,
                )

        self.assertTrue(wav.is_file())

    def test_discover_local_bulletin_files_honors_merged_60m_and_45m_durations(self) -> None:
        day_60m = self.archive_dir / "Week52" / "261226_Saturday" / "AIR_Hospet"
        day_60m.mkdir(parents=True, exist_ok=True)
        (day_60m / "0600_261226_60m.m4a").write_bytes(b"audio60")
        (day_60m / "0700_261226_60m.m4a").write_bytes(b"audio70")

        day_45m = self.archive_dir / "Week52" / "211226_Monday" / "AIR_Hospet"
        day_45m.mkdir(parents=True, exist_ok=True)
        (day_45m / "0613_211226.m4a").write_bytes(b"audio13")
        (day_45m / "0615_211226_45m.m4a").write_bytes(b"audio45")
        (day_45m / "0700_211226_60m.m4a").write_bytes(b"audio70")

        svc, _transcoder, _colab = self._make_service(
            _FakeTransfer(remote_today=date(2026, 12, 29), remote_dirs=[], files_by_day={})
        )
        cfg = PipelineConfig(
            chunk_duration_min=15,
            pending_wavs_dir=self.root / "pending_wavs",
            bulletin_windows={
                "AIR_Hospet": (BulletinWindow(start_min=6 * 60 + 45, end_min=6 * 60 + 50, includes_next_day=False),),
            },
        )
        discovered = svc._discover_local_bulletin_files(
            cfg,
            stations=["AIR_Hospet"],
            date_mode="all",
            dates=[],
            last_days=2,
            local_today=date(2026, 12, 29),
            force=True,
        )
        names = [item.local_path.name for item in discovered]
        self.assertEqual(names, ["0615_211226_45m.m4a", "0600_261226_60m.m4a"])


if __name__ == "__main__":
    unittest.main()
