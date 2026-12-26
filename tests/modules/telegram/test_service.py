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
        self.silent_flags: list[bool] = []

    def send_message(
        self,
        *,
        bot_token: str,
        chat_id: str,
        text: str,
        api_base_url: str,
        timeout_seconds: float,
        disable_notification: bool = False,
    ) -> None:
        self.sent.append((chat_id, text))
        self.silent_flags.append(bool(disable_notification))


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

    def test_file_switch_suppressed_within_configured_interval_and_live_reloaded(self) -> None:
        from datetime import datetime, timedelta, timezone

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "telegram.yaml"
            cfg_path.write_text(
                yaml.safe_dump(
                    {
                        "enabled": True,
                        "interval_seconds": 600,
                        "suppress_when_idle": True,
                        "deduplicate_unchanged": True,
                    }
                ),
                encoding="utf-8",
            )
            cur_time = [datetime(2026, 12, 26, 8, 0, 0, tzinfo=timezone.utc)]
            presence = _FakePresence(
                _FakeSnapshot(
                    profiles=(_FakeProfile("aaa111222", "Living Room", True),),
                    recordings=(_FakeRecording("mysuru/file1.m4a", ("aaa111222",)),),
                )
            )
            transport = _FakeTransport()
            service = TelegramReporterService(
                presence_provider=presence,
                config_provider=YamlTelegramConfigProvider(cfg_path),
                transport=transport,
                bot_token="fake-token",
                chat_ids=("1001",),
                now_provider=lambda: cur_time[0],
            )

            # First playback sends immediately
            res1 = service.send_update()
            self.assertTrue(res1.sent)
            self.assertEqual(res1.active_listeners, 1)
            self.assertEqual(len(transport.sent), 1)
            self.assertAlmostEqual(service.get_next_send_delay_seconds(), 600.0)

            # Player switches to file2 after 2 minutes -> suppressed by interval_seconds (600s)
            cur_time[0] += timedelta(minutes=2)
            presence.snapshot = _FakeSnapshot(
                profiles=(_FakeProfile("aaa111222", "Living Room", True),),
                recordings=(_FakeRecording("mysuru/file2.m4a", ("aaa111222",)),),
            )
            res2 = service.send_update()
            self.assertFalse(res2.sent)
            self.assertEqual(res2.reason, "interval_suppressed")
            self.assertEqual(res2.active_listeners, 1)
            self.assertEqual(len(transport.sent), 1)
            self.assertAlmostEqual(service.get_next_send_delay_seconds(), 480.0)

            # After 10 minutes total, switched file is reported once
            cur_time[0] += timedelta(minutes=8)
            res3 = service.send_update()
            self.assertTrue(res3.sent)
            self.assertIn("mysuru/file2.m4a", res3.message)
            self.assertEqual(len(transport.sent), 2)

            # Lowering interval_seconds in YAML live takes effect without restart
            cfg_path.write_text(
                yaml.safe_dump(
                    {
                        "enabled": True,
                        "interval_seconds": 120,
                        "suppress_when_idle": True,
                        "deduplicate_unchanged": True,
                    }
                ),
                encoding="utf-8",
            )
            cur_time[0] += timedelta(seconds=120)
            presence.snapshot = _FakeSnapshot(
                profiles=(_FakeProfile("aaa111222", "Living Room", True),),
                recordings=(_FakeRecording("mysuru/file3.m4a", ("aaa111222",)),),
            )
            res4 = service.send_update()
            self.assertTrue(res4.sent)
            self.assertIn("mysuru/file3.m4a", res4.message)

            # force=True bypasses interval cooldown
            presence.snapshot = _FakeSnapshot(
                profiles=(_FakeProfile("aaa111222", "Living Room", True),),
                recordings=(_FakeRecording("mysuru/file4.m4a", ("aaa111222",)),),
            )
            res5 = service.send_update(force=True)
            self.assertTrue(res5.sent)
            self.assertIn("mysuru/file4.m4a", res5.message)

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

    def test_proactive_ops_alerts_batching_cooldown_recovery_and_quiet_hours(self) -> None:
        from datetime import datetime, timezone
        import os

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive_dir = root / "fm_archive"
            (archive_dir / "Week52" / "251226_Thursday" / "AIR_Mysuru").mkdir(parents=True)
            stale_file = archive_dir / "Week52" / "251226_Thursday" / "AIR_Mysuru" / "0600_251226.m4a"
            stale_file.write_bytes(b"audio")

            pending_dir = root / "pending_wavs"
            pending_dir.mkdir(parents=True)
            for idx in range(3):
                (pending_dir / f"clip_{idx}.wav").write_bytes(b"wav")

            # 10:00 IST (04:30 UTC) — outside quiet hours, past 08:00 IST digest
            cur_time = [datetime(2026, 12, 26, 4, 30, tzinfo=timezone.utc)]
            old_ts = cur_time[0].timestamp() - (30 * 3600)
            os.utime(stale_file, (old_ts, old_ts))

            cfg_path = root / "telegram.yaml"
            cfg_path.write_text(
                yaml.safe_dump(
                    {
                        "enabled": True,
                        "ops_alerts": {
                            "enabled": True,
                            "cooldown_seconds": 3600,
                            "quiet_hours_ist": "23:00-07:00",
                            "quiet_hours_mode": "silent",
                            "min_disk_free_gb": 0,
                            "max_disk_used_pct": 0,
                            "stale_station_hours": 24,
                            "ignored_stations": ["FM_Amrutvarshini"],
                            "min_colab_cu": 10.0,
                            "max_pending_wavs": 2,
                            "corrupt_audio_spike_threshold": 3,
                            "check_live_streams": True,
                            "daily_digest_enabled": True,
                            "daily_digest_time_ist": "08:00",
                        },
                    }
                ),
                encoding="utf-8",
            )

            transport = _FakeTransport()
            stream_ok = [False]
            service = TelegramReporterService(
                presence_provider=_FakePresence(_FakeSnapshot(profiles=(), recordings=())),
                config_provider=YamlTelegramConfigProvider(cfg_path),
                transport=transport,
                bot_token="fake-token",
                chat_ids=("1001",),
                now_provider=lambda: cur_time[0],
                archive_dir=archive_dir,
                pending_wavs_dir=pending_dir,
                stations_manifest_provider=lambda: [
                    {"id": "AIR_Mysuru", "live_stream_url": "https://example.test/mysuru.m3u8"},
                    {"id": "FM_Amrutvarshini", "live_stream_url": ""},
                ],
                colab_usage_provider=lambda: {"available": True, "balance_cu": 4.5},
                stream_probe_fn=lambda _u, _t: (stream_ok[0], "HTTP 200" if stream_ok[0] else "HTTP 403"),
            )

            # 1. Periodic ops check batches stale station + pending WAVs + low Colab CU + broken stream into 1 alert + 1 silent daily digest
            res1 = service.run_ops_check()
            self.assertEqual(res1["finding_count"], 4)
            self.assertTrue(res1["alert"]["sent"])
            self.assertTrue(res1["daily_digest"]["sent"])
            self.assertIn("AIR_Mysuru", res1["alert"]["message"])
            self.assertNotIn("FM_Amrutvarshini", res1["alert"]["message"])
            self.assertIn("Pending WAV backlog: 3", res1["alert"]["message"])
            self.assertIn("4.5 CU", res1["alert"]["message"])
            self.assertIn("HTTP 403", res1["alert"]["message"])

            # 2. Immediate repeat is suppressed by cooldown (no spam) and digest is already sent today
            sent_before = len(transport.sent)
            res2 = service.run_ops_check()
            self.assertFalse(res2["alert"]["sent"])
            self.assertFalse(res2["daily_digest"]["sent"])
            self.assertEqual(len(transport.sent), sent_before)

            # 3. Fix stream & pending WAVs -> sends silent recovery notice
            stream_ok[0] = True
            for p in pending_dir.glob("*.wav"):
                p.unlink()
            res3 = service.run_ops_check()
            self.assertIsNotNone(res3["recovery"])
            self.assertTrue(res3["recovery"]["sent"])
            self.assertIn("live_streams", res3["recovery"]["keys"])
            self.assertIn("pending_wavs", res3["recovery"]["keys"])
            self.assertTrue(transport.silent_flags[-1])

            # 4. Immediate failed sync job + corrupt audio spike + silent startup
            fail_res = service.notify_sync_job_failed(
                job_id=77, title="Daily Sync", exit_code=1, summary_text="SSH timeout"
            )
            self.assertTrue(fail_res["sent"])
            self.assertIn("Job #77 Failed", fail_res["message"])

            spike_res = service.notify_corrupt_audio_spike(
                bad_count=4, action="delete", sample_files=["0600_251226.m4a"]
            )
            self.assertTrue(spike_res["sent"])
            self.assertIn("4 corrupt/silent", spike_res["message"])

            start_res = service.notify_service_startup()
            self.assertTrue(start_res["sent"])
            self.assertTrue(start_res["silent"])


if __name__ == "__main__":
    unittest.main()
