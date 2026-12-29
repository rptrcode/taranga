"""Tests for live bookmark deferred slot & archive resolution (/api/schedules/resolve-slot + CLI)."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner
from tests.support.asgi_client import TestClient

from app.cli.main import create_cli
from app.core.config import AppConfig
from app.main import create_app


def _build_fixture(tmp_path: Path) -> AppConfig:
    web_data = tmp_path / "web" / "data"
    web_data.mkdir(parents=True, exist_ok=True)
    (web_data / "AIR_Mysuru.json").write_text(
        json.dumps(
            {
                "station_id": "AIR_Mysuru",
                "days": {
                    "2026-12-26": [
                        {
                            "time": "09:00",
                            "program": {"kn": "ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ", "en": "Classical Music"},
                            "archive_files": ["Week52/261226_Saturday/AIR_Mysuru/0900_261226_60m.m4a"],
                        }
                    ]
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    # Direct archive file for a station with NO schedule JSON at all (AIR_Dharwad)
    archive_dir = tmp_path / "archive"
    dwr_day = archive_dir / "Week52" / "261226_Saturday" / "AIR_Dharwad"
    dwr_day.mkdir(parents=True, exist_ok=True)
    (dwr_day / "1000_261226_60m.m4a").write_bytes(b"fake-audio")

    return AppConfig.from_env(
        base_dir=tmp_path,
        web_dir=tmp_path / "web",
        archive_dir=archive_dir,
        transcripts_dir=tmp_path / "transcripts",
        db_path=tmp_path / "web" / "tags.db",
        state_dir=tmp_path / "web" / "state",
    )


def test_resolve_slot_schedule_direct_archive_and_pending(tmp_path: Path) -> None:
    cfg = _build_fixture(tmp_path)
    app = create_app(cfg, enable_scheduler=False)

    with TestClient(app) as client:
        # 1. Matches schedule JSON + computes seek offset inside 60m file (09:12 -> 720s)
        res = client.get(
            "/api/schedules/resolve-slot",
            params={"station_id": "AIR_Mysuru", "date": "2026-12-26", "time": "09:12"},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["status"] == "resolved"
        assert body["source"] == "schedule"
        assert body["program_en"] == "Classical Music"
        assert body["matched_slot_time"] == "09:00"
        assert body["seek_seconds"] == 720
        assert body["archive_files"] == ["Week52/261226_Saturday/AIR_Mysuru/0900_261226_60m.m4a"]

        # 2. Station with NO schedule JSON falls back directly to fm_archive/ + exact seek_seconds (10:25 -> 1500s)
        direct_res = client.get(
            "/api/schedules/resolve-slot",
            params={"station_id": "AIR_Dharwad", "date": "2026-12-26", "time": "10:25"},
        )
        assert direct_res.status_code == 200
        dbody = direct_res.json()
        assert dbody["status"] == "resolved"
        assert dbody["source"] == "archive"
        assert dbody["seek_seconds"] == 1500
        assert dbody["archive_files"] == ["Week52/261226_Saturday/AIR_Dharwad/1000_261226_60m.m4a"]

        # 3. Unsynced timestamp returns pending
        pend_res = client.get(
            "/api/schedules/resolve-slot",
            params={"station_id": "AIR_Dharwad", "date": "2026-12-26", "time": "14:05"},
        )
        assert pend_res.status_code == 200
        pbody = pend_res.json()
        assert pbody["status"] == "pending"
        assert pbody["source"] == "none"
        assert pbody["archive_files"] == []


def test_resolve_slot_cli(tmp_path: Path) -> None:
    cfg = _build_fixture(tmp_path)
    app = create_app(cfg, enable_scheduler=False)

    with TestClient(app) as test_client:
        cli = create_cli(transport=test_client._transport, session_file=tmp_path / "session.json")
        runner = CliRunner()
        res = runner.invoke(
            cli,
            ["schedules", "resolve-slot", "AIR_Dharwad", "--date", "2026-12-26", "--time", "10:25"],
        )
        assert res.exit_code == 0, res.output
        assert "RESOLVED via archive" in res.output
        assert "seek: 1500s" in res.output
