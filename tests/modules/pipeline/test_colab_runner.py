"""Unit tests for Step 13 (`app/modules/pipeline/colab/` — Colab GPU batch runner & OCI config)."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from app.core.exceptions import ServiceUnavailableError
from app.modules.pipeline.colab import (
    ColabCliStageRunner,
    YamlOciConfigProvider,
    build_colab_batches,
    discover_pending_wavs,
    pack_batch_bundle,
    parse_gpu_preferences,
    unpack_batch_results,
)
from app.modules.pipeline.colab.lease import parse_session_started_utc


class ColabRunnerTests(unittest.TestCase):
    """Verifies GPU preference parsing, batching, bundle pack/unpack, dry-run, retry/fallback, and cleanup."""

    def test_parse_gpu_preferences(self) -> None:
        self.assertEqual(parse_gpu_preferences(None), ["T4"])
        self.assertEqual(parse_gpu_preferences("invalid"), ["T4"])
        self.assertEqual(parse_gpu_preferences("L4", allow_t4_fallback=False), ["L4"])
        self.assertEqual(parse_gpu_preferences("L4", allow_t4_fallback=True), ["L4", "T4"])
        self.assertEqual(parse_gpu_preferences("auto"), ["L4", "T4"])
        self.assertEqual(parse_gpu_preferences("A100,L4"), ["A100", "L4"])

    def test_session_name_timestamps_use_ist_and_legacy_names_remain_readable(self) -> None:
        expected = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc).timestamp()
        self.assertEqual(parse_session_started_utc("taranga-IST-20270101-153000"), expected)
        self.assertEqual(parse_session_started_utc("taranga-20270101-100000"), expected)

    def test_checked_in_config_defaults_to_t4(self) -> None:
        project_root = Path(__file__).resolve().parents[3]
        cfg = YamlOciConfigProvider(project_root / "config/oci.yaml").get_config()
        self.assertEqual(cfg.default_gpu, "T4")
        self.assertTrue(cfg.allow_t4_fallback)
        self.assertEqual(parse_gpu_preferences(cfg.default_gpu, allow_t4_fallback=cfg.allow_t4_fallback), ["T4"])
        self.assertEqual(cfg.batch_days, 2)
        self.assertEqual(cfg.max_batch_wavs, 10)
        self.assertEqual(cfg.max_session_runtime_sec, 10_200)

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

            same_day = root / "AIR_Mysuru" / "211226_0615_16k.wav"
            same_day.write_bytes(b"wav")
            single_wav_batches = build_colab_batches(
                discover_pending_wavs(root, stations_filter=["AIR_Mysuru"]), batch_days=5, max_batch_wavs=1
            )
            self.assertEqual(len(single_wav_batches), 4)
            self.assertTrue(all(len(batch.wav_items) == 1 for batch in single_wav_batches))

            # Batches must never mix multiple stations even when batch_days and max_batch_wavs allow more items.
            st2 = root / "AIR_Dharwad"
            st2.mkdir()
            (st2 / "211226_0650_16k.wav").write_bytes(b"wav")
            multi_st_batches = build_colab_batches(discover_pending_wavs(root), batch_days=5, max_batch_wavs=10)
            self.assertEqual(len(multi_st_batches), 2)
            self.assertTrue(all(len(batch.stations) == 1 for batch in multi_st_batches))
            self.assertEqual([batch.stations[0] for batch in multi_st_batches], ["AIR_Dharwad", "AIR_Mysuru"])

    def test_manual_batch_days_cannot_exceed_configured_two_day_limit(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pending = root / "pending_wavs" / "AIR_Mysuru"
            pending.mkdir(parents=True)
            for day in ("211226", "221226", "231226"):
                (pending / f"{day}_0600_16k.wav").write_bytes(b"RIFF")
            oci_yaml = root / "oci.yaml"
            oci_yaml.write_text("colab:\n  batch_days: 2\n  max_batch_wavs: 10\n", encoding="utf-8")
            runner = ColabCliStageRunner(
                oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=root),
                station_config_path=root / "stations.yaml",
                program_headings_path=root / "headings.yaml",
                cmd_runner=lambda *_args, **_kwargs: self.fail("dry-run must not call Colab"),
            )

            result = runner.run_colab(
                pending_wavs_dir=root / "pending_wavs",
                transcripts_dir=root / "transcripts",
                gpu="T4",
                batch_days=30,
                apply=False,
            )

        self.assertEqual(result["batches_planned"], 1)
        self.assertEqual(result["batch_details"][0]["dates"], ["211226", "221226"])
        self.assertEqual(result["batch_details"][0]["wav_count"], 2)

    def test_recombine_only_run_does_not_check_or_start_colab_without_wavs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            oci_yaml = root / "oci.yaml"
            oci_yaml.write_text("colab:\n  batch_days: 2\n  max_batch_wavs: 10\n", encoding="utf-8")
            runner = ColabCliStageRunner(
                oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=root),
                station_config_path=root / "stations.yaml",
                program_headings_path=root / "headings.yaml",
                cmd_runner=lambda *_args, **_kwargs: self.fail("Colab must not be queried without WAVs"),
            )

            result = runner.run_colab(
                pending_wavs_dir=root / "pending_wavs",
                transcripts_dir=root / "transcripts",
                gpu="T4",
                recombine_day_keys=[("AIR_Mysuru", "291226")],
                apply=True,
            )

        self.assertEqual(result["status"], "no_pending_wavs")
        self.assertEqual(result["batches_planned"], 0)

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
                # Simulate transient upload timeout on first WAV upload attempt -> retries and succeeds.
                if cmd[1] == "upload" and "batch_1_wav_1.tar.gz" in cmd[-1]:
                    upload_attempts["batch"] += 1
                    if upload_attempts["batch"] == 1:
                        return subprocess.CompletedProcess(cmd, 1, "", "TimeoutError: The write operation timed out")
                if cmd[1] == "download":
                    dst = Path(cmd[-1])
                    with tarfile.open(dst, "w:gz") as tar:
                        for suffix in ("_clean_kannada.txt", "_romanized.txt"):
                            body = b"0610 Geetharadhana."
                            info = tarfile.TarInfo(name=f"AIR_Mysuru/211226_combined{suffix}")
                            info.size = len(body)
                            tar.addfile(info, io.BytesIO(body))
                        manifest = b'{"211226_combined_kannada.txt":["211226_0600_16k_vaani_medium_kannada.txt"]}'
                        info = tarfile.TarInfo(name="AIR_Mysuru/.combined_manifest.json")
                        info.size = len(manifest)
                        tar.addfile(info, io.BytesIO(manifest))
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
            self.assertEqual(live["transcripts_written"], 3)
            self.assertEqual(live["wavs_cleaned"], 1)
            self.assertFalse(wav.exists())
            self.assertTrue((transcripts / "AIR_Mysuru" / "211226_combined_clean_kannada.txt").is_file())
            self.assertTrue((transcripts / "AIR_Mysuru" / "211226_combined_romanized.txt").is_file())
            self.assertEqual(commands[-2][1], "stop")
            self.assertEqual(commands[-1][1], "status")
            self.assertEqual(len(exec_stdins), 1)
            self.assertIn("daily_merged_pipeline.py", exec_stdins[0])
            self.assertIn("subprocess.Popen", exec_stdins[0])
            self.assertIn("sys.stdout.write", exec_stdins[0])
            self.assertIn('"--file-group-size"', exec_stdins[0])
            self.assertIn('"1"', exec_stdins[0])

    def test_runner_processes_only_one_station_batch_and_leaves_later_wavs_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pending = root / "pending_wavs" / "AIR_Mysuru"
            pending.mkdir(parents=True)
            for idx in range(3):
                (pending / f"211226_060{idx}_16k.wav").write_bytes(b"RIFF")
            worker = root / "daily_merged_pipeline.py"
            worker.write_text("print('ok')\n", encoding="utf-8")
            oci_yaml = root / "oci.yaml"
            oci_yaml.write_text(
                f"colab:\n  default_gpu: T4\n  provision_retries: 0\n  max_batch_wavs: 2\n  "
                f"pipeline_script: {worker}\n",
                encoding="utf-8",
            )
            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text("stations: {AIR_Mysuru: {display_name: Mysuru}}\n", encoding="utf-8")
            headings_yaml = root / "program_headings.yaml"
            headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")
            commands: list[list[str]] = []

            def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
                commands.append(cmd)
                if cmd[1] == "download":
                    with tarfile.open(Path(cmd[-1]), "w:gz") as tar:
                        for suffix in ("_clean_kannada.txt", "_romanized.txt"):
                            body = b"completed transcript"
                            info = tarfile.TarInfo(name=f"AIR_Mysuru/211226_combined{suffix}")
                            info.size = len(body)
                            tar.addfile(info, io.BytesIO(body))
                        manifest = (
                            b'{"211226_combined_kannada.txt":['
                            b'"211226_0600_16k_vaani_medium_kannada.txt",'
                            b'"211226_0601_16k_vaani_medium_kannada.txt"]}'
                        )
                        info = tarfile.TarInfo(name="AIR_Mysuru/.combined_manifest.json")
                        info.size = len(manifest)
                        tar.addfile(info, io.BytesIO(manifest))
                return subprocess.CompletedProcess(cmd, 0, "ok", "")

            runner = ColabCliStageRunner(
                oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=root),
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                cmd_runner=fake_cmd,
                sleep_fn=lambda _seconds: None,
            )
            with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
                result = runner.run_colab(
                    pending_wavs_dir=root / "pending_wavs",
                    transcripts_dir=root / "transcripts",
                    gpu="T4",
                    apply=True,
                )
            self.assertEqual(result["pending_wavs"], 3)
            self.assertEqual(result["batches_planned"], 1)
            self.assertEqual(result["batch_details"][0]["wav_count"], 2)
            self.assertEqual(result["batch_details"][0]["day_keys"], [{"station": "AIR_Mysuru", "date": "211226"}])
            self.assertEqual(sum(cmd[1] == "exec" for cmd in commands), 1)
            self.assertEqual(len(list((root / "pending_wavs" / "AIR_Mysuru").glob("*.wav"))), 1)

    def test_partial_colab_failure_keeps_only_incomplete_daily_wavs_pending(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pending = root / "pending_wavs" / "AIR_Mysuru"
            pending.mkdir(parents=True)
            completed_wav = pending / "211226_0600_16k.wav"
            incomplete_wav = pending / "221226_0600_16k.wav"
            completed_wav.write_bytes(b"RIFF")
            incomplete_wav.write_bytes(b"RIFF")
            worker = root / "daily_merged_pipeline.py"
            worker.write_text("print('ok')\n", encoding="utf-8")
            oci_yaml = root / "oci.yaml"
            oci_yaml.write_text(
                f"colab:\n  default_gpu: T4\n  provision_retries: 0\n  max_batch_wavs: 30\n  "
                f"pipeline_script: {worker}\n",
                encoding="utf-8",
            )
            stations_yaml = root / "stations.yaml"
            stations_yaml.write_text("stations: {AIR_Mysuru: {display_name: Mysuru}}\n", encoding="utf-8")
            headings_yaml = root / "program_headings.yaml"
            headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")
            commands: list[list[str]] = []

            def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
                commands.append(cmd)
                if cmd[1] == "exec":
                    return subprocess.CompletedProcess(cmd, 1, "partial work", "simulated later-file failure")
                if cmd[1] == "download":
                    with tarfile.open(Path(cmd[-1]), "w:gz") as tar:
                        for suffix in ("_clean_kannada.txt", "_romanized.txt"):
                            body = b"completed date"
                            info = tarfile.TarInfo(name=f"AIR_Mysuru/211226_combined{suffix}")
                            info.size = len(body)
                            tar.addfile(info, io.BytesIO(body))
                            stale_info = tarfile.TarInfo(name=f"AIR_Mysuru/221226_combined{suffix}")
                            stale_info.size = len(body)
                            tar.addfile(stale_info, io.BytesIO(body))
                        manifest = b'{"211226_combined_kannada.txt":["211226_0600_16k_vaani_medium_kannada.txt"]}'
                        info = tarfile.TarInfo(name="AIR_Mysuru/.combined_manifest.json")
                        info.size = len(manifest)
                        tar.addfile(info, io.BytesIO(manifest))
                return subprocess.CompletedProcess(cmd, 0, "ok", "")

            runner = ColabCliStageRunner(
                oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=root),
                station_config_path=stations_yaml,
                program_headings_path=headings_yaml,
                cmd_runner=fake_cmd,
                sleep_fn=lambda _seconds: None,
            )
            with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
                with self.assertRaises(ServiceUnavailableError):
                    runner.run_colab(
                        pending_wavs_dir=root / "pending_wavs",
                        transcripts_dir=root / "transcripts",
                        gpu="T4",
                        apply=True,
                    )

            self.assertFalse(completed_wav.exists())
            self.assertTrue(incomplete_wav.is_file())
            self.assertTrue((root / "transcripts/AIR_Mysuru/211226_combined_clean_kannada.txt").is_file())
            self.assertTrue((root / "transcripts/AIR_Mysuru/211226_combined_romanized.txt").is_file())
            self.assertTrue(any(cmd[1] == "download" for cmd in commands))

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


def test_colab_worker_collect_station_kannada_terms_uses_defined_regex() -> None:
    """`collect_station_kannada_terms()` in colab/daily_merged_pipeline.py uses `KANNADA_WORD_RE`."""
    import ast
    import re as _re

    script_path = Path(__file__).resolve().parents[3] / "colab" / "daily_merged_pipeline.py"
    source = script_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    # Extract KANNADA_WORD_RE and collect_station_kannada_terms directly from the Colab worker source.
    ns: dict[str, object] = {"re": _re}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "KANNADA_WORD_RE" for t in node.targets
        ):
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(script_path), "exec"), ns)
        elif isinstance(node, ast.FunctionDef) and node.name == "collect_station_kannada_terms":
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(script_path), "exec"), ns)

    collect_fn = ns["collect_station_kannada_terms"]
    titles, words = collect_fn(  # type: ignore[operator]
        {
            "stations": {
                "AIR_Mysuru": {
                    "regular_slots": {"0600": {"kn": "ಪ್ರಭಾತ ಗೀತೆ"}},
                    "weekly_slots": {"Sunday": {"0800": {"kn": "ರಂಗ ಸಂಗೀತ"}}},
                }
            }
        }
    )
    assert titles == ["ಪ್ರಭಾತ ಗೀತೆ", "ರಂಗ ಸಂಗೀತ"]
    assert words == ["ಪ್ರಭಾತ", "ಗೀತೆ", "ರಂಗ", "ಸಂಗೀತ"]


def test_colab_worker_whisper_prompt_respects_token_cap() -> None:
    """`_build_whisper_prompt_ids()` caps prompt length by actual token count (<=120)."""
    import ast
    import logging
    import re as _re

    script_path = Path(__file__).resolve().parents[3] / "colab" / "daily_merged_pipeline.py"
    source = script_path.read_text(encoding="utf-8")
    tree = ast.parse(source)

    class _FakeTensor(list):
        @property
        def shape(self) -> tuple[int]:
            return (len(self),)

        def to(self, *, device: str):
            _ = device
            return self

    class _FakeProcessor:
        def get_prompt_ids(self, text: str, return_tensors: str = "pt") -> _FakeTensor:
            _ = return_tensors
            # Simulate Kannada UTF-8 byte-level BPE (~3 tokens per char).
            return _FakeTensor(range(len(text.encode("utf-8"))))

    ns: dict[str, object] = {
        "re": _re,
        "logging": logging,
        "WhisperProcessor": object,
        "torch": type("_FakeTorch", (), {"Tensor": _FakeTensor, "tensor": lambda data, device="cpu": _FakeTensor(data)}),
    }
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "KANNADA_WORD_RE" for t in node.targets
        ):
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(script_path), "exec"), ns)
        elif isinstance(node, ast.FunctionDef) and node.name in {
            "collect_station_kannada_terms",
            "_build_whisper_prompt_ids",
        }:
            exec(compile(ast.Module(body=[node], type_ignores=[]), str(script_path), "exec"), ns)

    build_fn = ns["_build_whisper_prompt_ids"]
    many_slots = {f"{i:04d}": {"kn": f"ಕಾರ್ಯಕ್ರಮ {i} ಸಂಗೀತ"} for i in range(30)}
    prompt_ids = build_fn(  # type: ignore[operator]
        _FakeProcessor(),
        {"stations": {"AIR_Mysuru": {"regular_slots": many_slots}}},
        "cuda",
        logging.getLogger("test"),
    )
    assert prompt_ids is not None
    assert len(prompt_ids) <= 120


def test_runner_preserves_wavs_when_batch_produces_zero_transcripts(tmp_path: Path) -> None:
    """When Colab returns an empty results tarball (e.g. ASR error), local WAVs must NOT be deleted."""
    from app.core.exceptions import ServiceUnavailableError

    pending = tmp_path / "pending_wavs" / "AIR_Mysuru"
    pending.mkdir(parents=True)
    wav = pending / "211226_0600_16k.wav"
    wav.write_bytes(b"RIFF")

    worker = tmp_path / "daily_merged_pipeline.py"
    worker.write_text("print('ok')\n", encoding="utf-8")
    stations_yaml = tmp_path / "stations.yaml"
    stations_yaml.write_text("stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n", encoding="utf-8")
    headings_yaml = tmp_path / "program_headings.yaml"
    headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")
    oci_yaml = tmp_path / "oci.yaml"
    oci_yaml.write_text(
        f"colab:\n  default_gpu: T4\n  provision_retries: 0\n  upload_retries: 0\n  pipeline_script: {worker}\n",
        encoding="utf-8",
    )

    def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        _ = input_text
        if cmd[1] == "download":
            with tarfile.open(Path(cmd[-1]), "w:gz"):
                pass  # empty results tarball
        return subprocess.CompletedProcess(cmd, 0, "ok", "")

    runner = ColabCliStageRunner(
        oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=tmp_path),
        station_config_path=stations_yaml,
        program_headings_path=headings_yaml,
        cmd_runner=fake_cmd,
        sleep_fn=lambda _s: None,
    )
    with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
        try:
            runner.run_colab(
                pending_wavs_dir=tmp_path / "pending_wavs",
                transcripts_dir=tmp_path / "transcripts",
                gpu="T4",
                apply=True,
            )
            raise AssertionError("Expected ServiceUnavailableError on empty results tarball")
        except ServiceUnavailableError as exc:
            assert "did not produce complete cleaned and romanized transcripts" in exc.detail

    assert wav.is_file(), "Local WAV must be preserved when Colab produces 0 transcripts"


def test_colab_worker_caps_slot_continuation_lines_and_news_tail(tmp_path: Path) -> None:
    """Stage 1.5 must keep short speaker/sponsor continuations but never glue trailing news/songs onto a slot."""
    import importlib.util
    import sys
    import types

    stub_names = ("librosa", "numpy", "soundfile", "torch", "transformers", "transformers.generation", "transformers.generation.streamers")
    stubs: dict[str, object] = {}
    for name in stub_names:
        if name not in sys.modules:
            mod_stub = types.ModuleType(name)
            if name == "numpy":
                setattr(mod_stub, "ndarray", object)
            elif name == "torch":
                setattr(mod_stub, "Tensor", object)
                setattr(mod_stub, "dtype", object)
            elif name == "transformers":
                for attr in (
                    "AutoModelForCausalLM",
                    "AutoTokenizer",
                    "BitsAndBytesConfig",
                    "WhisperForConditionalGeneration",
                    "WhisperProcessor",
                ):
                    setattr(mod_stub, attr, object)
            elif name == "transformers.generation.streamers":
                setattr(mod_stub, "BaseStreamer", object)
            stubs[name] = mod_stub

    project_root = Path(__file__).resolve().parents[3]
    spec = importlib.util.spec_from_file_location("daily_merged_pipeline", project_root / "colab/daily_merged_pipeline.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(mod)

    st_dir = tmp_path / "AIR_Bijapur"
    st_dir.mkdir()
    raw_file = st_dir / "231226_0600_231226_16k_vaani_medium_kannada.txt"
    long_news = "ಲೋಕಸಭೆಯಲ್ಲಿ ಮಸೂದೆ ಅಂಗೀಕಾರವಾಯಿತು. " * 40
    raw_file.write_text(
        "\n".join(
            [
                "0610 ಚಿಂತನ ಕಾರ್ಯಕ್ರಮ.",
                "ಪ್ರಸ್ತುತಿ ಡಾ. ರಮೇಶ್.",
                "2103 ಕ್ರೀಡಾ ಲೋಕ ಕಾರ್ಯಕ್ರಮ.",
                "ಬ್ಯಾಡ್ಮಿಂಟನ್ ಅಭಿವೃದ್ಧಿ ಕುರಿತು ಚರ್ಚೆ.",
                "ಆಕಾಶವಾಣಿ ವಾರ್ತೆಗಳು ಓದುತ್ತಿರುವವರು.",
                long_news,
                "ಮತ್ತೊಂದು ದೀರ್ಘ ಸುದ್ದಿ ಸಾಲು " * 25,
            ]
        ),
        encoding="utf-8",
    )

    slots = mod.extract_dated_slots_from_raw(raw_file, tmp_path, station_config={})
    assert len(slots) == 2
    assert "ಡಾ. ರಮೇಶ್" in str(slots[0]["text"])
    assert "ಬ್ಯಾಡ್ಮಿಂಟನ್" in str(slots[1]["text"])
    assert "ಲೋಕಸಭೆಯಲ್ಲಿ" not in str(slots[1]["text"])
    assert len(str(slots[1]["text"])) <= mod.MAX_SLOT_CHARS + 1


def test_colab_progress_tracker_writes_live_station_stage_table(tmp_path: Path) -> None:
    """ColabProgressTracker updates per-station stage/progress in-place into logs/colab_progress.txt."""
    from app.modules.pipeline.colab import ColabBatch, ColabProgressTracker

    batches = [
        ColabBatch(
            index=1,
            day_keys=[("AIR_Bhadravati", "201226"), ("AIR_Bhadravati", "231226")],
            wav_items=[("AIR_Bhadravati", tmp_path / "201226_0600_16k.wav"), ("AIR_Bhadravati", tmp_path / "231226_0600_16k.wav")],
        ),
        ColabBatch(index=2, day_keys=[("AIR_Dharwad", "241226")], wav_items=[("AIR_Dharwad", tmp_path / "241226_0645_16k.wav")]),
    ]
    progress_file = tmp_path / "logs" / "colab_progress.txt"
    tracker = ColabProgressTracker(batches, session_name="taranga-test", gpu="T4", progress_path=progress_file)
    assert progress_file.is_file()
    assert "AIR_Bhadravati" in progress_file.read_text(encoding="utf-8")

    tracker.start_batch(1)
    tracker.feed_line("[colab] Batch 1/2: uploading WAV 2/2 (AIR_Bhadravati/b.wav, 11.8 MB)")
    tracker.feed_line("18:01:00 [DEBG] [S1/4 ASR] 2/2 | 17.6s")
    tracker.feed_line("18:02:00 [INFO] [stage2-en] AIR_Bhadravati/201226_combined_kannada.txt")
    tracker.feed_line("18:03:00 [INFO] [stage3-refine-dual] AIR_Bhadravati/201226_combined_kannada.txt")
    tracker.feed_line("18:04:00 [DEBG] [HEARTBT ] 2/5 (bs=2) | 365/1175 tok (3.0 tok/s) | vram=7.9G | 2m00s")
    mid_text = progress_file.read_text(encoding="utf-8")
    assert "Stage 3 CLN" in mid_text
    assert "365/1175 tok (3.0 tok/s)" in mid_text

    tracker.feed_line("18:08:02 [INFO] FINAL SUMMARY | ASR(done=2, time=47.64s) | En(done=2, time=283.24s) | Clean(done=2, time=657.29s)")
    tracker.finish_batch(1)
    final_text = progress_file.read_text(encoding="utf-8")
    assert "ASR 48s · EN 4m43s · CLN 10m57s" in final_text
    assert "Batches: 1/2" in final_text


def test_invoke_cmd_kills_hung_subprocess_on_silence_timeout(tmp_path: Path) -> None:
    import sys
    import time

    oci_yaml = tmp_path / "oci.yaml"
    oci_yaml.write_text("colab:\n  default_gpu: T4\n", encoding="utf-8")
    runner = ColabCliStageRunner(
        oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=tmp_path),
        station_config_path=tmp_path / "stations.yaml",
        program_headings_path=tmp_path / "headings.yaml",
        lease_path=tmp_path / "colab_lease.json",
    )
    t0 = time.monotonic()
    proc = runner._invoke_cmd(
        [sys.executable, "-c", "import time; print('started', flush=True); time.sleep(30)"],
        label="exec batch 2",
        stream=True,
        heartbeat_interval_sec=0.0,
        silence_timeout_sec=0.25,
    )
    elapsed = time.monotonic() - t0
    assert proc.returncode == 124
    assert elapsed < 5.0
    assert "killing hung colab process" in proc.stdout


def test_cleanup_idle_sessions_reaps_only_unprotected_taranga_idle_or_expired(tmp_path: Path) -> None:
    import os
    import time

    from app.modules.pipeline.colab.lease import ColabSessionLease, write_session_lease

    oci_yaml = tmp_path / "oci.yaml"
    oci_yaml.write_text(
        "colab:\n  session_prefix: taranga\n  idle_reaper_grace_sec: 300\n  max_session_runtime_sec: 7200\n",
        encoding="utf-8",
    )
    lease_path = tmp_path / "colab_lease.json"
    now_ts = time.time()
    write_session_lease(
        lease_path,
        ColabSessionLease(
            session_name="taranga-20991229-120000",
            owner_pid=os.getpid(),
            started_at=now_ts - 60,
            last_activity_at=now_ts - 5,
            max_runtime_sec=7200,
        ),
    )
    status_out = (
        "[taranga-20261229-124635] gpu-t4-1 | Hardware: T4 | Status: IDLE\n"
        "  Last Execution: stdin at 2026-12-29 18:17:52\n"
        "[taranga-20991229-120000] gpu-t4-2 | Hardware: T4 | Status: IDLE\n"
        "[taranga-20991229-120500] gpu-t4-3 | Hardware: T4 | Status: BUSY\n"
        "[taranga-20200101-000000] gpu-t4-4 | Hardware: T4 | Status: BUSY\n"
        "[personal-notebook] gpu-t4-5 | Hardware: T4 | Status: IDLE\n"
    )
    stopped_cmds: list[list[str]] = []

    def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        if cmd[1] == "status":
            output = status_out if not stopped_cmds else "No active sessions."
            return subprocess.CompletedProcess(cmd, 0, output, "")
        if cmd[1] == "stop":
            stopped_cmds.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "Session terminated.", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    runner = ColabCliStageRunner(
        oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=tmp_path),
        station_config_path=tmp_path / "stations.yaml",
        program_headings_path=tmp_path / "headings.yaml",
        cmd_runner=fake_cmd,
        sleep_fn=lambda _s: None,
        lease_path=lease_path,
    )
    with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
        reaped = runner.cleanup_idle_sessions(force_all_idle=False)

    assert reaped == ["taranga-20261229-124635", "taranga-20200101-000000"]
    assert len(stopped_cmds) == 2


def test_provision_failure_still_stops_session_and_clears_lease(tmp_path: Path) -> None:
    pending = tmp_path / "pending_wavs" / "AIR_Mysuru"
    pending.mkdir(parents=True)
    (pending / "291226_1800_16k.wav").write_bytes(b"RIFF")
    worker = tmp_path / "worker.py"
    worker.write_text("print('ok')\n", encoding="utf-8")
    oci_yaml = tmp_path / "oci.yaml"
    oci_yaml.write_text(
        f"colab:\n  default_gpu: T4\n  provision_retries: 0\n  provision_retry_wait_sec: 0\n"
        f"  pipeline_script: {worker}\n",
        encoding="utf-8",
    )
    lease_path = tmp_path / "colab_lease.json"
    commands: list[list[str]] = []

    def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        if cmd[1] == "new":
            return subprocess.CompletedProcess(cmd, 124, "", "provision T4 timed out")
        if cmd[1] == "stop":
            return subprocess.CompletedProcess(cmd, 0, "Session terminated.", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    runner = ColabCliStageRunner(
        oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=tmp_path),
        station_config_path=tmp_path / "stations.yaml",
        program_headings_path=tmp_path / "headings.yaml",
        cmd_runner=fake_cmd,
        sleep_fn=lambda _s: None,
        lease_path=lease_path,
    )
    with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
        try:
            runner.run_colab(
                pending_wavs_dir=tmp_path / "pending_wavs",
                transcripts_dir=tmp_path / "transcripts",
                gpu="T4",
                apply=True,
            )
        except Exception:
            pass
    assert any(c[1] == "stop" for c in commands), "colab stop must run even when provision fails"
    assert not lease_path.exists(), "lease file must be cleared after stop"


def test_stop_keeps_lease_when_colab_status_still_lists_session(tmp_path: Path) -> None:
    from app.modules.pipeline.colab.lease import ColabSessionLease, write_session_lease

    oci_yaml = tmp_path / "oci.yaml"
    oci_yaml.write_text("colab:\n  stop_retries: 2\n", encoding="utf-8")
    lease_path = tmp_path / "colab_lease.json"
    write_session_lease(
        lease_path,
        ColabSessionLease(
            session_name="taranga-IST-20270102-063918",
            owner_pid=1,
            started_at=1.0,
            last_activity_at=1.0,
        ),
    )
    commands: list[list[str]] = []

    def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        commands.append(cmd)
        if cmd[1] == "status":
            return subprocess.CompletedProcess(
                cmd,
                0,
                "[taranga-IST-20270102-063918] gpu-t4 | Hardware: T4 | Status: BUSY\n",
                "",
            )
        return subprocess.CompletedProcess(cmd, 0, "Session terminated.", "")

    runner = ColabCliStageRunner(
        oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=tmp_path),
        station_config_path=tmp_path / "stations.yaml",
        program_headings_path=tmp_path / "headings.yaml",
        cmd_runner=fake_cmd,
        sleep_fn=lambda _seconds: None,
        lease_path=lease_path,
    )
    with patch("app.modules.pipeline.colab.runner.resolve_colab_binary", return_value="/usr/bin/colab"):
        stopped = runner._stop_session("/usr/bin/colab", "taranga-IST-20270102-063918", retries=2)

    assert stopped is False
    assert sum(command[1] == "stop" for command in commands) == 2
    assert lease_path.exists(), "unconfirmed session lease must remain for the background reaper"


def test_colab_endpoint_extraction_progress_and_audit_log(tmp_path: Path) -> None:
    """Endpoint IDs must be parsed, persisted in lease/progress, and appended to colab_sessions.log."""
    from app.modules.pipeline.colab.lease import (
        ColabSessionLease,
        append_session_audit_log,
        extract_colab_endpoint,
    )
    from app.modules.pipeline.colab.progress import ColabProgressTracker

    ep = extract_colab_endpoint("[?] gpu-t4-s-usw1b1-1wfo7bj8sxvq2 | Hardware: T4 | Variant: GPU")
    assert ep == "gpu-t4-s-usw1b1-1wfo7bj8sxvq2"
    assert extract_colab_endpoint("no endpoint here") is None

    lease = ColabSessionLease(
        session_name="taranga-20261230-185229",
        owner_pid=1234,
        started_at=100.0,
        last_activity_at=100.0,
        endpoint=ep,
    )
    restored = ColabSessionLease.from_dict(lease.to_dict())
    assert restored is not None
    assert restored.endpoint == ep

    progress_path = tmp_path / "colab_progress.txt"
    tracker = ColabProgressTracker([], session_name="taranga-20261230-185229", gpu="T4", progress_path=progress_path)
    tracker.set_endpoint(ep)
    assert f"Endpoint: {ep}" in progress_path.read_text(encoding="utf-8")

    audit_path = tmp_path / "colab_sessions.log"
    append_session_audit_log(
        audit_path,
        event="provision_ready",
        session_name="taranga-20261230-185229",
        endpoint=ep,
        gpu="T4",
        owner_pid=1234,
    )
    log_text = audit_path.read_text(encoding="utf-8")
    assert "event=provision_ready" in log_text
    assert "session=taranga-20261230-185229" in log_text
    assert f"endpoint={ep}" in log_text
    assert "pid=1234" in log_text


def test_failed_provision_stops_only_newly_leaked_untracked_endpoint(tmp_path: Path) -> None:
    """If `colab new` fails after assigning a VM, stop only newly appeared `[?]` endpoints, never pre-existing ones."""
    oci_yaml = tmp_path / "oci.yaml"
    oci_yaml.write_text("colab:\n  default_gpu: T4\n  provision_retries: 0\n  stop_retries: 1\n", encoding="utf-8")
    stations_yaml = tmp_path / "stations.yaml"
    stations_yaml.write_text("stations: {}\n", encoding="utf-8")
    headings_yaml = tmp_path / "headings.yaml"
    headings_yaml.write_text("common_program_headings: {}\n", encoding="utf-8")

    sessions_calls = 0
    stop_targets: list[str] = []

    def fake_cmd(cmd: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        nonlocal sessions_calls
        _ = input_text
        if cmd[1] == "sessions":
            sessions_calls += 1
            if sessions_calls == 1:
                return subprocess.CompletedProcess(
                    cmd, 0, "[?] gpu-t4-s-other-999999 | Hardware: T4 | Variant: GPU\n", ""
                )
            return subprocess.CompletedProcess(
                cmd,
                0,
                "[?] gpu-t4-s-other-999999 | Hardware: T4 | Variant: GPU\n"
                "[?] gpu-t4-s-leaked-abc123 | Hardware: T4 | Variant: GPU\n",
                "",
            )
        if cmd[1] == "new":
            return subprocess.CompletedProcess(cmd, 124, "", "timed out waiting for kernel")
        if cmd[1] == "stop":
            stop_targets.append(cmd[-1])
            return subprocess.CompletedProcess(cmd, 0, "Session terminated.", "")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    runner = ColabCliStageRunner(
        oci_config_provider=YamlOciConfigProvider(oci_yaml, project_root=tmp_path),
        station_config_path=stations_yaml,
        program_headings_path=headings_yaml,
        cmd_runner=fake_cmd,
        sleep_fn=lambda _s: None,
        progress_path=tmp_path / "logs" / "colab_progress.txt",
    )
    try:
        runner._provision_gpu(
            "/usr/bin/colab",
            ["T4"],
            session_name="taranga-20261231-000000",
            retries=0,
            retry_wait_sec=0,
            heartbeat_interval_sec=0,
        )
        raise AssertionError("Expected ServiceUnavailableError")
    except Exception:
        pass

    assert "gpu-t4-s-leaked-abc123" in stop_targets, "newly leaked untracked VM must be stopped"
    assert "gpu-t4-s-other-999999" not in stop_targets, "pre-existing unrelated VM must NOT be stopped"
