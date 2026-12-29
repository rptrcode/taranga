"""Tests for listener-facing SQLite FTS5 transcript search, API, and HTTP-only CLI."""

from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner
from tests.support.asgi_client import TestClient

from app.cli.main import create_cli
from app.core.config import AppConfig
from app.main import create_app
from app.modules.schedules.transcript_search import (
    build_snippet,
    extract_slot_time_from_line,
)


def _setup_fixture_workspace(tmp_path: Path) -> AppConfig:
    config_dir = tmp_path / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    (config_dir / "stations.yaml").write_text(
        """
stations:
  AIR_Dharwad:
    display_name: Dharwad
    name_kn: ಧಾರವಾಡ
  AIR_Mysuru:
    display_name: Mysuru
    name_kn: ಮೈಸೂರು
""",
        encoding="utf-8",
    )

    transcripts_dir = tmp_path / "transcripts"
    dwr_dir = transcripts_dir / "AIR_Dharwad"
    dwr_dir.mkdir(parents=True, exist_ok=True)
    (dwr_dir / "191226_combined_english.txt").write_text(
        "\n".join(
            [
                "At 0800, Ayushwani sponsored program on PCOS Homeopathy Treatment.",
                "Dr. Shreedevi Venkatapur will be participating in this session.",
                "At 0835, Nipa Virus Awareness with Dr. Parashuram.",
            ]
        ),
        encoding="utf-8",
    )
    (dwr_dir / "191226_combined_clean_kannada.txt").write_text(
        "\n".join(
            [
                "ಈ ಬೆಳಿಗ್ಗೆ 0715 ವಚನಾಮೃತ ಸಾಪ್ತಾಹಿಕ ಸಂಚಿಕೆ ಪ್ರಸ್ತುತಿ ಮಂಜುಳಾ.",
                "0835 ನಿಪಾ ವೈರಸ್ ಜಾಗೃತಿ ಕಾರ್ಯಕ್ರಮ ಡಾಕ್ಟರ್ ಪರಶುರಾಮ್ ಅವರಿಂದ.",
            ]
        ),
        encoding="utf-8",
    )
    # Raw whisper file should NOT be indexed by default
    (dwr_dir / "191226_0650_16k_vaani_medium_kannada.txt").write_text(
        "0900 raw_only_secret_token_xyz\n",
        encoding="utf-8",
    )

    web_data_dir = tmp_path / "web" / "data"
    web_data_dir.mkdir(parents=True, exist_ok=True)
    (web_data_dir / "AIR_Dharwad.json").write_text(
        json.dumps(
            {
                "station_id": "AIR_Dharwad",
                "days": {
                    "2026-12-19": [
                        {
                            "time": "08:00",
                            "program": {"kn": "ಆಯುಷ್ವಾಣಿ", "en": "Ayushwani"},
                            "archive_files": ["AIR_Dharwad/2026-12-19/0800_30m.m4a"],
                        },
                        {
                            "time": "08:35",
                            "program": {"kn": "ನಿಪಾ ಜಾಗೃತಿ", "en": "Nipa Awareness"},
                            "archive_files": [],
                        },
                    ]
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    return AppConfig.from_env(
        base_dir=tmp_path,
        web_dir=tmp_path / "web",
        archive_dir=tmp_path / "archive",
        transcripts_dir=transcripts_dir,
        db_path=tmp_path / "web" / "tags.db",
        state_dir=tmp_path / "web" / "state",
        station_config_path=config_dir / "stations.yaml",
    )


def test_extract_slot_time_and_snippet() -> None:
    assert extract_slot_time_from_line("At 0835, Nipa Virus Awareness") == "08:35"
    assert extract_slot_time_from_line("ಈ ಬೆಳಿಗ್ಗೆ 0715 ವಚನಾಮೃತ") == "07:15"
    assert extract_slot_time_from_line("Program at 19:21 tonight") == "19:21"
    assert extract_slot_time_from_line("In the year 2026, listeners enjoyed music") == ""

    snippet, ranges = build_snippet("At 0800, Ayushwani on PCOS Homeopathy Treatment.", "Homeopathy")
    assert "Homeopathy" in snippet
    assert len(ranges) == 1
    s, e = ranges[0]
    assert snippet[s:e].lower() == "homeopathy"


def test_transcript_search_api_english_kannada_and_continuation_time(tmp_path: Path) -> None:
    cfg = _setup_fixture_workspace(tmp_path)
    app = create_app(cfg, admin_password="secret", enable_scheduler=False)

    with TestClient(app) as client:
        # English continuation line inherits 08:00 slot time and resolves schedule metadata + recording
        res = client.get("/api/schedules/transcript-search", params={"q": "Shreedevi"})
        assert res.status_code == 200
        body = res.json()
        assert body["count"] == 1
        assert body["total_indexed_files"] == 2
        hit = body["results"][0]
        assert hit["station_id"] == "AIR_Dharwad"
        assert hit["date"] == "2026-12-19"
        assert hit["time"] == "08:00"
        assert hit["program_en"] == "Ayushwani"
        assert hit["has_recording"] is True
        assert hit["archive_files"] == ["AIR_Dharwad/2026-12-19/0800_30m.m4a"]
        assert hit["match_ranges"]

        # Kannada search (including substring fallback)
        kn_res = client.get("/api/schedules/transcript-search", params={"q": "ವಚನಾಮೃತ", "lang": "kn"})
        assert kn_res.status_code == 200
        kn_body = kn_res.json()
        assert kn_body["count"] == 1
        assert kn_body["results"][0]["time"] == "07:15"
        assert kn_body["results"][0]["lang"] == "kn"

        # recorded_only filters out 08:35 slot which has no archive_files
        rec_res = client.get(
            "/api/schedules/transcript-search",
            params={"q": "Parashuram", "recorded_only": "true"},
        )
        assert rec_res.status_code == 200
        assert rec_res.json()["count"] == 0

        # Raw whisper file is excluded
        raw_res = client.get("/api/schedules/transcript-search", params={"q": "raw_only_secret_token_xyz"})
        assert raw_res.status_code == 200
        assert raw_res.json()["count"] == 0

        # Query too short returns 400
        short_res = client.get("/api/schedules/transcript-search", params={"q": "a"})
        assert short_res.status_code == 400

        # Admin reindex skips unchanged files
        login_res = client.post(
            "/api/admin/session",
            json={"password": "secret"},
            headers={"Origin": "http://testserver"},
        )
        assert login_res.status_code == 200
        reindex_res = client.post("/api/schedules/transcript-search/reindex")
        assert reindex_res.status_code == 200
        rdata = reindex_res.json()
        assert rdata["ok"] is True
        assert rdata["files_indexed"] == 0
        assert rdata["files_skipped"] == 2
        assert rdata["total_files"] == 2


def test_transcript_search_http_cli(tmp_path: Path) -> None:
    cfg = _setup_fixture_workspace(tmp_path)
    app = create_app(cfg, enable_scheduler=False)

    with TestClient(app) as test_client:
        cli = create_cli(
            transport=test_client._transport,
            session_file=tmp_path / "session.json",
        )
        runner = CliRunner()
        res = runner.invoke(cli, ["schedules", "search-transcripts", "Homeopathy"])
        assert res.exit_code == 0, res.output
        assert "Ayushwani" in res.output
        assert "Homeopathy" in res.output
