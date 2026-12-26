"""Unit tests for Step 13 (`app/modules/pipeline/colab/` — Colab GPU batch runner & OCI config)."""

from __future__ import annotations

import io
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from app.modules.pipeline.colab import (
    ColabCliStageRunner,
    YamlOciConfigProvider,
    build_colab_batches,
    discover_pending_wavs,
    pack_batch_bundle,
    parse_gpu_preferences,
    unpack_batch_results,
)


class ColabRunnerTests(unittest.TestCase):
    """Verifies GPU preference parsing, batching, bundle pack/unpack, dry-run, retry/fallback, and cleanup."""

    def test_parse_gpu_preferences(self) -> None:
        self.assertEqual(parse_gpu_preferences("L4", allow_t4_fallback=False), ["L4"])
        self.assertEqual(parse_gpu_preferences("L4", allow_t4_fallback=True), ["L4", "T4"])
        self.assertEqual(parse_gpu_preferences("auto"), ["L4", "T4"])
        self.assertEqual(parse_gpu_preferences("A100,L4"), ["A100", "L4"])

    def test_discover_and_batch_wavs_by_day_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st_dir = root / "AIR_Mysuru"
            st_dir.mkdir()
            for day in ("191226", "201226", "211226"):
                (st_dir / f"{day}_0600_16k.wav").write_bytes(b"wav")
            wavs = discover_pending_wavs(root)
            self.assertEqual(len(wavs), 3)
            batches = build_colab_batches(wavs, batch_days=2)
            self.assertEqual(len(batches), 2)
            self.assertEqual(batches[0].dates, ["191226", "201226"])
            self.assertEqual(batches[1].dates, ["211226"])

            # max_batch_wavs=2 splits 3 WAVs across 2 batches even when batch_days=5.
            capped = build_colab_batches(wavs, batch_days=5, max_batch_wavs=2)
            self.assertEqual(len(capped), 2)
            self.assertEqual(len(capped[0].wav_items), 2)
            self.assertEqual(len(capped[1].wav_items), 1)

    def test_pack_bundle_and_unpack_results_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_dir = root / "pending" / "AIR_Mysuru"
            wav_dir.mkdir(parents=True)
            wav = wav_dir / "211226_0600_16k.wav"
            wav.write_bytes(b"RIFFdata")

            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text("stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n", encoding="utf-8")
            headings_yaml = root / "program_headings.yaml"
            headings_yaml.write_text("common_program_headings:\n  ಚಿಂತನ: [ಚಿಂತನ]\n", encoding="utf-8")
            pipeline_yaml = root / "pipeline.yaml"
            pipeline_yaml.write_text(
                "bulletin_defaults:\n  tolerance_minutes: 20\nbulletin_windows:\n"
                "  AIR_Mysuru:\n"
                "    - window: '06:00-06:05'\n      includes_next_day: false\n"
                "    - window: '18:00-18:05'\n      includes_next_day: true\n",
                encoding="utf-8",
            )
            reg_dir = root / "regular_programs"
            reg_dir.mkdir()
            (reg_dir / "AIR_Mysuru.yaml").write_text(
                "station_id: AIR_Mysuru\nprograms:\n"
                "  - time: '06:00'\n    title:\n      kn: 'ಕಾರ್ಯಕ್ರಮಗಳು'\n      en: 'Programs'\n"
                "  - time: '08:30'\n    days: [Monday]\n    title:\n      kn: 'ಆಯುಷ್ವಾಣಿ'\n      en: 'Ayushvani'\n",
                encoding="utf-8",
            )

            batches = build_colab_batches([("AIR_Mysuru", wav)], batch_days=5)
            bundle = root / "batch_1.tar.gz"
            added = pack_batch_bundle(
                batches[0],
                bundle,
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                pipeline_config_path=pipeline_yaml,
                regular_programs_dir=reg_dir,
            )
            self.assertGreaterEqual(added, 6)
            with tarfile.open(bundle, "r:gz") as tar:
                names = set(tar.getnames())
                glossary_raw = tar.extractfile("glossary.json")
                schedule_raw = tar.extractfile("schedule.yaml")
                regular_raw = tar.extractfile("regular_programs.yaml")
                self.assertIsNotNone(glossary_raw)
                self.assertIsNotNone(schedule_raw)
                self.assertIsNotNone(regular_raw)
                import json as _json
                import yaml as _yaml

                glossary_data = _json.loads(glossary_raw.read().decode("utf-8"))
                schedule_data = _yaml.safe_load(schedule_raw.read().decode("utf-8"))
                regular_data = _yaml.safe_load(regular_raw.read().decode("utf-8"))
                unpack_dir = root / "unpacked_work"
                unpack_dir.mkdir()
                tar.extractall(unpack_dir, filter="data")
            self.assertIn("glossary.json", names)
            self.assertIn("station_config.json", names)
            self.assertIn("schedule.yaml", names)
            self.assertIn("regular_programs.yaml", names)
            self.assertIn("AIR_Mysuru/211226_0600_16k.wav", names)
            self.assertIn("ಚಿಂತನ", glossary_data["manual_words"])
            self.assertIsInstance(glossary_data["glossary"], dict)
            self.assertIsInstance(glossary_data["stopwords"], list)
            self.assertIsInstance(regular_data.get("AIR_Mysuru"), list)
            self.assertEqual(schedule_data["streams"][0]["station_id"], "AIR_Mysuru")
            self.assertTrue(schedule_data["streams"][0]["bulletins"]["1800"]["includes_next_day"])

            # Verify Colab worker's `load_station_config()` loads both schedule.yaml and regular_programs.yaml
            # (compiled via AST so Colab-only GPU deps like librosa/torch aren't required locally).
            import ast
            import json as _json_mod
            import logging
            import re as _re_mod

            worker_src = (Path(__file__).resolve().parents[3] / "colab" / "daily_merged_pipeline.py").read_text(
                encoding="utf-8"
            )
            tree = ast.parse(worker_src)
            fn_node = next(
                n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "load_station_config"
            )
            ns: dict[str, object] = {"Path": Path, "json": _json_mod, "re": _re_mod, "logging": logging}
            exec(compile(ast.Module(body=[fn_node], type_ignores=[]), "daily_merged_pipeline.py", "exec"), ns)
            load_station_config = ns["load_station_config"]
            assert callable(load_station_config)

            loaded = load_station_config(
                unpack_dir / "station_config.json",
                logging.getLogger("test_colab_worker"),
                schedule_path=unpack_dir / "schedule.yaml",
                regular_programs_path=unpack_dir / "regular_programs.yaml",
            )
            self.assertIn("AIR_Mysuru", loaded["bulletin_schedules"])
            self.assertTrue(loaded["bulletin_schedules"]["AIR_Mysuru"]["1800"]["includes_next_day"])
            self.assertIn("0600", loaded["stations"]["AIR_Mysuru"]["regular_slots"])
            self.assertIn("0830", loaded["stations"]["AIR_Mysuru"]["weekly_slots"]["Monday"])
            # Also confirm regular_programs.yaml still loads when schedule.yaml is absent.
            loaded_no_sched = load_station_config(
                unpack_dir / "station_config.json",
                logging.getLogger("test_colab_worker"),
                schedule_path=unpack_dir / "missing_schedule.yaml",
                regular_programs_path=unpack_dir / "regular_programs.yaml",
            )
            self.assertIn("0600", loaded_no_sched["stations"]["AIR_Mysuru"]["regular_slots"])

            # Build a fake results tarball including a path-traversal member that must be ignored.
            results_tar = root / "results_1.tar.gz"
            with tarfile.open(results_tar, "w:gz") as tar:
                for name, body in (
                    ("AIR_Mysuru/211226_combined_clean_kannada.txt", b"0610 test"),
                    ("../escape.txt", b"bad"),
                ):
                    info = tarfile.TarInfo(name=name)
                    info.size = len(body)
                    tar.addfile(info, io.BytesIO(body))

            out_dir = root / "transcripts"
            written = unpack_batch_results(results_tar, transcripts_dir=out_dir)
            self.assertEqual(len(written), 1)
            self.assertEqual((out_dir / "AIR_Mysuru" / "211226_combined_clean_kannada.txt").read_text(), "0610 test")
            self.assertFalse((root / "escape.txt").exists())

    def test_runner_dry_run_and_apply_with_gpu_fallback_and_cleanup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pending = root / "pending_wavs" / "AIR_Mysuru"
            pending.mkdir(parents=True)
            wav = pending / "211226_0600_16k.wav"
            wav.write_bytes(b"RIFF")

            transcripts = root / "transcripts"
            worker = root / "daily_merged_pipeline.py"
            worker.write_text("print('ok')\n", encoding="utf-8")
            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text("stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n", encoding="utf-8")
            headings_yaml = root / "program_headings.yaml"
            headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")
            oci_yaml = root / "oci.yaml"
            oci_yaml.write_text(
                f"colab:\n  default_gpu: L4\n  provision_retries: 0\n  provision_retry_wait_sec: 0\n"
                f"  upload_retries: 2\n  upload_retry_wait_sec: 0\n"
                f"  pipeline_script: {worker}\n",
                encoding="utf-8",
            )

            commands: list[list[str]] = []
            exec_stdins: list[str] = []
            upload_attempts = {"batch": 0}

            def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
                commands.append(cmd)
                if cmd[1] == "exec":
                    self.assertIn("--timeout", cmd)
                    self.assertIsNotNone(input_text)
                    exec_stdins.append(input_text or "")
                # Simulate L4 unavailable -> falls back to T4.
                if cmd[1] == "new" and "L4" in cmd:
                    return subprocess.CompletedProcess(cmd, 1, "", "L4 unavailable")
                # Simulate transient upload timeout on first batch upload attempt -> retries and succeeds.
                if cmd[1] == "upload" and "batch_1.tar.gz" in cmd[-1]:
                    upload_attempts["batch"] += 1
                    if upload_attempts["batch"] == 1:
                        return subprocess.CompletedProcess(cmd, 1, "", "TimeoutError: The write operation timed out")
                if cmd[1] == "download":
                    dst = Path(cmd[-1])
                    with tarfile.open(dst, "w:gz") as tar:
                        body = b"0610 Geetharadhana."
                        info = tarfile.TarInfo(name="AIR_Mysuru/211226_combined_english.txt")
                        info.size = len(body)
                        tar.addfile(info, io.BytesIO(body))
                return subprocess.CompletedProcess(cmd, 0, "ok", "")

            runner = ColabCliStageRunner(
                oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=root),
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                cmd_runner=fake_cmd,
                sleep_fn=lambda _s: None,
            )

            # 1. Dry-run executes zero subprocesses and honors date_mode='last_days' filtering.
            (pending / "201226_0600_16k.wav").write_bytes(b"RIFF")
            from datetime import date as _date

            dry = runner.run_colab(
                pending_wavs_dir=root / "pending_wavs",
                transcripts_dir=transcripts,
                gpu="L4",
                date_mode="last_days",
                last_days=1,
                local_today=_date(2026, 12, 22),
                apply=False,
            )
            self.assertEqual(dry["status"], "dry_run")
            self.assertEqual(dry["pending_wavs"], 1)
            self.assertEqual(dry["batch_details"][0]["dates"], ["211226"])
            self.assertEqual(commands, [])
            (pending / "201226_0600_16k.wav").unlink()

            # 2. Apply provisions T4 fallback, unpacks transcript, cleans WAV, and stops session.
            with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
                live = runner.run_colab(
                    pending_wavs_dir=root / "pending_wavs",
                    transcripts_dir=transcripts,
                    gpu="L4",
                    allow_t4_fallback=True,
                    apply=True,
                )
            self.assertEqual(live["status"], "completed")
            self.assertEqual(live["selected_gpu"], "T4")
            self.assertEqual(live["transcripts_written"], 1)
            self.assertEqual(live["wavs_cleaned"], 1)
            self.assertFalse(wav.exists())
            self.assertTrue((transcripts / "AIR_Mysuru" / "211226_combined_english.txt").is_file())
            self.assertEqual(commands[-1][1], "stop")
            self.assertEqual(len(exec_stdins), 1)
            self.assertIn("daily_merged_pipeline.py", exec_stdins[0])
            self.assertIn("subprocess.Popen", exec_stdins[0])
            self.assertIn("sys.stdout.write", exec_stdins[0])

    def test_streamed_cmd_emits_local_silence_heartbeat(self) -> None:
        import sys as _sys

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            oci_yaml = root / "oci.yaml"
            oci_yaml.write_text("colab:\n  heartbeat_interval_sec: 0.1\n", encoding="utf-8")
            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text("stations: {}\n", encoding="utf-8")
            headings_yaml = root / "headings.yaml"
            headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")

            emitted: list[str] = []
            provider = YamlOciConfigProvider(oci_yaml, project_root=root)
            self.assertAlmostEqual(provider.get_config().heartbeat_interval_sec, 0.1)

            runner = ColabCliStageRunner(
                oci_config_provider=provider,
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                emit=emitted.append,
            )
            proc = runner._invoke_cmd(
                [_sys.executable, "-c", "import time; time.sleep(0.28); print('done', flush=True)"],
                label="exec batch 1",
                stream=True,
                heartbeat_interval_sec=0.1,
            )
            self.assertEqual(proc.returncode, 0)
            self.assertTrue(any("[colab hb] exec batch 1" in line for line in emitted), emitted)
            self.assertIn("done", emitted)

    def test_incremental_auto_glossary_cache_updates_without_rescanning(self) -> None:
        import json as _json
        from app.modules.pipeline.glossary_stage import update_auto_glossary_cache

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            t_dir = root / "transcripts" / "AIR_Mysuru"
            t_dir.mkdir(parents=True)
            f1 = t_dir / "201226_combined_clean_kannada.txt"
            f1.write_text("0600 ಕಾರ್ಯಕ್ರಮ ಸಂಗೀತ ಕಾರ್ಯಕ್ರಮ\n", encoding="utf-8")
            cache_path = root / "state" / "glossary_cache.json"

            # 1) Initial scan reads f1 and persists cache.
            auto1, count1, stats1 = update_auto_glossary_cache(
                transcripts_dir=root / "transcripts",
                cache_path=cache_path,
                min_frequency=2,
                min_length=3,
                stopwords=["ಸಂಗೀತ"],
            )
            self.assertEqual(auto1, {"ಕಾರ್ಯಕ್ರಮ": 2})
            self.assertEqual(count1, 1)
            self.assertEqual(stats1, {"scanned": 1, "cached": 0, "pruned": 0})
            self.assertTrue(cache_path.is_file())

            # 2) Second call with unchanged files reuses cache (0 scanned, 1 cached).
            mtime_before = cache_path.stat().st_mtime_ns
            auto2, count2, stats2 = update_auto_glossary_cache(
                transcripts_dir=root / "transcripts",
                cache_path=cache_path,
                min_frequency=2,
                min_length=3,
                stopwords=["ಸಂಗೀತ"],
            )
            self.assertEqual(auto2, {"ಕಾರ್ಯಕ್ರಮ": 2})
            self.assertEqual(count2, 1)
            self.assertEqual(stats2, {"scanned": 0, "cached": 1, "pruned": 0})
            self.assertEqual(cache_path.stat().st_mtime_ns, mtime_before)

            # 3) Adding a second file scans only the new file and updates counts.
            f2 = t_dir / "211226_combined_clean_kannada.txt"
            f2.write_text("0610 ಕಾರ್ಯಕ್ರಮ ಪ್ರಸಾರ ಪ್ರಸಾರ\n", encoding="utf-8")
            auto3, count3, stats3 = update_auto_glossary_cache(
                transcripts_dir=root / "transcripts",
                cache_path=cache_path,
                min_frequency=2,
                min_length=3,
                stopwords=[],
            )
            self.assertEqual(auto3, {"ಕಾರ್ಯಕ್ರಮ": 3, "ಪ್ರಸಾರ": 2})
            self.assertEqual(count3, 2)
            self.assertEqual(stats3, {"scanned": 1, "cached": 1, "pruned": 0})

            # 4) Deleting f2 prunes its counts cleanly.
            f2.unlink()
            auto4, count4, stats4 = update_auto_glossary_cache(
                transcripts_dir=root / "transcripts",
                cache_path=cache_path,
                min_frequency=2,
                min_length=3,
                stopwords=[],
            )
            self.assertEqual(auto4, {"ಕಾರ್ಯಕ್ರಮ": 2})
            self.assertEqual(count4, 1)
            self.assertEqual(stats4, {"scanned": 0, "cached": 1, "pruned": 1})

            # 5) End-to-end pack_batch_bundle populates glossary.json with auto terms + stopwords.
            wav_dir = root / "pending" / "AIR_Mysuru"
            wav_dir.mkdir(parents=True)
            wav = wav_dir / "211226_0600_16k.wav"
            wav.write_bytes(b"RIFF")
            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text("stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n", encoding="utf-8")
            headings_yaml = root / "program_headings.yaml"
            headings_yaml.write_text(
                "glossary_auto:\n  min_frequency: 2\n  min_length: 3\n  stopwords: [ಸಂಗೀತ]\n"
                "common_program_headings:\n  ಚಿಂತನ: []\n",
                encoding="utf-8",
            )
            batches = build_colab_batches([("AIR_Mysuru", wav)], batch_days=5)
            bundle = root / "batch_1.tar.gz"
            pack_batch_bundle(
                batches[0],
                bundle,
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                existing_transcripts_dir=root / "transcripts",
                glossary_cache_path=cache_path,
            )
            with tarfile.open(bundle, "r:gz") as tar:
                glossary_data = _json.loads(tar.extractfile("glossary.json").read().decode("utf-8"))
            self.assertEqual(glossary_data["glossary"], {"ಕಾರ್ಯಕ್ರಮ": 2})
            self.assertEqual(glossary_data["stopwords"], ["ಸಂಗೀತ"])
            self.assertEqual(glossary_data["files_scanned"], 1)


if __name__ == "__main__":
    unittest.main()


def test_resolve_colab_binary_finds_user_local_bin_with_minimal_path(
    tmp_path: Path, monkeypatch
) -> None:
    """Under systemd/cron minimal PATH, resolve_colab_binary() still finds ~/.local/bin/colab."""
    from app.modules.pipeline.colab.runner import resolve_colab_binary

    fake_home = tmp_path / "home"
    local_bin = fake_home / ".local" / "bin"
    local_bin.mkdir(parents=True)
    colab_exe = local_bin / "colab"
    colab_exe.write_text("#!/bin/sh\necho ok\n", encoding="utf-8")
    colab_exe.chmod(0o755)

    monkeypatch.setenv("PATH", "/nonexistent")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    assert resolve_colab_binary("colab") == str(colab_exe)
