"""Unit tests for Group E Item 20 (telegram): TelegramReporterService and YAML config provider."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tempfile
import unittest

import yaml

from app.modules.telegram import TelegramReporterService, YamlTelegramConfigProvider


@dataclass(frozen=True)
class _FakeProfile:
    browser_id: str
    display_name: str
    playing: bool


@dataclass(frozen=True)
class _FakeRecording:
    recording_path: str
    browser_ids: tuple[str, ...]


@dataclass(frozen=True)
class _FakeSnapshot:
    profiles: tuple[_FakeProfile, ...]
    recordings: tuple[_FakeRecording, ...]


class _FakePresence:
    def __init__(self, snapshot: _FakeSnapshot) -> None:
        self.snapshot = snapshot

    def get_now_playing(self) -> _FakeSnapshot:
        return self.snapshot


class _FakeTransport:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    def send_message(
        self,
        *,
        bot_token: str,
        chat_id: str,
        text: str,
        api_base_url: str,
        timeout_seconds: float,
    ) -> None:
        self.sent.append((chat_id, text))


class TestTelegramReporterService(unittest.TestCase):
    def test_idle_suppression_dedup_and_active_formatting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "telegram.yaml"
            cfg_path.write_text(
                yaml.safe_dump(
                    {
                        "enabled": True,
                        "interval_seconds": 300,
                        "suppress_when_idle": True,
                        "deduplicate_unchanged": True,
                    }
                ),
                encoding="utf-8",
            )
            presence = _FakePresence(_FakeSnapshot(profiles=(), recordings=()))
            transport = _FakeTransport()
            service = TelegramReporterService(
                presence_provider=presence,
                config_provider=YamlTelegramConfigProvider(cfg_path),
                transport=transport,
                bot_token="fake-token",
                chat_ids=("1001", "1002"),
            )

            # Idle suppressed
            idle_res = service.send_update()
            self.assertFalse(idle_res.sent)
            self.assertEqual(idle_res.reason, "idle_suppressed")
            self.assertEqual(len(transport.sent), 0)

            # Active listeners (one archive, one live radio)
            presence.snapshot = _FakeSnapshot(
                profiles=(
                    _FakeProfile("aaa111222", "Living Room", True),
                    _FakeProfile("bbb333444", "", True),
                ),
                recordings=(_FakeRecording("mysuru/sample.mp3", ("aaa111222",)),),
            )
            sent_res = service.send_update()
            self.assertTrue(sent_res.sent)
            self.assertEqual(sent_res.active_listeners, 2)
            self.assertEqual(sent_res.recipients, 2)
            self.assertIn("Living Room: mysuru/sample.mp3", sent_res.message)
            self.assertIn("Listener bbb333: Live Radio", sent_res.message)

            # Unchanged snapshot deduplicated
            dup_res = service.send_update()
            self.assertFalse(dup_res.sent)
            self.assertEqual(dup_res.reason, "unchanged_suppressed")

            # Forced send bypasses deduplication
            forced_res = service.send_update(force=True)
            self.assertTrue(forced_res.sent)
            self.assertEqual(forced_res.recipients, 2)

    def test_not_configured_without_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "telegram.yaml"
            service = TelegramReporterService(
                presence_provider=_FakePresence(_FakeSnapshot(profiles=(), recordings=())),
                config_provider=YamlTelegramConfigProvider(cfg_path),
                transport=_FakeTransport(),
                bot_token="",
                chat_ids=(),
            )
            status = service.get_status()
            self.assertFalse(status.configured)
            res = service.send_update(force=True)
            self.assertFalse(res.sent)
            self.assertEqual(res.reason, "not_configured")


if __name__ == "__main__":
    unittest.main()
