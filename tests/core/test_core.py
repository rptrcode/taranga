"""Unit tests for Step 0 Core Foundation."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from app.core.config import AppConfig, DEFAULT_PORT, load_yaml_mapping
from app.core.database import SQLiteDatabase
from app.core.exceptions import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    TarangaError,
    UnauthorizedError,
    ValidationError,
)


class TestAppConfig(unittest.TestCase):
    def test_default_port_is_8069(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg = AppConfig.from_env(base_dir=Path(tmp))
            self.assertEqual(DEFAULT_PORT, 8069)
            self.assertEqual(cfg.port, 8069)
            self.assertEqual(cfg.web_dir, Path(tmp).resolve() / "web")
            self.assertEqual(cfg.archive_dir, Path(tmp).resolve() / "fm_archive")
            self.assertEqual(cfg.transcripts_dir, Path(tmp).resolve() / "transcripts")
            self.assertEqual(cfg.db_path, Path(tmp).resolve() / "web" / "tags.db")
            self.assertEqual(cfg.config_path, Path(tmp).resolve() / "config" / "app.yaml")
            self.assertEqual(cfg.station_config_path, Path(tmp).resolve() / "config" / "stations.yaml")
            self.assertEqual(
                cfg.program_headings_path,
                Path(tmp).resolve() / "config" / "program_headings.yaml",
            )
            self.assertEqual(cfg.ui_settings_path, Path(tmp).resolve() / "config" / "ui_settings.yaml")

    def test_load_yaml_mapping_enforces_yaml_extension(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            yaml_file = root / "config.yaml"
            yaml_file.write_text("schedule_extractor:\n  input_dir: ./transcripts\n", encoding="utf-8")
            self.assertEqual(
                load_yaml_mapping(yaml_file),
                {"schedule_extractor": {"input_dir": "./transcripts"}},
            )
            json_file = root / "config.json"
            json_file.write_text('{"schedule_extractor": {"input_dir": "./transcripts"}}', encoding="utf-8")
            self.assertEqual(load_yaml_mapping(json_file), {})

    def test_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "TARANGA_PORT": "9999",
                "TARANGA_ARCHIVE_DIR": str(Path(tmp) / "custom_archive"),
                "TARANGA_TRANSCRIPTS_DIR": str(Path(tmp) / "custom_transcripts"),
            }
            with patch.dict(os.environ, env, clear=False):
                cfg = AppConfig.from_env(base_dir=Path(tmp))
                self.assertEqual(cfg.port, 9999)
                self.assertEqual(cfg.archive_dir, (Path(tmp) / "custom_archive").resolve())
                self.assertEqual(cfg.transcripts_dir, (Path(tmp) / "custom_transcripts").resolve())

    def test_app_yaml_server_and_paths_defaults_with_env_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(parents=True)
            (root / "config" / "app.yaml").write_text(
                "server:\n  host: 0.0.0.0\n  port: 8088\n"
                "paths:\n  web_dir: ./custom_web\n  archive_dir: ./custom_archive\n"
                "  transcripts_dir: ./custom_transcripts\n  db_path: ./custom_web/app.db\n",
                encoding="utf-8",
            )
            cfg = AppConfig.from_env(base_dir=root)
            self.assertEqual(cfg.host, "0.0.0.0")
            self.assertEqual(cfg.port, 8088)
            self.assertEqual(cfg.web_dir, (root / "custom_web").resolve())
            self.assertEqual(cfg.transcripts_dir, (root / "custom_transcripts").resolve())
            self.assertEqual(cfg.archive_dir, (root / "custom_archive").resolve())
            self.assertEqual(cfg.db_path, (root / "custom_web" / "app.db").resolve())

            with patch.dict(os.environ, {"TARANGA_PORT": "9100"}, clear=False):
                cfg_env = AppConfig.from_env(base_dir=root)
                self.assertEqual(cfg_env.port, 9100)
                self.assertEqual(cfg_env.host, "0.0.0.0")


class TestSQLiteDatabase(unittest.TestCase):
    def test_wal_mode_and_transactions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = SQLiteDatabase(Path(tmp) / "nested" / "tags.db")
            with db.write_transaction() as conn:
                conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
                conn.execute("INSERT INTO items (name) VALUES (?)", ("Chintana",))

            with db.read_connection() as conn:
                mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
                row = conn.execute("SELECT name FROM items").fetchone()

            self.assertEqual(mode.lower(), "wal")
            self.assertEqual(row["name"], "Chintana")

    def test_write_transaction_rolls_back_on_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = SQLiteDatabase(Path(tmp) / "tags.db")
            with db.write_transaction() as conn:
                conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")

            with self.assertRaises(RuntimeError):
                with db.write_transaction() as conn:
                    conn.execute("INSERT INTO items (name) VALUES (?)", ("Temp",))
                    raise RuntimeError("boom")

            with db.read_connection() as conn:
                count = conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            self.assertEqual(count, 0)


class TestDomainExceptions(unittest.TestCase):
    def test_status_codes(self) -> None:
        self.assertEqual(TarangaError("err").status_code, 500)
        self.assertEqual(ValidationError("bad").status_code, 400)
        self.assertEqual(UnauthorizedError("auth").status_code, 401)
        self.assertEqual(ForbiddenError("forbid").status_code, 403)
        self.assertEqual(NotFoundError("missing").status_code, 404)
        self.assertEqual(ConflictError("dup").status_code, 409)


if __name__ == "__main__":
    unittest.main()
