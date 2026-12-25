"""Unit tests for Feature 2 (settings): SettingsService, SettingsRepository, and YamlSettingsProvider."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from app.core.exceptions import ValidationError
from app.modules.settings.repository import SettingsRepository, YamlSettingsProvider
from app.modules.settings.service import SettingsService


class TestSettingsService(unittest.TestCase):
    def test_precedence_defaults_yaml_sqlite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = SettingsRepository(root / "user_settings.json")
            yaml_path = root / "ui_settings.yaml"
            yaml_path.write_text(
                "\n".join(
                    [
                        "# Live overrides",
                        "theme: dark  # inline comment",
                        'font_size: "150"',
                        "auto_seek_enabled: false",
                        "player_seek_step_seconds: 45",
                    ]
                ),
                encoding="utf-8",
            )
            svc = SettingsService(repo, YamlSettingsProvider(yaml_path))

            # Built-in default (font_color=indigo) < YAML (theme=dark, font_size=150)
            initial = svc.get_settings(is_admin=True)
            self.assertEqual(initial["font_color"], "indigo")
            self.assertEqual(initial["theme"], "dark")
            self.assertEqual(initial["font_size"], "150")
            self.assertEqual(initial["auto_seek_enabled"], "false")
            self.assertEqual(initial["player_seek_step_seconds"], "45")

            # SQLite override beats YAML
            updated = svc.update_settings({"theme": "light", "auto_seek_enabled": True})
            self.assertEqual(updated["theme"], "light")
            self.assertEqual(updated["auto_seek_enabled"], "true")
            self.assertEqual(updated["font_size"], "150")

            # Live YAML edit takes effect immediately without restart
            yaml_path.write_text('font_size: "175"\n', encoding="utf-8")
            refreshed = svc.get_settings(is_admin=True)
            self.assertEqual(refreshed["font_size"], "175")
            self.assertEqual(refreshed["theme"], "light")

    def test_guest_redacts_hidden_tags_and_filters_display_order(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = SettingsRepository(root / "user_settings.json")
            svc = SettingsService(repo, YamlSettingsProvider(root / "missing.yaml"))

            svc.update_settings(
                {
                    "hidden_tags": json.dumps(["Internal", "Draft"]),
                    "tag_display_order": json.dumps(["Music", "internal", "News", "DRAFT"]),
                }
            )

            admin_view = svc.get_settings(is_admin=True)
            self.assertIn("hidden_tags", admin_view)
            self.assertEqual(
                json.loads(admin_view["tag_display_order"]),
                ["Music", "internal", "News", "DRAFT"],
            )

            guest_view = svc.get_settings(is_admin=False)
            self.assertNotIn("hidden_tags", guest_view)
            self.assertEqual(json.loads(guest_view["tag_display_order"]), ["Music", "News"])

    def test_reset_preserves_hidden_tags(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = SettingsRepository(root / "user_settings.json")
            svc = SettingsService(repo, YamlSettingsProvider(root / "missing.yaml"))

            svc.update_settings(
                {
                    "theme": "light",
                    "font_color": "rust",
                    "hidden_tags": json.dumps(["Private"]),
                }
            )
            reset = svc.reset_settings()
            self.assertEqual(reset["theme"], "dark")
            self.assertEqual(reset["font_color"], "indigo")
            self.assertEqual(reset["carousel_theme"], "aurora")
            self.assertEqual(reset["font_size"], "125")
            self.assertEqual(json.loads(reset["hidden_tags"]), ["Private"])

    def test_validation_rejects_empty_and_invalid_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            svc = SettingsService(
                SettingsRepository(root / "user_settings.json"),
                YamlSettingsProvider(root / "missing.yaml"),
            )

            with self.assertRaises(ValidationError):
                svc.update_settings({})
            with self.assertRaises(ValidationError):
                svc.update_settings({"bad-key!": "value"})

    def test_card_text_limit_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            svc = SettingsService(
                SettingsRepository(root / "user_settings.json"),
                YamlSettingsProvider(root / "missing.yaml"),
            )
            merged = svc.get_settings(is_admin=False)
            self.assertEqual(merged["card_title_max_chars"], "60")
            self.assertEqual(merged["card_subheading_max_chars"], "140")
            self.assertEqual(merged["card_title_max_lines"], "2")
            self.assertEqual(merged["card_subheading_max_lines"], "3")
            self.assertEqual(merged["playback_speed_presets"], "0.8,0.9,1,1.15,1.25,1.5")
            self.assertEqual(merged["default_playback_speed"], "1")
            self.assertEqual(merged["catchup_autoplay_default"], "true")


if __name__ == "__main__":
    unittest.main()
