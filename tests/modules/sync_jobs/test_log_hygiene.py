"""Unit tests for #45 Sync/Console Log Rotation & Secret Redaction."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
import unittest

from app.modules.sync_jobs.log_hygiene import prune_old_logs, redact_log_text


class TestLogHygiene(unittest.TestCase):
    def test_redact_log_text_scrubs_tokens_passwords_and_private_urls(self) -> None:
        raw = "\n".join(
            [
                "POST https://api.telegram.org/bot123456:AAFakeSecretToken99/sendMessage",
                "curl https://admin:supersecret@internal.example.com/pull?token=abc123&sig=xyz789",
                "Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.fake.sig",
                "Cookie: taranga_admin=session-secret-cookie",
                "TARANGA_ADMIN_PASSWORD=my-admin-pass HF_TOKEN=hf_abcdefghijklmnopqrstuvwxyz123456",
                "taranga auth login --password cli-secret-val",
                "key=AIzaSyDummyKeyValue1234567890abcdefg",
                "-----BEGIN OPENSSH PRIVATE KEY-----\nAAAAB3NzaC1yc2EAAA\n-----END OPENSSH PRIVATE KEY-----",
                "Normal sync line: AIR_Mysuru 2026-12-26 12 slots extracted",
            ]
        )

        scrubbed = redact_log_text(raw)

        for secret in (
            "123456:AAFakeSecretToken99",
            "admin:supersecret",
            "abc123",
            "xyz789",
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.fake.sig",
            "session-secret-cookie",
            "my-admin-pass",
            "hf_abcdefghijklmnopqrstuvwxyz123456",
            "cli-secret-val",
            "AIzaSyDummyKeyValue1234567890abcdefg",
            "AAAAB3NzaC1yc2EAAA",
        ):
            self.assertNotIn(secret, scrubbed)

        self.assertIn("https://api.telegram.org/bot[REDACTED]/sendMessage", scrubbed)
        self.assertIn("https://[REDACTED]@internal.example.com/pull?token=[REDACTED]&sig=[REDACTED]", scrubbed)
        self.assertIn("Authorization: Bearer [REDACTED]", scrubbed)
        self.assertIn("Cookie: [REDACTED]", scrubbed)
        self.assertIn("[REDACTED_PRIVATE_KEY]", scrubbed)
        self.assertIn("Normal sync line: AIR_Mysuru 2026-12-26 12 slots extracted", scrubbed)

    def test_prune_old_logs_enforces_count_age_and_active_protection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            logs_dir = Path(tmp)
            now_ts = 1_800_000_000.0
            day = 86400.0

            # 4 job logs: job_1 (20d old), job_2 (10d old), job_3 (2d old), job_4 (1d old)
            specs = [
                ("job_1.log", now_ts - 20 * day, "old-job-1"),
                ("job_2.log", now_ts - 10 * day, "mid-job-2"),
                ("job_3.log", now_ts - 2 * day, "new-job-3"),
                ("job_4.log", now_ts - 1 * day, "newest-job-4"),
                ("cli_old.log", now_ts - 30 * day, "old-cli"),
                ("cli_recent.log", now_ts - 1 * day, "new-cli"),
                ("unrelated.txt", now_ts - 90 * day, "keep-me"),
            ]
            for name, mtime, content in specs:
                p = logs_dir / name
                p.write_text(content, encoding="utf-8")
                os.utime(p, (mtime, mtime))

            # Dry run protects job_1 if active, prunes job_2 (over count=2) and cli_old (over age=14d)
            preview = prune_old_logs(
                logs_dir,
                max_age_days=14,
                max_job_logs=2,
                max_console_logs=5,
                active_log_paths={logs_dir / "job_1.log"},
                dry_run=True,
                now_ts=now_ts,
            )
            self.assertTrue(preview["dry_run"])
            self.assertEqual(preview["deleted_files"], ["cli_old.log", "job_2.log"])
            self.assertTrue((logs_dir / "job_2.log").is_file())
            self.assertTrue((logs_dir / "cli_old.log").is_file())

            # Real prune deletes only the prunable files and leaves active + unrelated files intact
            applied = prune_old_logs(
                logs_dir,
                max_age_days=14,
                max_job_logs=2,
                max_console_logs=5,
                active_log_paths={logs_dir / "job_1.log"},
                dry_run=False,
                now_ts=now_ts,
            )
            self.assertFalse(applied["dry_run"])
            self.assertEqual(applied["deleted_count"], 2)
            self.assertEqual(applied["deleted_files"], ["cli_old.log", "job_2.log"])
            self.assertTrue((logs_dir / "job_1.log").is_file())
            self.assertTrue((logs_dir / "job_3.log").is_file())
            self.assertTrue((logs_dir / "job_4.log").is_file())
            self.assertTrue((logs_dir / "cli_recent.log").is_file())
            self.assertTrue((logs_dir / "unrelated.txt").is_file())
            self.assertFalse((logs_dir / "job_2.log").is_file())
            self.assertFalse((logs_dir / "cli_old.log").is_file())


if __name__ == "__main__":
    unittest.main()
