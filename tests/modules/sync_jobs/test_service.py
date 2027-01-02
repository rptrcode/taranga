"""Unit tests for the pure SyncJobsService and interval/rotation scheduling."""

from __future__ import annotations

from datetime import datetime, timezone
import json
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
    def test_eta_logs_are_recorded_from_runner_lifecycle_without_page_polling(self) -> None:
        params = self.service._normalize_job_params(
            {"stages": ["extract"], "date_mode": "all", "apply": True},
            "T4",
            datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc),
        )
        self.repo.create_job(
            title="past", triggered_by="manual", schedule_id=None, params=params,
            log_path=str(self.logs_dir / "job_90.log"), created_at="2027-01-01T00:00:00+00:00",
        )
        past = self.repo.list_jobs()[0]
        self.repo.update_job(
            past.id,
            status="succeeded",
            started_at="2027-01-01T00:00:00+00:00",
            finished_at="2027-01-01T00:10:00+00:00",
        )
        callbacks: list[Callable[[int, dict[str, Any]], None]] = []

        class _CapturingRunner(_FakeRunner):
            def launch(self, *, job_id: int, params: dict[str, Any], log_path: Path,
                       on_update: Callable[[int, dict[str, Any]], None]) -> int:
                callbacks.append(on_update)
                return super().launch(job_id=job_id, params=params, log_path=log_path, on_update=on_update)

        self.service._runner = _CapturingRunner()
        with self.assertLogs("app.modules.sync_jobs.eta", level="INFO") as captured:
            job = self.service.start_sync_job(
                params,
                now=datetime(2027, 1, 1, 1, 0, tzinfo=timezone.utc),
            )
            callbacks[0](job["id"], {
                "status": "succeeded",
                "started_at": "2027-01-01T01:00:00+00:00",
                "finished_at": "2027-01-01T01:12:00+00:00",
                "exit_code": 0,
            })
        self.assertTrue(any("sync_eta_observation" in line for line in captured.output))
        result = next(line for line in captured.output if "sync_eta_result" in line)
        self.assertIn('"predicted_total_seconds":600', result)
        self.assertIn('"actual_total_seconds":720', result)

    def test_host_job_ids_wrap_after_999(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = SyncJobsRepository(Path(tmp) / "state.json")
            repo._store.mutate(lambda state: state.update({"next_job_id": 999}))  # noqa: SLF001
            first_job = repo.create_job(
                title="first", triggered_by="manual", schedule_id=None, params={},
                log_path="first.log", created_at="2027-02-03T10:00:00+00:00",
            )
            job = repo.create_job(
                title="local", triggered_by="manual", schedule_id=None, params={},
                log_path="job.log", created_at="2027-02-03T10:01:00+00:00",
            )
            self.assertEqual((first_job.id, job.id), (999, 1))

    def test_checked_in_config_defaults_to_t4_and_local_stages(self) -> None:
        project_root = Path(__file__).resolve().parents[3]
        cfg = YamlSyncConfigProvider(project_root / "config/sync_jobs.yaml").get_config()
        self.assertEqual(cfg.default_gpu, "T4")
        self.assertEqual(cfg.default_stages, ("pull", "pull_transcripts", "extract"))
        self.assertEqual(cfg.today_live_sync["today_min_age_min"], 20)
        self.assertEqual(cfg.log_max_age_days, 7)
        self.assertEqual(cfg.log_cleanup_interval_days, 7)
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

        # Schedule JSON with a legacy placeholder and an unmatched archived recording slot.
        (web_dir / "data").mkdir(parents=True)
        (web_dir / "data" / "AIR_Mysuru.json").write_text(
            json.dumps({
                "days": {
                    "2026-12-29": {
                        "slots": [
                            {"time": "06:00", "program": {"en": "Morning News"}, "archive_files": ["a.m4a"]},
                            {"time": "06:15", "program": {"en": "Broadcast (06:15)"}, "archive_files": []},
                            {
                                "time": "06:30",
                                "program": {"en": "Recorded Broadcast"},
                                "unscheduled": True,
                                "archive_files": ["b.m4a", "c.m4a"],
                            },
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
        self.assertEqual(mys["schedule"]["playable_coverage_pct"], 67)
        self.assertEqual(mys["schedule"]["placeholder_slots"], 2)
        self.assertEqual(mys["schedule"]["status"], "warn")

        rb = by_id["FM_Rainbow"]
        self.assertFalse(rb["has_bulletins"])
        self.assertEqual(rb["transcription"]["status"], "na")
        self.assertEqual(rb["recording"]["status"], "ok")

        cats = {(a["station_id"], a["category"]) for a in alerts}
        self.assertIn(("AIR_Mysuru", "recording"), cats)
        self.assertIn(("AIR_Mysuru", "transcription"), cats)
        self.assertIn(("AIR_Mysuru", "schedule"), cats)
        schedule_alert = next(a for a in alerts if a["station_id"] == "AIR_Mysuru" and a["category"] == "schedule")
        self.assertIn("2 schedule slots have no matching program entry", schedule_alert["message"])
        self.assertIn("06:15", schedule_alert["message"])
        self.assertIn("06:30 (2 archived files)", schedule_alert["message"])
        self.assertEqual(schedule_alert["severity"], "minor_warning")
        recording_alert = next(a for a in alerts if a["station_id"] == "AIR_Mysuru" and a["category"] == "recording")
        self.assertEqual(recording_alert["severity"], "major_error")
        transcription_alert = next(a for a in alerts if a["station_id"] == "AIR_Mysuru" and a["category"] == "transcription")
        self.assertEqual(transcription_alert["severity"], "major_warning")

    def test_oci_probe_parser_and_service_ttl_cache(self) -> None:
        from app.modules.sync_jobs.health import _parse_oci_probe_output

        raw = (
            "__WATCHER__\nactive\n"
            "__DISK__\n 180G  64G  65%\n"
            "__WAVS__\nAIR_Dharwad=3\nAIR_Mysuru=5\n"
            "__PROGRESS__\n"
            "Colab GPU: T4 | Session: taranga-test | Status: Batch 3/5 | Batches: 2/5 | Updated: 2027-01-01 09:04:14\n"
            "Station       | WAVs | Stage       | Progress                         | Elapsed | Status\n"
            "AIR_Dharwad   | 1    | Done        | 1/1                              | 14m16s  | OK\n"
            "AIR_Mangaluru | 1    | Stage 3 CLN | 2/2 · 1/1186 tok (0.0 tok/s)    | 5m00s   | Running\n"
            "AIR_Raichur   | 2    | Queued      | -                                | -       | Pending\n"
            "__SESSION__\n{\"session_name\": \"taranga-test\", \"started_at\": 1798558000.0}\n"
            "__CONFIG__\n{\"watcher\": {\"drain_interval_minutes\": 60}, \"colab\": {\"default_gpu\": \"T4\"}}\n"
            "__ACTIVITY__\n[colab] Batch 1/4: uploading WAV 1/1\n"
            "2027-01-01T09:04:14+00:00 [watch] watcher ready\n"
            "[INFO] --- Stage 2: English ---\n"
            "[DEBG] [HEARTBT ] 2/2 (bs=2) | 200/1000 tok (4.0 tok/s) | vram=8.8G\n"
        )
        parsed = _parse_oci_probe_output("colorcode-vm", raw)
        self.assertTrue(parsed["available"])
        self.assertTrue(parsed["watcher_active"])
        self.assertEqual(parsed["disk_free_gb"], 64.0)
        self.assertEqual(parsed["disk_used_pct"], 65.0)
        self.assertEqual(parsed["pending_wavs"]["total"], 8)
        self.assertIn("AIR_Raichur", parsed["colab_progress"])
        self.assertEqual(parsed["colab_session"]["session_name"], "taranga-test")
        self.assertEqual(parsed["pending_wavs"]["by_station"], [
            {"station": "AIR_Dharwad", "count": 3},
            {"station": "AIR_Mysuru", "count": 5},
        ])
        self.assertEqual(parsed["pipeline_config"]["watcher"]["drain_interval_minutes"], 60)
        self.assertEqual(len(parsed["colab_activity"]), 4)
        self.assertIn("Batch 1/4", parsed["colab_activity"][0])
        self.assertEqual(parsed["colab_activity"][1], "2027-01-01 14:34:14 IST [watch] watcher ready")
        self.assertEqual(parsed["colab_live"]["batch"], 3)
        self.assertEqual(parsed["colab_live"]["progress_pct"], 40)
        self.assertEqual(parsed["colab_live"]["active_station"], "AIR_Mangaluru")
        self.assertEqual(parsed["colab_live"]["stage"], "Stage 3 CLN")
        self.assertEqual(parsed["colab_live"]["sample_files"], 1)
        self.assertEqual(parsed["colab_live"]["pending_files"], 2)
        self.assertEqual(parsed["colab_live"]["current_batch_eta_seconds"], 200)
        self.assertEqual(parsed["colab_live"]["remaining_seconds"], 2268)

        from app.modules.sync_jobs.health import _parse_colab_live_eta

        fractional_rate = _parse_colab_live_eta(
            "Colab GPU: T4 | Status: Batch 1/1 | Batches: 0/1\n"
            "AIR_Dharwad | 1 | Stage 2 | 1/1 | 1m00s | Running",
            ["[DEBG] [HEARTBT ] 1/1 | 0/10 tok (3.2 tok/s)"],
        )
        self.assertIsNotNone(fractional_rate)
        self.assertEqual(fractional_rate["current_batch_eta_seconds"], 4)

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

    def test_progress_parser_extracts_dynamic_stage_metrics_and_multibatch_uploads(self) -> None:
        from app.modules.sync_jobs.progress_parser import parse_job_log_progress

        log_path = self.root / "job_colab_dynamic.log"
        log_path.write_text(
            "\n".join([
                "stage: pull",
                "pull 291226: 48 file(s) across 2 station(s) (streams=2)",
                "pull [291226] AIR_Hospet: starting (24 file(s))",
                "pull [291226] AIR_Hospet: done (12 file(s))",
                "pull [291226] AIR_Mysuru: starting (24 file(s))",
                "pull [291226] AIR_Mysuru: done (10 file(s))",
                "pull complete: 22 files (2 overlapping bulletin windows)",
                "stage: prep",
                "substage: prep.transcode | Converting 9 file(s) to 16kHz WAV",
                "prep [9/9] AIR_Hospet/291226_1800_291226_16k.wav (slice=540s+360s)",
                "prep complete: 9 WAV(s) prepared",
                "stage: colab",
                "[colab] Provisioning T4 runtime (session=taranga-20261229-161301)...",
                "[colab] Session READY.",
                "[colab] Batch 1/2: uploading metadata (7 files, 19 KB) + 9 WAV(s) individually (stations=['AIR_Hospet'], dates=['281226', '291226'])",
                "[colab] Batch 1/2: uploading WAV 5/9 (AIR_Hospet/241226_1800_241226_16k.wav, 12.0 MB)",
                "21:48:32 [INFO] --- Stage 1: WAV -> Raw Kannada ASR ---",
                "21:48:32 [INFO] Stage 1 discovered 9 .wav file(s).",
                "21:50:41 [DEBG] [HEARTBT ] ASR segs=1-16/195 (bs=16) | 313 tok (10.4 tok/s) | vram=4.6G | 30.1s",
                "21:51:00 [DEBG] [S1/4 ASR] 9/9 | 12.2s | tot=2m | done=9/9 pend=0 fail=0",
                "BATCH_DONE /content/results_1.tar.gz",
                "[colab] Downloaded '/content/results_1.tar.gz' to '/tmp/results_1.tar.gz'",
                "[colab] Batch 2/2: uploading metadata (5 files, 11 KB) + 4 WAV(s) individually (stations=['AIR_Mysuru'], dates=['291226'])",
                "[colab] Batch 2/2: uploading WAV 2/4 (AIR_Mysuru/291226_0600_291226_16k.wav, 10.4 MB)",
            ]) + "\n",
            encoding="utf-8",
        )
        parsed = parse_job_log_progress(log_path, ["extract", "colab", "prep", "pull"])
        metrics = parsed["stage_metrics"]

        self.assertEqual(metrics["pull"]["files_done"], 22)
        self.assertEqual(metrics["pull"]["stations"], ["AIR_Hospet", "AIR_Mysuru"])
        self.assertEqual(metrics["prep"]["files_done"], 9)
        self.assertIn("Hospet", metrics["prep"]["summary"])

        colab = metrics["colab"]
        self.assertEqual(colab["gpu"], "T4")
        self.assertEqual(colab["batch"], 2)
        self.assertEqual(colab["batch_total"], 2)
        self.assertEqual(colab["files_done"], 2)
        self.assertEqual(colab["files_total"], 4)
        self.assertEqual(colab["active_stations"], ["AIR_Mysuru"])
        self.assertIn("AIR_Hospet", colab["stations"])
        self.assertIn("AIR_Mysuru", colab["stations"])
        self.assertEqual(colab["substages"]["colab.provision"]["done"], 2)
        self.assertEqual(colab["substages"]["colab.provision"]["total"], 4)
        self.assertEqual(colab["substages"]["colab.provision"]["meta_files"], 5)
        self.assertEqual(parsed["current_substage"], "colab.provision")
        # Downstream batch substages should reset when Batch 2 starts uploading
        self.assertNotIn("colab.asr", parsed["completed_substages"])
        self.assertNotIn("colab.download", parsed["completed_substages"])

    def test_repository_persists_substage_and_stage_metrics_and_hydrates_legacy_logs(self) -> None:
        job = self.service.start_sync_job({"stages": ["extract", "pull", "prep"], "apply": True})
        # Canonical execution order enforced
        self.assertEqual(job["params"]["stages"], ["pull", "prep", "extract"])

        updated = self.repo.update_job(
            job["id"],
            current_stage="prep",
            completed_stages=["pull"],
            skipped_stages=[],
            current_substage="prep.transcode",
            completed_substages=["prep.scan"],
            substage_detail="Converting 3 file(s) to 16kHz WAV",
            stage_metrics={"prep": {"summary": "2/3 WAVs", "stations": ["AIR_Hospet"]}},
        )
        self.assertIsNotNone(updated)
        fetched = self.service.get_job(job["id"])
        self.assertEqual(fetched["current_substage"], "prep.transcode")
        self.assertEqual(fetched["completed_substages"], ["prep.scan"])
        self.assertEqual(fetched["stage_metrics"]["prep"]["summary"], "2/3 WAVs")

        # Legacy job with empty stage_metrics hydrates dynamically from log_path
        log_path = self.root / "logs" / "job_legacy.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.write_text(
            "stage: extract\nextract complete: 11 stations, 30 days, 1200 slots\n",
            encoding="utf-8",
        )
        legacy = self.repo.create_job(
            title="Legacy Job",
            triggered_by="manual",
            schedule_id=None,
            params={"stages": ["extract"]},
            log_path=str(log_path),
            created_at="2026-12-29T00:00:00+00:00",
        )
        self.repo.update_job(legacy.id, status="succeeded")
        hydrated = self.service.get_job(legacy.id)
        self.assertEqual(hydrated["stage_metrics"]["extract"]["summary"], "11 stns · 1.2k slots")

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

    def test_oci_probe_parses_shravana_capture_and_public_summary_redacts_details(self) -> None:
        from app.modules.sync_jobs.health import _parse_oci_probe_output

        stdout = (
            "__NOW__\n1798530620\n"
            "__WATCHER__\nactive\n"
            "__SHRAVANA__\nshravana=active\nchromium=active\n"
            "__FFMPEG__\n"
            "2334727 392 ffmpeg -i https://x/1.m3u8 ../fm_archive/291226/AIR_Mysuru/%H%M_%d%m%y.m4a\n"
            "2335761 349 ffmpeg -i https://x/2.m3u8 ../fm_archive/291226/Amrutvarshini/%H%M_%d%m%y.m4a\n"
            "2336000 500 ffmpeg -i https://x/3.m3u8 ../fm_archive/291226/AIR_Dharwad/%H%M_%d%m%y.m4a\n"
            "__CAPTURE_FILES__\n"
            "AIR_Mysuru|1798530610.0|2359340|1315_291226.m4a\n"
            "Amrutvarshini|1798530605.0|2100000|1315_291226.m4a\n"
            "AIR_Dharwad|1798530300.0|1024000|1300_291226.m4a\n"
            "AIR_Hospet|1798530100.0|512000|1300_291226.m4a\n"
            "__DISK__\n200G 120G 40%\n"
            "__WAVS__\nAIR_Mysuru=2\n"
            "__PROGRESS__\n"
        )
        parsed = _parse_oci_probe_output("colorcode-vm", stdout)
        cap = parsed["capture"]
        self.assertTrue(cap["shravana_active"])
        self.assertTrue(cap["chromium_active"])
        self.assertEqual(cap["capturing_count"], 2)
        self.assertEqual(cap["stalled_count"], 1)
        self.assertEqual(cap["offline_count"], 1)
        self.assertEqual(cap["total_stations"], 4)

        # Offline -> stalled -> capturing ordering + Amrutvarshini alias normalization
        self.assertEqual([s["station_id"] for s in cap["stations"]], ["AIR_Hospet", "AIR_Dharwad", "AIR_Mysuru", "FM_Amrutvarshini"])
        self.assertEqual([s["status"] for s in cap["stations"]], ["offline", "stalled", "capturing", "capturing"])

        class _StubOciProvider:
            def fetch_oci_status(self, _cfg):
                return parsed

        svc = SyncJobsService(
            repository=self.repo,
            runner=_FakeRunner(),
            colab_usage_provider=_FakeColabProvider(),
            system_status_provider=_FakeStatusProvider(),
            console_log_provider=FileSystemConsoleLogProvider(),
            config_provider=_StubConfigProvider(self.logs_dir),
            oci_status_provider=_StubOciProvider(),
        )
        summary = svc.get_public_capture_summary()
        self.assertEqual(summary["capturing_count"], 2)
        self.assertEqual(summary["total_stations"], 4)
        self.assertTrue(summary["shravana_active"])
        self.assertNotIn("ssh_host", summary)
        self.assertNotIn("stations", summary)

    def test_oci_probe_merges_freshest_file_and_flags_missing_file_after_grace(self) -> None:
        from unittest.mock import patch

        from app.modules.sync_jobs.health import SshOciStatusProvider, _parse_oci_probe_output

        stdout = (
            "__NOW__\n1798558667\n"
            "__WATCHER__\nactive\n"
            "__SHRAVANA__\nshravana=active\nchromium=active\n"
            "__FFMPEG__\n"
            "2335761 500 ffmpeg -i https://x/1.m3u8 ../fm_archive/291226/Amrutvarshini/%H%M_%d%m%y.m4a\n"
            "2336000 500 ffmpeg -i https://x/2.m3u8 ../fm_archive/291226/AIR_Mysuru/%H%M_%d%m%y.m4a\n"
            "2336001 45 ffmpeg station=AIR_Dharwad\n"
            "__CAPTURE_FILES__\n"
            "FM_Amrutvarshini|1798558660.0|3670060|2100_291226.m4a\n"
            "Amrutvarshini|1798558000.0|1000000|2045_291226.m4a\n"
            "AIR_Mysuru|||\n"
            "AIR_Dharwad|||\n"
            "__DISK__\n200G 120G 40%\n"
            "__WAVS__\n"
            "__PROGRESS__\n"
        )
        parsed = _parse_oci_probe_output("colorcode-vm", stdout)
        by_station = {s["station_id"]: s for s in parsed["capture"]["stations"]}
        # Keeps fresher 2100_291226.m4a instead of older aliased entry
        self.assertEqual(by_station["FM_Amrutvarshini"]["status"], "capturing")
        self.assertEqual(by_station["FM_Amrutvarshini"]["latest_file"], "2100_291226.m4a")
        # Long-running ffmpeg with no segment file is stalled; fresh worker within grace stays capturing
        self.assertEqual(by_station["AIR_Mysuru"]["status"], "stalled")
        self.assertEqual(by_station["AIR_Dharwad"]["status"], "capturing")

        # Verify remote probe sorts DDMMYY folders by parsed YYMMDD calendar date, not directory mtime
        captured_cmd: list[str] = []

        class _Proc:
            returncode = 0
            stdout = "__NOW__\n1798558667\n"
            stderr = ""

        def _fake_run(cmd, **_kwargs):
            captured_cmd.extend(cmd)
            return _Proc()

        with patch("app.modules.sync_jobs.health.subprocess.run", side_effect=_fake_run):
            SshOciStatusProvider().fetch_oci_status(_StubConfigProvider(self.logs_dir).get_config())
        remote_script = captured_cmd[-1]
        self.assertNotIn("ls -1dt", remote_script)
        self.assertIn("substr(b,5,2), substr(b,3,2), substr(b,1,2)", remote_script)
        self.assertIn("colab_lease.json", remote_script)
        self.assertIn("max_batch_wavs", remote_script)
        self.assertIn("journalctl -u taranga-oci-watcher.service", remote_script)
        self.assertIn("--no-pager -o short-iso", remote_script)
        self.assertNotIn("ps -eo pid=,etimes=,args=", remote_script)
        self.assertIn("ps -p \"$pid\" -o etimes=", remote_script)
        self.assertIn("ffmpeg station=%s", remote_script)
        self.assertIn("oci_run_*.jsonl", remote_script)
        self.assertIn("def select_events(events):", remote_script)
        self.assertIn("events[-100:]", remote_script)
        self.assertIn("starting Colab drain for", remote_script)

    def test_legacy_oci_run_ids_are_shortened_in_status_response(self) -> None:
        from app.modules.sync_jobs.health import _parse_oci_probe_output

        legacy_id = 179878576007902
        run_events = [
            {"event": "started", "id": legacy_id, "started_at": "2027-01-01T12:12:40+05:30"},
            {"event": "log", "at": "2027-01-01T12:12:40.100+05:30", "line": f"[watch] starting OCI run #{legacy_id}"},
            {"event": "finished", "id": legacy_id, "status": "succeeded", "finished_at": "2027-01-01T12:15:00+05:30"},
        ]
        parsed = _parse_oci_probe_output("colorcode-vm", f"__OCI_RUNS__\n{json.dumps([run_events])}\n")
        self.assertGreaterEqual(parsed["oci_runs"][0]["id"], 1001)
        self.assertLessEqual(parsed["oci_runs"][0]["id"], 1999)
        self.assertTrue(parsed["oci_runs"][0]["logs"][0].startswith("[2027-01-01 12:12:40 IST] "))
        self.assertIn(f"#{parsed['oci_runs'][0]['id']}", parsed["oci_runs"][0]["logs"][0])
        self.assertNotIn(str(legacy_id), parsed["oci_runs"][0]["logs"][0])


if __name__ == "__main__":
    unittest.main()
