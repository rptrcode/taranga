"""Integration tests for the reminders FastAPI router and HTTP-only CLI."""

from __future__ import annotations

from pathlib import Path

from click.testing import CliRunner
from tests.support.asgi_client import TestClient

from app.cli.main import create_cli
from app.core.config import AppConfig
from app.main import create_app


def _build_test_app(tmp_path: Path):
    cfg = AppConfig.from_env(
        base_dir=tmp_path,
        web_dir=tmp_path / "web",
        archive_dir=tmp_path / "archive",
        transcripts_dir=tmp_path / "transcripts",
        db_path=tmp_path / "web" / "tags.db",
        state_dir=tmp_path / "web" / "state",
    )
    return create_app(cfg, enable_scheduler=False)


def test_reminders_crud_and_ics_endpoints(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)
    with TestClient(app) as client:
        # Initially empty
        res = client.get("/api/reminders")
        assert res.status_code == 200
        body = res.json()
        assert body["count"] == 0
        assert body["feed_url"].endswith("/feeds/reminders.ics")
        assert body["webcal_url"].startswith("webcal://")

        # Create a recurring weekly reminder (open without admin login)
        create_res = client.post(
            "/api/reminders",
            json={
                "station_id": "mysuru",
                "station_name": "Mysuru",
                "program_en": "Morning News",
                "schedule_date": "2026-12-27",
                "slot_time": "08:00",
                "duration_minutes": 15,
                "repeat_type": "weekly",
                "repeat_days": ["MO", "FR"],
                "lead_minutes": 5,
            },
        )
        assert create_res.status_code == 201
        created = create_res.json()["reminder"]
        rid = created["id"]
        assert created["repeat_type"] == "weekly"
        assert created["repeat_days"] == ["MO", "FR"]
        assert created["sequence"] == 0
        assert created["ics_url"].endswith(f"/api/reminders/{rid}.ics")
        assert "calendar.google.com" in created["google_calendar_url"]

        # Single .ics download
        single_ics = client.get(f"/api/reminders/{rid}.ics")
        assert single_ics.status_code == 200
        assert "text/calendar" in single_ics.headers["content-type"]
        assert "RRULE:FREQ=WEEKLY;BYDAY=MO,FR" in single_ics.text
        assert "TRIGGER:-PT5M" in single_ics.text

        # Live subscribable feed includes enabled reminder
        feed_res = client.get("/feeds/reminders.ics")
        assert feed_res.status_code == 200
        assert "Morning News" in feed_res.text

        # Update pauses reminder and bumps SEQUENCE
        upd_res = client.put(
            f"/api/reminders/{rid}",
            json={"enabled": False, "lead_minutes": 15},
        )
        assert upd_res.status_code == 200
        updated = upd_res.json()["reminder"]
        assert updated["enabled"] is False
        assert updated["sequence"] == 1
        assert updated["lead_minutes"] == 15

        # Paused reminder is excluded from live feed
        paused_feed = client.get("/feeds/reminders.ics")
        assert paused_feed.status_code == 200
        assert "BEGIN:VEVENT" not in paused_feed.text

        # Delete reminder
        del_res = client.delete(f"/api/reminders/{rid}")
        assert del_res.status_code == 200
        assert del_res.json()["deleted_id"] == rid
        assert del_res.json()["count"] == 0


def test_reminders_validation_errors(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)
    with TestClient(app) as client:
        bad_time = client.post(
            "/api/reminders",
            json={
                "station_id": "mysuru",
                "schedule_date": "2026-12-27",
                "slot_time": "25:99",
            },
        )
        assert bad_time.status_code == 400

        bad_until = client.post(
            "/api/reminders",
            json={
                "station_id": "mysuru",
                "schedule_date": "2026-12-27",
                "slot_time": "08:00",
                "repeat_type": "daily",
                "repeat_until": "2026-12-20",
            },
        )
        assert bad_until.status_code == 400


def test_reminders_http_cli_commands(tmp_path: Path) -> None:
    app = _build_test_app(tmp_path)
    with TestClient(app) as test_client:
        cli = create_cli(
            transport=test_client._transport,
            session_file=tmp_path / "session.json",
        )
        runner = CliRunner()

        add_res = runner.invoke(
            cli,
            [
                "reminders",
                "add",
                "--station",
                "mysuru",
                "--date",
                "2026-12-28",
                "--time",
                "07:00",
                "--title",
                "Suprabhatha",
                "--repeat",
                "daily",
                "--lead",
                "10",
            ],
        )
        assert add_res.exit_code == 0, add_res.output
        assert "Created reminder #1" in add_res.output

        list_res = runner.invoke(cli, ["reminders", "list"])
        assert list_res.exit_code == 0, list_res.output
        assert "Suprabhatha" in list_res.output

        feed_url_res = runner.invoke(cli, ["reminders", "feed-url"])
        assert feed_url_res.exit_code == 0, feed_url_res.output
        assert "webcal://" in feed_url_res.output

        ics_out = tmp_path / "out.ics"
        export_res = runner.invoke(cli, ["reminders", "export-ics", "--output", str(ics_out)])
        assert export_res.exit_code == 0, export_res.output
        assert "BEGIN:VCALENDAR" in ics_out.read_text(encoding="utf-8")

        del_res = runner.invoke(cli, ["reminders", "delete", "1"])
        assert del_res.exit_code == 0, del_res.output
        assert "Deleted reminder #1" in del_res.output
