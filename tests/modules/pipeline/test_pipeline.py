"""Unit tests for Step 11 (`app/modules/pipeline/` & `app/pipeline/cli.py`)."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import tempfile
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

    def run_colab(
        self,
        *,
        pending_wavs_dir: Path,
        transcripts_dir: Path,
        gpu: str | None,
        apply: bool,
        **_kwargs: Any,
    ) -> dict[str, Any]:
        self.calls += 1
        has_pending_wavs = any(pending_wavs_dir.rglob("*.wav"))
        return {"status": "ok" if has_pending_wavs else "no_pending_wavs", "gpu": gpu or "T4", "apply": apply}


class PipelineServiceTests(unittest.TestCase):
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
        svc = PipelineService(
            config_provider=_StubPipelineConfigProvider(self.root / "pending_wavs", self.legacy_dir),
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
        self.assertEqual(res.colab["status"], "ok")
        self.assertEqual(colab.calls, 1)
        self.assertEqual(len(transcoder.converted), 0)
        self.assertEqual(res.stages_executed, ["pull", "colab", "extract"])

        # Extract wrote valid station JSON with the newly pulled 11:00 recording
        st_json = json.loads((self.web_dir / "data" / "AIR_Mysuru.json").read_text(encoding="utf-8"))
        self.assertIn("2026-12-21", st_json["days"])
        self.assertEqual(len(st_json["days"]["2026-12-21"]["slots"]), 1)

    def test_today_sync_runs_prep_and_colab_when_bulletin_overlaps(self) -> None:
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
        self.assertEqual(res.stages_executed, ["pull", "prep", "colab", "extract"])
        self.assertEqual(res.stages_skipped, {})
        self.assertEqual(len(transcoder.converted), 1)
        self.assertEqual(colab.calls, 1)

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

    def test_bulletin_event_coordinator_filters_and_debounces(self) -> None:
        import time

        win_06 = BulletinWindow.parse("06:00-06:05")
        assert win_06 is not None
        transfer = _FakeTransfer(remote_today=date(2026, 12, 22), remote_dirs=[], files_by_day={})
        svc, transcoder, colab = self._make_service(transfer)
        svc._config_provider._cfg = PipelineConfig(  # type: ignore[attr-defined]
            bulletin_windows={"AIR_Mysuru": (win_06,), "FM_Rainbow": ()},
            pending_wavs_dir=self.root / "bulletin_wavs",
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

        coord = BulletinEventCoordinator(svc, apply=True, debounce_sec=0.05, retry_interval_sec=60.0)
        try:
            self.assertFalse(coord.on_file_closed(non_bulletin))
            self.assertFalse(coord.on_file_closed(no_window_st))
            self.assertEqual(len(transcoder.converted), 0)

            self.assertTrue(coord.on_file_closed(bulletin_file))
            self.assertEqual(len(transcoder.converted), 1)
            time.sleep(0.15)
            self.assertEqual(colab.calls, 1)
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
