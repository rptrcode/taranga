"""Accuracy checks for host sync ETA snapshots and completed-run comparisons."""

from datetime import datetime, timedelta, timezone
import unittest

from app.modules.sync_jobs.eta import estimate_sync_job, record_job_eta, record_oci_eta
from app.modules.sync_jobs.models import SyncJobRecord


def _job(job_id: int, *, status: str, triggered_by: str = "manual", started: str | None = None,
         finished: str | None = None, duration: int = 600) -> SyncJobRecord:
    start = started or "2027-01-01T00:00:00+00:00"
    finish = finished or (datetime.fromisoformat(start) + timedelta(seconds=duration)).isoformat()
    return SyncJobRecord(
        id=job_id, title="sync", status=status, triggered_by=triggered_by, schedule_id=None,
        params={"stages": ["pull", "extract"], "date_mode": "last_days", "last_days": 2,
                "stations": ["AIR_Mysuru"]}, current_stage=None, completed_stages=[], log_path="",
        pid=None, exit_code=None, summary_text=None, created_at=start, started_at=start,
        finished_at=finish if status in {"succeeded", "failed", "cancelled"} else None,
        stage_metrics={"pull": {"files_total": 20}},
    )


class SyncEtaTests(unittest.TestCase):
    def test_history_is_separated_for_manual_and_daily_jobs(self) -> None:
        completed = _job(1, status="succeeded", duration=600)
        manual = _job(2, status="running", started="2027-01-01T00:05:00+00:00")
        daily = _job(3, status="running", triggered_by="schedule:7", started="2027-01-01T00:05:00+00:00")
        self.assertEqual(estimate_sync_job(manual, [completed], datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc))["total_seconds"], 600)
        self.assertIsNone(estimate_sync_job(daily, [completed], datetime(2027, 1, 1, 0, 5, tzinfo=timezone.utc)))

    def test_observations_are_throttled_and_final_result_reports_error(self) -> None:
        history = [_job(1, status="succeeded", duration=600)]
        active = _job(2, status="running", started="2027-01-01T00:00:00+00:00")
        observations: dict[int, dict[str, object]] = {}
        completed: set[int] = set()
        with self.assertLogs("app.modules.sync_jobs.eta", level="INFO") as captured:
            record_job_eta(active, history, datetime(2027, 1, 1, 0, 1, tzinfo=timezone.utc), observations, completed)
            record_job_eta(active, history, datetime(2027, 1, 1, 0, 1, 30, tzinfo=timezone.utc), observations, completed)
            finished = _job(2, status="succeeded", started="2027-01-01T00:00:00+00:00", duration=720)
            record_job_eta(finished, history + [finished], datetime(2027, 1, 1, 0, 12, tzinfo=timezone.utc), observations, completed)
            record_job_eta(finished, history + [finished], datetime(2027, 1, 1, 0, 13, tzinfo=timezone.utc), observations, completed)
        self.assertEqual(sum("sync_eta_observation" in line for line in captured.output), 1)
        result = next(line for line in captured.output if "sync_eta_result" in line)
        self.assertIn('"predicted_total_seconds":600', result)
        self.assertIn('"actual_total_seconds":720', result)
        self.assertIn('"error_percent":-16.7', result)

    def test_oci_live_projection_is_logged_and_compared_with_completed_run(self) -> None:
        now = datetime(2027, 1, 1, 0, 2, tzinfo=timezone.utc)
        observations: dict[int, dict[str, object]] = {}
        completed: set[int] = set()
        current = {"id": 1002, "status": "running", "started_at": "2027-01-01T00:00:00+00:00",
                   "pending_wavs": 8, "recombine_targets": 0}
        with self.assertLogs("app.modules.sync_jobs.eta", level="INFO") as captured:
            record_oci_eta({"oci_runs": [current], "colab_live": {"remaining_seconds": 300, "sample_files": 2}},
                           now, observations, completed)
            finished = {**current, "status": "succeeded", "finished_at": "2027-01-01T00:10:00+00:00"}
            record_oci_eta({"oci_runs": [finished]}, datetime(2027, 1, 1, 0, 10, tzinfo=timezone.utc),
                           observations, completed)
        self.assertIn('"total_seconds":420', captured.output[0])
        self.assertIn('"actual_total_seconds":600', captured.output[1])
        self.assertIn('"error_seconds":-180', captured.output[1])


if __name__ == "__main__":
    unittest.main()
