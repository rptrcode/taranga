"""Integration tests for the FastAPI web application and SQLite TagStore."""

from __future__ import annotations

import json
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn

from taranga.web_app import create_app


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class WebAppTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.web_dir = root / "web"
        self.archive_dir = root / "archive"
        self.db_path = self.web_dir / "tags.db"

        self.web_dir.mkdir(parents=True)
        (self.web_dir / "index.html").write_text("<h1>FM Test UI</h1>", encoding="utf-8")

        (self.archive_dir / "AIR_Mysuru").mkdir(parents=True)
        (self.archive_dir / "AIR_Mysuru" / "0606_011226.mp3").write_bytes(b"0123456789ABCDEFGHIJ")
        (root / "secret.txt").write_text("top-secret", encoding="utf-8")

        app = create_app(web_dir=self.web_dir, archive_dir=self.archive_dir, db_path=self.db_path)
        self.port = _find_free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        config = uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="error")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)
        self._thread.start()

        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            try:
                urllib.request.urlopen(f"{self.base}/api/health", timeout=0.5).read()
                break
            except OSError:
                time.sleep(0.05)

    def tearDown(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=3.0)
        self._tmp.cleanup()

    def _json_req(self, path: str, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(f"{self.base}{path}", data=data, headers=headers, method=method)
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_health_and_static_index(self) -> None:
        status, payload = self._json_req("/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")

        with urllib.request.urlopen(f"{self.base}/") as resp:
            self.assertEqual(resp.status, 200)
            self.assertIn("FM Test UI", resp.read().decode("utf-8"))

    def test_tags_crud_and_rename_merge(self) -> None:
        status, res = self._json_req(
            "/api/tags",
            method="POST",
            body={
                "station_id": "AIR_Mysuru",
                "station_name": "AIR Mysuru",
                "schedule_date": "2026-12-01",
                "slot_time": "06:10",
                "tag": "Music, Folk",
                "program_kn": "ಜನಪದ ಗೀತೆಗಳು",
                "archive_files": [{"file": "0606_011226.mp3", "start": "06:06"}],
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(res["tags"], ["Folk", "Music"])

        self._json_req(
            "/api/tags",
            method="POST",
            body={
                "station_id": "AIR_Mysuru",
                "station_name": "AIR Mysuru",
                "schedule_date": "2026-12-02",
                "slot_time": "06:10",
                "tag": "Music",
                "program_kn": "ಸಂಗೀತ",
            },
        )

        # Rename Music -> Folk (merges on 12-01, updates 12-02)
        status, r_res = self._json_req(
            "/api/tags/rename",
            method="POST",
            body={"old_tag": "Music", "new_tag": "Folk"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(r_res["updated"], 1)

        _, progs = self._json_req("/api/tags/programs?tag=folk")
        self.assertEqual(len(progs["programs"]), 2)

        # Delete Folk from 12-02
        status, d_res = self._json_req(
            "/api/tags",
            method="DELETE",
            body={
                "station_id": "AIR_Mysuru",
                "schedule_date": "2026-12-02",
                "slot_time": "06:10",
                "tag": "Folk",
            },
        )
        self.assertEqual(status, 200)
        self.assertEqual(d_res["tags"], [])

    def test_archive_range_and_traversal_block(self) -> None:
        req = urllib.request.Request(
            f"{self.base}/archive/AIR_Mysuru/0606_011226.mp3",
            headers={"Range": "bytes=0-9"},
        )
        with urllib.request.urlopen(req) as resp:
            self.assertEqual(resp.status, 206)
            self.assertEqual(resp.read(), b"0123456789")

        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(f"{self.base}/archive/../secret.txt")
        self.assertEqual(ctx.exception.code, 404)

    def test_settings_get_update_and_reset(self) -> None:
        status, initial = self._json_req("/api/settings")
        self.assertEqual(status, 200)
        self.assertEqual(initial["settings"]["theme"], "system")
        self.assertEqual(initial["settings"]["auto_seek_enabled"], "true")

        status, updated = self._json_req(
            "/api/settings",
            method="PUT",
            body={"settings": {"theme": "dark", "font_size": "large", "auto_seek_enabled": False}},
        )
        self.assertEqual(status, 200)
        self.assertEqual(updated["settings"]["theme"], "dark")
        self.assertEqual(updated["settings"]["font_size"], "large")
        self.assertEqual(updated["settings"]["auto_seek_enabled"], "false")

        # Verify persistence via fresh GET
        _, reloaded = self._json_req("/api/settings")
        self.assertEqual(reloaded["settings"]["theme"], "dark")

        # Reset back to defaults
        status, reset = self._json_req("/api/settings/reset", method="POST", body={})
        self.assertEqual(status, 200)
        self.assertEqual(reset["settings"]["theme"], "system")
        self.assertEqual(reset["settings"]["auto_seek_enabled"], "true")


if __name__ == "__main__":
    unittest.main()
