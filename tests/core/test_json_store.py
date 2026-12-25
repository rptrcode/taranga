"""Unit tests for the thread-safe, in-memory-cached atomic JsonFileStore."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from app.core.json_store import JsonFileStore


class JsonFileStoreTests(unittest.TestCase):
    def test_missing_file_uses_default_without_writing_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "state" / "sample.json"
            store = JsonFileStore(path, default_factory=lambda: {"items": []})

            first = store.read()
            self.assertEqual(first, {"items": []})
            self.assertFalse(path.exists())

            # Mutating the returned copy must not leak into the cache.
            first["items"].append("local-only")
            self.assertEqual(store.read(), {"items": []})

    def test_reads_serve_from_memory_without_touching_disk(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.json"
            store = JsonFileStore(path, default_factory=lambda: {"count": 0})
            store.mutate(lambda d: d.__setitem__("count", 1))
            self.assertTrue(path.is_file())

            with patch.object(Path, "read_text", side_effect=AssertionError("disk read not expected")):
                self.assertEqual(store.read(), {"count": 1})
                self.assertEqual(store.read(), {"count": 1})

    def test_noop_mutate_does_not_rewrite_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.json"
            store = JsonFileStore(path, default_factory=lambda: {"count": 0})
            store.mutate(lambda d: d.__setitem__("count", 1))
            before = path.stat().st_mtime_ns

            store.mutate(lambda d: None)
            after = path.stat().st_mtime_ns
            self.assertEqual(before, after)

    def test_concurrent_mutations_preserve_all_updates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "concurrent.json"
            store = JsonFileStore(path, default_factory=lambda: {"keys": {}})

            def _worker(idx: int) -> None:
                for step in range(10):
                    store.mutate(lambda d, k=f"t{idx}_{step}": d["keys"].__setitem__(k, True))

            threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()

            reloaded = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(len(reloaded["keys"]), 60)

    def test_corrupt_json_falls_back_to_default(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "corrupt.json"
            path.write_text("{broken json", encoding="utf-8")
            store = JsonFileStore(path, default_factory=lambda: {"ok": True})
            self.assertEqual(store.read(), {"ok": True})


if __name__ == "__main__":
    unittest.main()
