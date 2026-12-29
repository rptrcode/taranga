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
    def test_checked_in_config_defaults_to_l4_and_local_stages(self) -> None:
        project_root = Path(__file__).resolve().parents[3]
        cfg = YamlSyncConfigProvider(project_root / "config/sync_jobs.yaml").get_config()
        self.assertEqual(cfg.default_gpu, "L4")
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


if __name__ == "__main__":
    unittest.main()
