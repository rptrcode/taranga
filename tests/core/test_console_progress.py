"""Unit tests for TTY-aware inline console progress updates."""

from __future__ import annotations

import io
import unittest

from app.core.console_progress import InlineProgressEmitter, is_transient_progress_line


class ConsoleProgressTests(unittest.TestCase):
    def test_transient_line_detection(self) -> None:
        self.assertTrue(is_transient_progress_line("pull [261226] AIR_Dharwad: 1/70 0730_261226.m4a"))
        self.assertTrue(is_transient_progress_line("prep [3/12] AIR_Mysuru/291226_0600.wav"))
        self.assertTrue(is_transient_progress_line("maintenance cleanup [2026-11-11] AIR_Dharwad: 11/9297 checked (bad=0)"))
        self.assertTrue(is_transient_progress_line("[colab] Batch 1/2: uploading WAV 2/5 (AIR_Mysuru/a.wav, 1.2 MB)"))
        # Stage headers, summaries, and errors must remain persistent lines.
        self.assertFalse(is_transient_progress_line("stage: pull"))
        self.assertFalse(is_transient_progress_line("pull [261226] AIR_Dharwad: done (10 file(s))"))
        self.assertFalse(is_transient_progress_line("maintenance cleanup: scanned=100 cached=90 bad=0"))
        self.assertFalse(is_transient_progress_line("Error: rsync failed"))

    def test_tty_overwrites_inline_and_flushes_newline_before_persistent_line(self) -> None:
        buf = io.StringIO()
        emitter = InlineProgressEmitter(stream=buf, force_tty=True)
        emitter("stage: extract")
        emitter("maintenance cleanup [2026-11-11] AIR_Dharwad: 1/100 checked (bad=0)")
        emitter("maintenance cleanup [2026-11-11] AIR_Dharwad: 2/100 checked (bad=0)")
        emitter("maintenance cleanup: scanned=100 cached=98 bad=0")
        emitter.finish()

        out = buf.getvalue()
        self.assertIn("stage: extract\n", out)
        self.assertIn("\rmaintenance cleanup [2026-11-11] AIR_Dharwad: 1/100 checked (bad=0)\x1b[K", out)
        self.assertIn("\rmaintenance cleanup [2026-11-11] AIR_Dharwad: 2/100 checked (bad=0)\x1b[K\n", out)
        self.assertTrue(out.endswith("maintenance cleanup: scanned=100 cached=98 bad=0\n"))

    def test_non_tty_emits_plain_lines_without_ansi_codes(self) -> None:
        buf = io.StringIO()
        emitter = InlineProgressEmitter(stream=buf, force_tty=False)
        emitter("maintenance cleanup [2026-11-11] AIR_Dharwad: 1/100 checked (bad=0)")
        emitter("maintenance cleanup [2026-11-11] AIR_Dharwad: 2/100 checked (bad=0)")
        emitter.finish()

        out = buf.getvalue()
        self.assertNotIn("\r", out)
        self.assertNotIn("\x1b[K", out)
        self.assertEqual(len(out.splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
