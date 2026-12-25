"""Unit tests for #24 event-driven sleep & push upgrades."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.modules.auth.service import PresenceService
from app.modules.sync_jobs.models import SyncScheduleRecord
from app.modules.sync_jobs.service import SyncJobsService


class _DummyRepo:
    def __init__(self, schedules: list[SyncScheduleRecord] | None = None) -> None:
        self._schedules = list(schedules or [])
        self._next_id = 1

    def list_schedules(self) -> list[SyncScheduleRecord]:
        return list(self._schedules)

    def create_schedule(self, **kwargs: Any) -> SyncScheduleRecord:
        rec = SyncScheduleRecord(
            id=self._next_id,
            name=kwargs["name"],
            enabled=kwargs["enabled"],
            cadence=kwargs["cadence"],
            time_hhmm=kwargs["time_hhmm"],
            weekday=kwargs["weekday"],
            interval_minutes=kwargs["interval_minutes"],
            window_start_hhmm=kwargs["window_start_hhmm"],
            window_end_hhmm=kwargs["window_end_hhmm"],
            rotate_stations=kwargs["rotate_stations"],
            rotation_index=kwargs["rotation_index"],
            params=kwargs["params"],
            next_run_at=kwargs["next_run_at"],
            last_run_at=None,
            last_job_id=None,
            created_at=kwargs["now_iso"],
            updated_at=kwargs["now_iso"],
        )
        self._next_id += 1
        self._schedules.append(rec)
        return rec

    def delete_schedule(self, schedule_id: int) -> bool:
        before = len(self._schedules)
        self._schedules = [s for s in self._schedules if s.id != schedule_id]
        return len(self._schedules) < before


class _DummyConfigProvider:
    def get_config(self) -> Any:
        class _Cfg:
            scheduler_poll_interval_seconds = 15.0
            colab_usage_ttl_seconds = 60.0
            default_stages = ["prep"]
            default_gpu = "L4"
            default_date_mode = "last_days"
            default_last_days = 1
            default_station_ids: list[str] = []

        return _Cfg()


def test_seconds_until_next_due_and_schedule_change_callback() -> None:
    now = datetime(2026, 12, 25, 10, 0, 0, tzinfo=timezone.utc)
    due_in_120 = (now + timedelta(seconds=120)).isoformat()
    due_in_300 = (now + timedelta(seconds=300)).isoformat()

    repo = _DummyRepo(
        schedules=[
            SyncScheduleRecord(
                id=1,
                name="disabled",
                enabled=False,
                cadence="daily",
                time_hhmm="10:01",
                weekday=None,
                interval_minutes=None,
                window_start_hhmm=None,
                window_end_hhmm=None,
                rotate_stations=False,
                rotation_index=0,
                params={},
                next_run_at=(now + timedelta(seconds=10)).isoformat(),
                last_run_at=None,
                last_job_id=None,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
            ),
            SyncScheduleRecord(
                id=2,
                name="later",
                enabled=True,
                cadence="daily",
                time_hhmm="10:05",
                weekday=None,
                interval_minutes=None,
                window_start_hhmm=None,
                window_end_hhmm=None,
                rotate_stations=False,
                rotation_index=0,
                params={},
                next_run_at=due_in_300,
                last_run_at=None,
                last_job_id=None,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
            ),
            SyncScheduleRecord(
                id=3,
                name="sooner",
                enabled=True,
                cadence="daily",
                time_hhmm="10:02",
                weekday=None,
                interval_minutes=None,
                window_start_hhmm=None,
                window_end_hhmm=None,
                rotate_stations=False,
                rotation_index=0,
                params={},
                next_run_at=due_in_120,
                last_run_at=None,
                last_job_id=None,
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
            ),
        ]
    )

    woke = 0

    def _on_change() -> None:
        nonlocal woke
        woke += 1

    svc = SyncJobsService(
        repository=repo,  # type: ignore[arg-type]
        runner=None,  # type: ignore[arg-type]
        colab_usage_provider=None,  # type: ignore[arg-type]
        system_status_provider=None,  # type: ignore[arg-type]
        console_log_provider=None,  # type: ignore[arg-type]
        config_provider=_DummyConfigProvider(),  # type: ignore[arg-type]
        on_schedule_change=_on_change,
    )

    assert svc.seconds_until_next_due(now=now) == 120.0
    svc.delete_schedule(3)
    assert woke == 1
    assert svc.seconds_until_next_due(now=now) == 300.0
    svc.delete_schedule(2)
    assert woke == 2
    assert svc.seconds_until_next_due(now=now) is None


def test_presence_service_fires_on_listener_active_zero_to_positive() -> None:
    class _DummyNames:
        def list_names(self) -> dict[str, str]:
            return {}

    class _DummyValidator:
        def validate(self, raw_path: str) -> str | None:
            return raw_path

    class _DummyStations:
        def get_station_ids(self) -> set[str]:
            return {"AIR_Mysuru"}

    woke = 0

    def _on_active() -> None:
        nonlocal woke
        woke += 1

    svc = PresenceService(
        listener_names=_DummyNames(),  # type: ignore[arg-type]
        archive_validator=_DummyValidator(),  # type: ignore[arg-type]
        station_ids_provider=_DummyStations(),  # type: ignore[arg-type]
        on_listener_active=_on_active,
    )

    # Idle page open does not wake
    svc.update_presence(browser_id="b1", window_id="w1", is_page=True, playing=False)
    assert woke == 0

    # Transition 0 -> 1 playing wakes once
    svc.update_presence(browser_id="b1", window_id="w1", is_page=True, playing=True)
    assert woke == 1

    # Second heartbeat while already >0 does not wake again
    svc.update_presence(browser_id="b2", window_id="w2", is_page=True, playing=True)
    assert woke == 1

    # After all listeners stop, next 0 -> 1 wakes again
    svc.update_presence(browser_id="b1", window_id="w1", is_page=True, playing=False, closed=True)
    svc.update_presence(browser_id="b2", window_id="w2", is_page=True, playing=False, closed=True)
    svc.update_presence(browser_id="b3", window_id="w3", is_page=True, playing=True)
    assert woke == 2
