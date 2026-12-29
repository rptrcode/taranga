"""Unit tests for the pure SyncJobsService and interval/rotation scheduling."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import tempfile
from typing import Any, Callable
import unittest

from app.core.exceptions import ConflictError, NotFoundError, ValidationError
from app.modules.sync_jobs.models import SyncJobsConfig
from app.modules.sync_jobs.providers import FileSystemConsoleLogProvider, parse_colab_usage_output
from app.modules.sync_jobs.repository import SyncJobsRepository, YamlSyncConfigProvider
from app.modules.sync_jobs.schemas import StartSyncJobRequest
from app.modules.sync_jobs.service import SyncJobsService, compute_next_run_at


class _StubConfigProvider:
    def __init__(self, logs_dir: Path) -> None:
        self._cfg = SyncJobsConfig(
            logs_dir=logs_dir,
            pending_wavs_dir=logs_dir.parent / "pending_wavs",
            colab_usage_ttl_seconds=60.0,
            today_live_sync={"today_min_age_min": 20, "colab_only_on_bulletin_overlap": True},
        )

    def get_config(self) -> SyncJobsConfig:
        return self._cfg


class _FakeRunner:
    def __init__(self, *, complete_immediately: bool = False) -> None:
        self.complete_immediately = complete_immediately
        self.launched: list[tuple[int, dict[str, Any]]] = []
        self.cancelled: list[int] = []

    def launch(
        self,
        *,
        job_id: int,
        params: dict[str, Any],
        log_path: Path,
        on_update: Callable[[int, dict[str, Any]], None],
    ) -> int:
        self.launched.append((job_id, params))
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text("stage: pull\ndone\n", encoding="utf-8")
        if self.complete_immediately:
            on_update(
                job_id,
                {
                    "status": "succeeded",
                    "pid": 1000 + job_id,
                    "exit_code": 0,
                    "completed_stages": list(params.get("stages") or []),
                },
            )
        else:
            on_update(job_id, {"status": "running", "pid": 1000 + job_id, "current_stage": "pull"})
        return 1000 + job_id

    def cancel(self, *, job_id: int, pid: int | None) -> bool:
        self.cancelled.append(job_id)
        return True


class _FakeColabProvider:
    def __init__(self) -> None:
        self.calls = 0

    def fetch_usage(self) -> dict[str, Any]:
        self.calls += 1
        return {"available": True, "balance_cu": 42.5, "usage_rate_text": "2.0 CU/h", "active_assignments": 1}


class _FakeStatusProvider:
    def collect_status(self, config: SyncJobsConfig) -> dict[str, Any]:
        return {
            "archive": {"exists": True, "day_count": 3, "latest_day": "211226"},
            "pending_wavs": {"total": 0, "by_station": []},
            "extract_cache": {"all_up_to_date": True, "stations": []},
            "remote_pull": {"ssh_host": config.ssh_host},
            "colab": {"default_gpu": config.default_gpu, "supported_gpus": list(config.supported_gpus)},
            "scheduled_stations": ["AIR_Mysuru", "AIR_Mangaluru"],
        }


class SyncJobsServiceTests(unittest.TestCase):
    def test_checked_in_config_defaults_to_t4_and_local_stages(self) -> None:
        project_root = Path(__file__).resolve().parents[3]
        cfg = YamlSyncConfigProvider(project_root / "config/sync_jobs.yaml").get_config()
        self.assertEqual(cfg.default_gpu, "T4")
        self.assertEqual(cfg.default_stages, ("pull", "pull_transcripts", "extract"))
        self.assertEqual(cfg.today_live_sync["today_min_age_min"], 20)
        self.assertEqual(cfg.today_live_sync["stages"], ["pull", "pull_transcripts", "extract"])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.logs_dir = self.root / "logs"
        self.state_path = self.root / "sync_state.json"
        self.repo = SyncJobsRepository(self.state_path)
        self.runner = _FakeRunner()
        self.colab = _FakeColabProvider()
        self.service = SyncJobsService(
            repository=self.repo,
            runner=self.runner,
            colab_usage_provider=self.colab,
            system_status_provider=_FakeStatusProvider(),
            console_log_provider=FileSystemConsoleLogProvider(),
            config_provider=_StubConfigProvider(self.logs_dir),
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_colab_usage_ttl_cache_and_refresh(self) -> None:
        first = self.service.get_colab_usage(refresh=False)
        second = self.service.get_colab_usage(refresh=False)
        third = self.service.get_colab_usage(refresh=True)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertFalse(third["cached"])
        self.assertEqual(self.colab.calls, 2)

    def test_today_job_uses_yaml_age_when_request_omits_it(self) -> None:
        request = StartSyncJobRequest(date_mode="today", apply=True)
        self.assertIsNone(request.today_min_age_min)
        job = self.service.start_sync_job(request.model_dump(), now=datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc))
        self.assertEqual(job["params"]["today_min_age_min"], 20)

    def test_today_date_mode_enforces_copy_only_and_conflict(self) -> None:
        now = datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc)
        job = self.service.start_sync_job(
            {
                "stages": ["pull", "prep", "colab", "extract"],
                "apply": True,
                "date_mode": "today",
                "stations": ["AIR_Mysuru"],
                "today_min_age_min": 15,  # Must be clamped up to the configured 20m floor.
                "force": True,  # Must be forced False in today mode
            },
            now=now,
        )
        self.assertEqual(job["status"], "running")
        self.assertEqual(job["params"]["dates"], ["211226"])
        self.assertTrue(job["params"]["include_today"])
        self.assertTrue(job["params"]["keep_remote"])
        self.assertTrue(job["params"]["skip_existing"])
        self.assertFalse(job["params"]["force"])
        self.assertTrue(job["params"]["colab_only_on_bulletin_overlap"])
        self.assertEqual(job["params"]["today_min_age_min"], 20)

        with self.assertRaises(ConflictError):
            self.service.start_sync_job({"stages": ["extract"]}, now=now)

        cancelled = self.service.cancel_job(job["id"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.runner.cancelled, [job["id"]])

        rerun = self.service.rerun_job(job["id"])
        self.assertNotEqual(rerun["id"], job["id"])

    def test_interval_schedule_window_and_station_rotation(self) -> None:
        self.runner.complete_immediately = True
        t0 = datetime(2026, 12, 21, 6, 45, tzinfo=timezone.utc)
        sched = self.service.create_schedule(
            name="Today Live Sync",
            enabled=True,
            cadence="interval",
            time_hhmm="07:00",
            weekday=None,
            interval_minutes=30,
            window_start_hhmm="07:00",
            window_end_hhmm="23:00",
            rotate_stations=True,
            params={
                "stages": ["pull", "prep", "colab", "extract"],
                "apply": True,
                "date_mode": "today",
                "stations": ["AIR_Mysuru", "AIR_Mangaluru"],
            },
            now=t0,
        )
        self.assertEqual(sched["next_station"], "AIR_Mysuru")
        self.assertNotIn("gpu", sched["params"])
        self.assertEqual(sched["next_run_at"], datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc).isoformat())

        # Tick at 07:00 -> launches AIR_Mysuru, advances next_run to 07:30 and next_station to AIR_Mangaluru
        jobs1 = self.service.tick_due_schedules(now=datetime(2026, 12, 21, 7, 0, tzinfo=timezone.utc))
        self.assertEqual(len(jobs1), 1)
        self.assertEqual(jobs1[0]["params"]["stations"], ["AIR_Mysuru"])
        self.assertEqual(jobs1[0]["params"]["gpu"], "T4")
        self.assertEqual(jobs1[0]["params"]["dates"], ["211226"])

        updated = self.service.list_schedules()[0]
        self.assertEqual(updated["next_station"], "AIR_Mangaluru")
        self.assertEqual(updated["next_run_at"], datetime(2026, 12, 21, 7, 30, tzinfo=timezone.utc).isoformat())

        # Tick at 07:30 -> launches AIR_Mangaluru, wraps back to AIR_Mysuru for 08:00
        jobs2 = self.service.tick_due_schedules(now=datetime(2026, 12, 21, 7, 30, tzinfo=timezone.utc))
        self.assertEqual(len(jobs2), 1)
        self.assertEqual(jobs2[0]["params"]["stations"], ["AIR_Mangaluru"])
        self.assertEqual(self.service.list_schedules()[0]["next_station"], "AIR_Mysuru")

    def test_interval_wraps_to_next_morning_after_window_end(self) -> None:
        after_end = datetime(2026, 12, 21, 23, 5, tzinfo=timezone.utc)
        next_iso = compute_next_run_at(
            cadence="interval",
            time_hhmm="07:00",
            weekday=None,
            interval_minutes=30,
            window_start_hhmm="07:00",
            window_end_hhmm="23:00",
            now=after_end,
        )
        self.assertEqual(next_iso, datetime(2026, 12, 22, 7, 0, tzinfo=timezone.utc).isoformat())

    def test_console_log_validation_and_colab_parser(self) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        (self.logs_dir / "cli_20261221.log").write_text("hello\n", encoding="utf-8")
        listing = self.service.list_console_logs()
        self.assertEqual(listing["latest"]["log_name"], "cli_20261221.log")

        with self.assertRaises(ValidationError):
            self.service.resolve_console_log("../etc/passwd")
        with self.assertRaises(NotFoundError):
            self.service.resolve_console_log("cli_missing.log")

        parsed = parse_colab_usage_output("Balance: 88.50 CU\nBurn rate: 2.5 CU/h\nActive assignments: 1\n")
        self.assertTrue(parsed["available"])
        self.assertEqual(parsed["balance_cu"], 88.5)
        self.assertEqual(parsed["active_assignments"], 1)

    def test_idle_tick_due_schedules_does_not_touch_disk(self) -> None:
        launched = self.service.tick_due_schedules()
        self.assertEqual(launched, [])
        self.assertFalse(self.state_path.exists())

    def test_colab_include_past_wavs_defaults_and_cli_flag(self) -> None:
        from app.modules.sync_jobs.providers import build_sync_cli_command

        today_job = self.service.start_sync_job(
            {"stages": ["pull", "prep", "colab", "extract"], "date_mode": "today", "apply": True}
        )
        self.assertTrue(today_job["params"]["colab_include_past_wavs"])
        today_cmd = build_sync_cli_command(("python", "-m", "app.pipeline", "sync"), today_job["params"])
        self.assertIn("--colab-include-past-wavs", today_cmd)
        self.service.cancel_job(today_job["id"])

        daily_job = self.service.start_sync_job(
            {"stages": ["pull", "prep", "colab", "extract"], "date_mode": "last_days", "last_days": 2, "apply": True}
        )
        self.assertTrue(daily_job["params"]["colab_include_past_wavs"])
        daily_cmd = build_sync_cli_command(("python", "-m", "app.pipeline", "sync"), daily_job["params"])
        self.assertIn("--colab-include-past-wavs", daily_cmd)
        self.service.cancel_job(daily_job["id"])

        custom_job = self.service.start_sync_job(
            {"stages": ["colab"], "date_mode": "custom", "dates": ["281226"], "apply": False}
        )
        self.assertFalse(custom_job["params"]["colab_include_past_wavs"])
        custom_cmd = build_sync_cli_command(("python", "-m", "app.pipeline", "sync"), custom_job["params"])
        self.assertNotIn("--colab-include-past-wavs", custom_cmd)
        self.service.cancel_job(custom_job["id"])

    def test_discover_archive_day_dirs_nested_week_and_flat(self) -> None:
        from app.modules.sync_jobs.health import discover_archive_day_dirs

        arc = self.root / "fm_archive"
        (arc / "Week52" / "271226_Sunday" / "AIR_Mysuru").mkdir(parents=True)
        (arc / "Week52" / "281226_Monday" / "AIR_Mysuru").mkdir(parents=True)
        (arc / "291226" / "AIR_Mysuru").mkdir(parents=True)
        (arc / "not_a_date").mkdir(parents=True)

        days = discover_archive_day_dirs(arc)
        self.assertEqual([ddmm for _, ddmm, _ in days], ["271226", "281226", "291226"])

    def test_collect_station_health_alerts_and_metrics(self) -> None:
        import json
        import os
        from app.modules.sync_jobs.health import collect_station_health, discover_archive_day_dirs

        arc = self.root / "fm_archive"
        tx_dir = self.root / "transcripts"
        web_dir = self.root / "web"
        pipe_cfg = self.root / "pipeline.yaml"
        pipe_cfg.write_text(
            "bulletin_windows:\n  AIR_Mysuru:\n    - [\"06:00\", \"06:15\"]\n  FM_Rainbow: []\n",
            encoding="utf-8",
        )

        # Create 3 recent days for AIR_Mysuru, today has 1 valid chunk + 1 corrupt (<100KB) chunk.
        now_utc = datetime(2026, 12, 29, 6, 30, tzinfo=timezone.utc)  # 12:00 IST
        for ddmm, wd in [("271226", "Sunday"), ("281226", "Monday"), ("291226", "Tuesday")]:
            st_dir = arc / "Week52" / f"{ddmm}_{wd}" / "AIR_Mysuru"
            st_dir.mkdir(parents=True)
            chunk = st_dir / f"{ddmm}_0600.m4a"
            chunk.write_bytes(b"0" * (120 * 1024))
            ts = now_utc.timestamp() - 600
            os.utime(chunk, (ts, ts))
        corrupt = arc / "Week52" / "291226_Tuesday" / "AIR_Mysuru" / "291226_0615.m4a"
        corrupt.write_bytes(b"tiny")
        os.utime(corrupt, (now_utc.timestamp() - 300, now_utc.timestamp() - 300))

        # FM_Rainbow has 1 healthy chunk today and no bulletins.
        rb_dir = arc / "Week52" / "291226_Tuesday" / "FM_Rainbow"
        rb_dir.mkdir(parents=True)
        rb_chunk = rb_dir / "291226_0600.m4a"
        rb_chunk.write_bytes(b"1" * (150 * 1024))
        os.utime(rb_chunk, (now_utc.timestamp() - 300, now_utc.timestamp() - 300))

        # Schedule JSON for AIR_Mysuru with 1 playable slot + 1 placeholder slot.
        (web_dir / "data").mkdir(parents=True)
        (web_dir / "data" / "AIR_Mysuru.json").write_text(
            json.dumps({
                "days": {
                    "2026-12-29": {
                        "slots": [
                            {"time": "06:00", "program": {"en": "Morning News"}, "archive_files": ["a.m4a"]},
                            {"time": "06:15", "program": {"en": "Broadcast (06:15)"}, "archive_files": []},
                        ]
                    }
                }
            }),
            encoding="utf-8",
        )

        day_dirs = discover_archive_day_dirs(arc)
        rows, alerts = collect_station_health(
            station_ids=["AIR_Mysuru", "FM_Rainbow"],
            archive_dir=arc,
            transcripts_dir=tx_dir,
            web_dir=web_dir,
            pipeline_config_path=pipe_cfg,
            day_dirs=day_dirs,
            now_utc=now_utc,
        )
        by_id = {r["station_id"]: r for r in rows}
        mys = by_id["AIR_Mysuru"]
        self.assertEqual(mys["recording"]["status"], "error")
        self.assertEqual(mys["recording"]["corrupt_chunks_today"], 1)
        self.assertEqual(mys["transcription"]["untranscribed_days"], 3)
        self.assertEqual(mys["transcription"]["status"], "error")
        self.assertEqual(mys["schedule"]["playable_coverage_pct"], 50)
        self.assertEqual(mys["schedule"]["placeholder_slots"], 1)
        self.assertEqual(mys["schedule"]["status"], "warn")

        rb = by_id["FM_Rainbow"]
        self.assertFalse(rb["has_bulletins"])
        self.assertEqual(rb["transcription"]["status"], "na")
        self.assertEqual(rb["recording"]["status"], "ok")

        cats = {(a["station_id"], a["category"]) for a in alerts}
        self.assertIn(("AIR_Mysuru", "recording"), cats)
        self.assertIn(("AIR_Mysuru", "transcription"), cats)
        self.assertIn(("AIR_Mysuru", "schedule"), cats)

    def test_oci_probe_parser_and_service_ttl_cache(self) -> None:
        from app.modules.sync_jobs.health import _parse_oci_probe_output

        raw = (
            "__WATCHER__\nactive\n"
            "__DISK__\n 180G  64G  65%\n"
            "__WAVS__\nAIR_Dharwad=3\nAIR_Mysuru=5\n"
            "__PROGRESS__\nStation      | Stage | Status\nAIR_Mysuru   | S2 EN | 50%\n"
        )
        parsed = _parse_oci_probe_output("colorcode-vm", raw)
        self.assertTrue(parsed["available"])
        self.assertTrue(parsed["watcher_active"])
        self.assertEqual(parsed["disk_free_gb"], 64.0)
        self.assertEqual(parsed["disk_used_pct"], 65.0)
        self.assertEqual(parsed["pending_wavs"]["total"], 8)
        self.assertIn("AIR_Mysuru", parsed["colab_progress"])

        # Missing OCI provider falls back cleanly
        fallback = self.service.get_oci_status(refresh=False)
        self.assertFalse(fallback["available"])

        # With injected OCI provider, TTL cache deduplicates calls unless refresh=True
        class _FakeOciProvider:
            def __init__(self) -> None:
                self.calls = 0

            def fetch_oci_status(self, config: SyncJobsConfig) -> dict[str, Any]:
                self.calls += 1
                return {"available": True, "ssh_host": config.ssh_host, "watcher_active": True}

        oci_prov = _FakeOciProvider()
        svc = SyncJobsService(
            repository=self.repo,
            runner=self.runner,
            colab_usage_provider=self.colab,
            system_status_provider=_FakeStatusProvider(),
            console_log_provider=FileSystemConsoleLogProvider(),
            config_provider=_StubConfigProvider(self.logs_dir),
            oci_status_provider=oci_prov,
        )
        r1 = svc.get_oci_status(refresh=False)
        r2 = svc.get_oci_status(refresh=False)
        r3 = svc.get_oci_status(refresh=True)
        self.assertFalse(r1["cached"])
        self.assertTrue(r2["cached"])
        self.assertFalse(r3["cached"])
        self.assertEqual(oci_prov.calls, 2)

    def test_scan_log_progress_tracks_stages_substages_and_skips(self) -> None:
        from app.modules.sync_jobs.providers import _scan_log_progress

        log_path = self.root / "job_progress.log"
        log_path.write_text(
            "\n".join([
                "stage: pull",
                "substage: pull.discover | Checking OCI dates",
                "substage: pull.transfer | 291226 (4 files)",
                "pull [291226] AIR_Mysuru: 2/4 0600_291226.m4a",
                "stage: pull_transcripts",
                "substage: pull_transcripts.rsync | Syncing .txt from OCI",
                "skipping prep: no newly pulled files overlap configured bulletin windows",
                "stage: colab",
                "[colab] Provisioning L4 runtime...",
                "17:48:23 [INFO] --- Stage 1: WAV -> Raw Kannada ASR ---",
                "17:52:21 [INFO] [stage2-en] AIR_Mysuru/291226_combined_kannada.txt",
                "stage: extract",
                "substage: extract.parse | Rebuilding station schedule JSONs",
                "substage: extract.combine | Merging 15-min chunks into 1-hour files",
            ]) + "\n",
            encoding="utf-8",
        )
        stages = ["pull", "pull_transcripts", "prep", "colab", "extract"]
        progress: dict[str, Any] = {
            "current_stage": "pull",
            "completed_stages": [],
            "skipped_stages": [],
            "current_substage": None,
            "completed_substages": [],
            "substage_detail": None,
        }
        pos, changed = _scan_log_progress(log_path, 0, stages, progress)
        self.assertTrue(changed)
        self.assertGreater(pos, 0)
        self.assertEqual(progress["current_stage"], "extract")
        self.assertEqual(progress["completed_stages"], ["pull", "pull_transcripts", "colab"])
        self.assertEqual(progress["skipped_stages"], ["prep"])
        self.assertEqual(progress["current_substage"], "extract.combine")
        self.assertIn("pull.discover", progress["completed_substages"])
        self.assertIn("pull.transfer", progress["completed_substages"])
        self.assertIn("pull_transcripts.rsync", progress["completed_substages"])
        self.assertIn("colab.asr", progress["completed_substages"])
        self.assertIn("colab.translate", progress["completed_substages"])
        self.assertIn("extract.parse", progress["completed_substages"])
        self.assertIn("1-hour", progress["substage_detail"])

    def test_service_restart_detection_conflict_and_armed_auto_restart(self) -> None:
        import os
        from app.modules.sync_jobs.health import detect_service_restart_pending

        fake_app = self.root / "app"
        fake_app.mkdir()
        mod_file = fake_app / "main.py"
        mod_file.write_text("# v1\n", encoding="utf-8")
        started_at = 1_700_000_000.0
        os.utime(mod_file, (started_at - 10, started_at - 10))
        res_clean = detect_service_restart_pending(fake_app, started_at)
        self.assertFalse(res_clean["pending"])

        os.utime(mod_file, (started_at + 10, started_at + 10))
        res_dirty = detect_service_restart_pending(fake_app, started_at)
        self.assertTrue(res_dirty["pending"])
        self.assertEqual(res_dirty["changed_count"], 1)
        self.assertIn("app/main.py", res_dirty["changed_files"])

        class _FakeRestarter:
            def __init__(self) -> None:
                self.calls = 0

            def restart_service(self) -> dict[str, Any]:
                self.calls += 1
                return {"restarting": True, "supported": True, "unit": "taranga.service"}

        captured_callbacks: list[Callable[[int, dict[str, Any]], None]] = []

        class _CapturingRunner(_FakeRunner):
            def launch(
                self,
                *,
                job_id: int,
                params: dict[str, Any],
                log_path: Path,
                on_update: Callable[[int, dict[str, Any]], None],
            ) -> int:
                captured_callbacks.append(on_update)
                return super().launch(job_id=job_id, params=params, log_path=log_path, on_update=on_update)

        restarter = _FakeRestarter()
        svc = SyncJobsService(
            repository=self.repo,
            runner=_CapturingRunner(),
            colab_usage_provider=self.colab,
            system_status_provider=_FakeStatusProvider(),
            console_log_provider=FileSystemConsoleLogProvider(),
            config_provider=_StubConfigProvider(self.logs_dir),
            service_restarter=restarter,
        )

        job = svc.start_sync_job({"stages": ["extract"], "apply": True})
        # Blocking restart without force/when_idle raises ConflictError
        with self.assertRaises(ConflictError):
            svc.restart_service(force=False, when_idle=False)

        # Arming when_idle succeeds and shows in system status
        armed = svc.restart_service(when_idle=True)
        self.assertTrue(armed["armed"])
        self.assertEqual(armed["waiting_for_job_id"], job["id"])
        self.assertTrue(svc.get_system_status()["service_restart"]["restart_after_job_armed"])

        # Cancelling disarms it
        cancelled = svc.cancel_armed_restart()
        self.assertTrue(cancelled["was_armed"])
        self.assertFalse(svc.get_system_status()["service_restart"]["restart_after_job_armed"])

        # Re-arm and complete the active job -> triggers restart automatically
        svc.restart_service(when_idle=True)
        captured_callbacks[0](job["id"], {"status": "succeeded", "exit_code": 0})
        self.assertEqual(restarter.calls, 1)


if __name__ == "__main__":
    unittest.main()
