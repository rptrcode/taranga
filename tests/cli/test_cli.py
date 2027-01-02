"""End-to-end tests for the HTTP-only CLI frontend flowing through the FastAPI app."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from click.testing import CliRunner
import yaml

from app.cli.main import create_cli
from app.core.config import AppConfig
from app.main import create_app
from tests.support.asgi_client import TestClient


class TestTarangaCliFrontend(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)

        (self.root / "config").mkdir(parents=True)
        (self.root / "web" / "data").mkdir(parents=True)
        (self.root / "fm_archive" / "mysuru").mkdir(parents=True)
        transcript_dir = self.root / "transcripts" / "mysuru"
        transcript_dir.mkdir(parents=True)

        (self.root / "fm_archive" / "mysuru" / "sample.mp3").write_bytes(b"ID3test-audio-bytes")
        (self.root / "web" / "data" / "mysuru.json").write_text(
            json.dumps(
                {
                    "days": {
                        "2026-04-10": {
                            "slots": [
                                {"time": "06:30", "program": {"kn": "ಚಿಂತನ", "en": "Chintana"},
                                 "subheading": {"kn": "ಇಂದಿನ ಚಿಂತನೆ", "en": "Thought for Today"},
                                 "archive_files": ["mysuru/sample.mp3"]},
                            ]
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "stations.yaml").write_text(
            yaml.safe_dump(
                {
                    "stations": {
                        "mysuru": {
                            "display_name": "Mysuru",
                            "name_kn": "ಮೈಸೂರು",
                            "regular_slots": [{"time": "06:30", "kn": "ಚಿಂತನ", "en": "Chintana"}],
                            "weekly_slots": [],
                        }
                    },
                },
                allow_unicode=True,
            ),
            encoding="utf-8",
        )
        (self.root / "config" / "program_headings.yaml").write_text(
            yaml.safe_dump({"common_program_headings": {"ಚಿಂತನ": []}}, allow_unicode=True),
            encoding="utf-8",
        )
        (self.root / "config" / "app.yaml").write_text(
            yaml.safe_dump({"schedule_extractor": {"input_dir": str(self.root / "transcripts")}}),
            encoding="utf-8",
        )
        (transcript_dir / "2026-04-10_0600_clean_kannada.txt").write_text("ಶುಭೋದಯ", encoding="utf-8")

        app = create_app(
            config=AppConfig.from_env(base_dir=self.root),
            admin_password="cli-secret",
            enable_scheduler=False,
        )
        self._test_client = TestClient(app)
        self.session_file = self.root / "cli_session.json"
        self.cli = create_cli(transport=self._test_client._transport, session_file=self.session_file)
        self.runner = CliRunner()

    def tearDown(self) -> None:
        self._test_client.close()
        self._tmp.cleanup()

    def _invoke(self, *args: str):
        return self.runner.invoke(self.cli, ["--base-url", "http://testserver", *args])

    def test_health_and_player_commands(self) -> None:
        res = self._invoke("--json", "health")
        self.assertEqual(res.exit_code, 0, res.output)
        self.assertEqual(json.loads(res.output)["status"], "ok")

        chk = self._invoke("--json", "player", "check", "mysuru/sample.mp3")
        self.assertEqual(chk.exit_code, 0, chk.output)
        payload = json.loads(chk.output)
        self.assertEqual(payload["status_code"], 200)
        self.assertEqual(payload["accept_ranges"], "bytes")

        sw = self._invoke("--json", "player", "sw")
        self.assertEqual(sw.exit_code, 0, sw.output)
        self.assertEqual(json.loads(sw.output)["status_code"], 200)

    def test_auth_settings_and_schedules_cli_flow(self) -> None:
        # Unauthenticated admin mutation fails cleanly with exit code != 0
        denied = self._invoke("settings", "set", "theme", "dark")
        self.assertNotEqual(denied.exit_code, 0)

        # Login persists admin session cookie to session_file
        login = self._invoke("--json", "auth", "login", "--password", "cli-secret")
        self.assertEqual(login.exit_code, 0, login.output)
        self.assertTrue(json.loads(login.output)["authenticated"])
        self.assertTrue(self.session_file.is_file())

        # Authenticated settings mutation + reset
        set_res = self._invoke("--json", "settings", "set", "theme", "light")
        self.assertEqual(set_res.exit_code, 0, set_res.output)
        self.assertEqual(json.loads(set_res.output)["settings"]["theme"], "light")

        reset_res = self._invoke("--json", "settings", "reset")
        self.assertEqual(reset_res.exit_code, 0, reset_res.output)
        self.assertEqual(json.loads(reset_res.output)["settings"]["theme"], "dark")

        # Public & admin schedules commands
        stations = self._invoke("--json", "schedules", "stations")
        self.assertEqual(stations.exit_code, 0, stations.output)
        self.assertEqual(json.loads(stations.output)["stations"][0]["id"], "mysuru")

        show = self._invoke("schedules", "show", "mysuru")
        self.assertEqual(show.exit_code, 0, show.output)
        self.assertIn("ಚಿಂತನ", show.output)

        catalog = self._invoke("--json", "schedules", "catalog")
        self.assertEqual(catalog.exit_code, 0, catalog.output)
        self.assertIn("mysuru", json.loads(catalog.output)["stations"])

        transcripts = self._invoke("--json", "schedules", "transcripts", "--station", "mysuru")
        self.assertEqual(transcripts.exit_code, 0, transcripts.output)
        self.assertEqual(len(json.loads(transcripts.output)["transcripts"]), 1)

        text = self._invoke("--json", "schedules", "transcript", "mysuru", "2026-04-10_0600_clean_kannada.txt")
        self.assertEqual(text.exit_code, 0, text.output)
        self.assertEqual(json.loads(text.output)["text"], "ಶುಭೋದಯ")

        # Favorites CLI commands
        fav_add = self._invoke(
            "--json",
            "favorites",
            "add",
            "--station",
            "mysuru",
            "--date",
            "2026-04-10",
            "--time",
            "08:00",
            "--kn",
            "ಚಿಂತನ",
        )
        self.assertEqual(fav_add.exit_code, 0, fav_add.output)
        self.assertTrue(json.loads(fav_add.output)["favorited"])

        fav_list = self._invoke("--json", "favorites", "list")
        self.assertEqual(fav_list.exit_code, 0, fav_list.output)
        self.assertEqual(len(json.loads(fav_list.output)["favorites"]), 1)

        fav_rm = self._invoke(
            "--json",
            "favorites",
            "remove",
            "--station",
            "mysuru",
            "--date",
            "2026-04-10",
            "--time",
            "08:00",
        )
        self.assertEqual(fav_rm.exit_code, 0, fav_rm.output)
        self.assertTrue(json.loads(fav_rm.output)["removed"])

        # Tags & Auto-Tag Rules CLI commands
        tag_add = self._invoke(
            "--json",
            "tags",
            "add",
            "--station",
            "mysuru",
            "--date",
            "2026-04-10",
            "--time",
            "08:00",
            "--tag",
            "Music",
        )
        self.assertEqual(tag_add.exit_code, 0, tag_add.output)
        self.assertEqual(json.loads(tag_add.output)["added"], ["Music"])

        rule_add = self._invoke(
            "--json",
            "tags",
            "rule-add",
            "--tag",
            "Chintana",
            "--keywords",
            "ಚಿಂತನ",
        )
        self.assertEqual(rule_add.exit_code, 0, rule_add.output)
        rule_id = json.loads(rule_add.output)["rule"]["id"]

        rules_list = self._invoke("--json", "tags", "rules")
        self.assertEqual(rules_list.exit_code, 0, rules_list.output)
        self.assertEqual(len(json.loads(rules_list.output)["rules"]), 1)

        tag_rename = self._invoke("--json", "tags", "rename", "Music", "Sangeetha")
        self.assertEqual(tag_rename.exit_code, 0, tag_rename.output)
        self.assertEqual(json.loads(tag_rename.output)["programs_updated"], 1)

        rule_del = self._invoke("--json", "tags", "rule-delete", str(rule_id))
        self.assertEqual(rule_del.exit_code, 0, rule_del.output)

        # Regular Programs CLI command (read-only YAML-driven list)
        reg_list = self._invoke("--json", "regular-programs", "list", "--station", "mysuru")
        self.assertEqual(reg_list.exit_code, 0, reg_list.output)
        self.assertIn("programs", json.loads(reg_list.output))

        reg_text = self._invoke("regular-programs", "list", "--station", "mysuru")
        self.assertEqual(reg_text.exit_code, 0, reg_text.output)
        self.assertIn("Daily", reg_text.output)

        # Sync Jobs CLI commands (status, schedules create/list/delete)
        sync_status = self._invoke("--json", "sync-jobs", "status")
        self.assertEqual(sync_status.exit_code, 0, sync_status.output)
        self.assertIn("colab", json.loads(sync_status.output))

        sched_create = self._invoke(
            "--json",
            "sync-jobs",
            "schedules-create",
            "--name",
            "Today 30m",
            "--cadence",
            "interval",
            "--interval-minutes",
            "30",
            "--window-start",
            "07:00",
            "--window-end",
            "23:00",
            "--station",
            "AIR_Mysuru",
            "--station",
            "AIR_Mangaluru",
        )
        self.assertEqual(sched_create.exit_code, 0, sched_create.output)
        sched_id = json.loads(sched_create.output)["schedule"]["id"]

        sched_list = self._invoke("--json", "sync-jobs", "schedules-list")
        self.assertEqual(sched_list.exit_code, 0, sched_list.output)
        self.assertEqual(len(json.loads(sched_list.output)["schedules"]), 1)

        sched_del = self._invoke("--json", "sync-jobs", "schedules-delete", str(sched_id))
        self.assertEqual(sched_del.exit_code, 0, sched_del.output)

        prune_dry = self._invoke("--json", "sync-jobs", "prune-logs", "--dry-run")
        self.assertEqual(prune_dry.exit_code, 0, prune_dry.output)
        prune_payload = json.loads(prune_dry.output)
        self.assertTrue(prune_payload["ok"])
        self.assertTrue(prune_payload["dry_run"])

        maint_dry = self._invoke("--json", "schedules", "archive-maintenance", "--station", "mysuru")
        self.assertEqual(maint_dry.exit_code, 0, maint_dry.output)
        maint_payload = json.loads(maint_dry.output)
        self.assertTrue(maint_payload["ok"])
        self.assertTrue(maint_payload["dry_run"])

        tg_ops = self._invoke("--json", "telegram", "ops-check", "--no-streams")
        self.assertEqual(tg_ops.exit_code, 0, tg_ops.output)
        self.assertTrue(json.loads(tg_ops.output)["ok"])

        # Logout clears persisted session
        logout = self._invoke("--json", "auth", "logout")
        self.assertEqual(logout.exit_code, 0, logout.output)
        self.assertFalse(json.loads(logout.output)["authenticated"])

    def test_remembered_cli_session_recovers_after_short_session_expires(self) -> None:
        # Seed a browser-equivalent cookie jar because httpx's in-process ASGI transport folds
        # multiple Set-Cookie headers together, unlike the deployed HTTP server.
        self._test_client.post(
            "/api/admin/session",
            json={"password": "cli-secret", "remember": True},
        )
        original_cookies = dict(self._test_client.cookies.items())
        self.session_file.write_text(json.dumps(original_cookies), encoding="utf-8")
        self.assertIn("taranga_admin_remember", original_cookies)

        # Simulate server-side expiry while retaining the 30-day credential.
        self._test_client.app.state.auth_service._sessions.clear()
        result = self._invoke("--json", "settings", "set", "theme", "light")
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(json.loads(result.output)["settings"]["theme"], "light")

        refreshed_cookies = json.loads(self.session_file.read_text(encoding="utf-8"))
        self.assertNotEqual(refreshed_cookies["taranga_admin_session"], original_cookies["taranga_admin_session"])
        self.assertIn("taranga_admin_remember", refreshed_cookies)

    def test_schedules_link_command(self) -> None:
        res = self._invoke(
            "--json",
            "schedules",
            "link",
            "mysuru",
            "--date",
            "2026-04-10",
            "--time",
            "06:30",
        )
        self.assertEqual(res.exit_code, 0, res.output)
        payload = json.loads(res.output)
        self.assertEqual(payload["station_id"], "mysuru")
        self.assertEqual(payload["date"], "2026-04-10")
        self.assertEqual(payload["time"], "06:30")
        self.assertEqual(payload["title"], "ಚಿಂತನ")
        self.assertEqual(
            payload["url"],
            "http://testserver/?station=mysuru&date=2026-04-10&time=06%3A30",
        )

        missing = self._invoke(
            "schedules",
            "link",
            "mysuru",
            "--date",
            "2026-04-10",
            "--time",
            "23:59",
        )
        self.assertNotEqual(missing.exit_code, 0)

    def test_schedules_on_now_command(self) -> None:
        res = self._invoke(
            "--json",
            "schedules",
            "on-now",
            "--date",
            "2026-04-10",
            "--time",
            "06:45",
        )
        self.assertEqual(res.exit_code, 0, res.output)
        payload = json.loads(res.output)
        self.assertEqual(payload["date"], "2026-04-10")
        self.assertEqual(payload["time"], "06:45")
        self.assertEqual(len(payload["stations"]), 1)
        self.assertEqual(payload["stations"][0]["station_id"], "mysuru")
        self.assertEqual(payload["stations"][0]["current"]["time"], "06:30")
        self.assertEqual(payload["stations"][0]["current"]["kn"], "ಚಿಂತನ")
        self.assertEqual(payload["stations"][0]["current"]["subheading"]["en"], "Thought for Today")

        text = self._invoke("schedules", "on-now", "--date", "2026-04-10", "--time", "06:45")
        self.assertEqual(text.exit_code, 0, text.output)
        self.assertIn("ಚಿಂತನ — ಇಂದಿನ ಚಿಂತನೆ", text.output)


if __name__ == "__main__":
    unittest.main()
