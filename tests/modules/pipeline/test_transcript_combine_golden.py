"""Golden regression tests for cross-day transcript combine, Stage 1.5/2/3 guardrails, and extractor cleanup."""

from __future__ import annotations

from datetime import date
import importlib.util
import json
import logging
from pathlib import Path
import sys
import tarfile
import tempfile
import types
import unittest

from app.modules.pipeline.colab.batcher import (
    ColabBatch,
    _synthesize_regular_programs_yaml,
    _synthesize_schedule_yaml,
    pack_batch_bundle,
)
from app.modules.pipeline.extractor.time_parser import extract_timed_segments
from app.modules.pipeline.models import BulletinWindow, PipelineConfig, PrepResult, PullResult
from app.modules.pipeline.service import PipelineService

PROJECT_ROOT = Path(__file__).resolve().parents[3]


def _load_colab_pipeline_module():
    """Import `colab/daily_merged_pipeline.py` locally with lightweight stubs for Colab GPU libs."""
    for mod in ("librosa", "soundfile", "torch", "transformers", "numpy"):
        if mod not in sys.modules:
            m = types.ModuleType(mod)
            if mod == "torch":
                m.nn = types.SimpleNamespace(Module=object)  # type: ignore[attr-defined]
                m.Tensor = object  # type: ignore[attr-defined]
                m.cuda = types.SimpleNamespace(is_available=lambda: False)  # type: ignore[attr-defined]
            elif mod == "transformers":
                m.AutoModelForCausalLM = object  # type: ignore[attr-defined]
                m.AutoTokenizer = object  # type: ignore[attr-defined]
                m.AutoProcessor = object  # type: ignore[attr-defined]
                m.WhisperProcessor = object  # type: ignore[attr-defined]
                m.WhisperForConditionalGeneration = object  # type: ignore[attr-defined]
                m.TextStreamer = object  # type: ignore[attr-defined]
                m.BitsAndBytesConfig = object  # type: ignore[attr-defined]
            elif mod == "numpy":
                m.ndarray = object  # type: ignore[attr-defined]
            sys.modules[mod] = m
    spec = importlib.util.spec_from_file_location(
        "daily_merged_pipeline_golden",
        PROJECT_ROOT / "colab" / "daily_merged_pipeline.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TranscriptCombineGoldenTests(unittest.TestCase):
    """Regression tests grounded in real Mysuru, Dharwad, and Mangaluru Dec 2026 failures."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.dmp = _load_colab_pipeline_module()
        cls.dmp.load_transcript_rules(PROJECT_ROOT / "config" / "transcript_rules.yaml")

    def test_load_station_config_parses_time_ranges_and_aliases(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "schedule.yaml").write_bytes(_synthesize_schedule_yaml(PROJECT_ROOT / "config" / "pipeline.yaml"))
            (work / "regular_programs.yaml").write_bytes(
                _synthesize_regular_programs_yaml(PROJECT_ROOT / "config" / "regular_programs")
            )
            (work / "station_config.json").write_text(
                json.dumps({"stations": {"AIR_Mysuru": {"display_name": "Mysuru"}}}, ensure_ascii=False),
                encoding="utf-8",
            )
            cfg = self.dmp.load_station_config(
                work / "station_config.json",
                logger=logging.getLogger("test"),
                schedule_path=work / "schedule.yaml",
                regular_programs_path=work / "regular_programs.yaml",
            )
            mys = cfg["stations"]["AIR_Mysuru"]
            self.assertIn("0610", mys["regular_slots"])
            self.assertIn("0635", mys["weekly_slots"]["Tuesday"])
            self.assertEqual(mys["weekly_slots"]["Tuesday"]["0635"]["kn"], "ಸಾಧಕರ ಸೋಪಾನ")
            self.assertEqual(mys["weekly_slots"]["Tuesday"]["0635"]["paired_times"], ["0635", "1810"])
            self.assertIn("ರೈತರಿಗೆ ಸಲಹೆ", mys["regular_slots"]["0650"]["aliases"])

    def test_pack_batch_bundle_includes_previous_day_raw_for_next_day_stations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_dir = root / "pending" / "AIR_Mysuru"
            wav_dir.mkdir(parents=True)
            wav = wav_dir / "291226_0600_291226.wav"
            wav.write_bytes(b"RIFF")

            tx_dir = root / "transcripts" / "AIR_Mysuru"
            tx_dir.mkdir(parents=True)
            (tx_dir / "281226_1800_281226_16k_vaani_medium_kannada.txt").write_text("raw prev", encoding="utf-8")
            (tx_dir / "281226_combined_clean_kannada.txt").write_text("combined prev", encoding="utf-8")
            (tx_dir / "291226_0600_291226_16k_vaani_medium_kannada.txt").write_text("raw today", encoding="utf-8")

            bundle = root / "meta.tar.gz"
            batch = ColabBatch(index=1, day_keys=(("AIR_Mysuru", "291226"),), wav_items=(("AIR_Mysuru", wav),))
            pack_batch_bundle(
                batch,
                bundle,
                station_config_path=PROJECT_ROOT / "config" / "stations.yaml",
                program_headings_path=PROJECT_ROOT / "config" / "program_headings.yaml",
                pipeline_config_path=PROJECT_ROOT / "config" / "pipeline.yaml",
                regular_programs_dir=PROJECT_ROOT / "config" / "regular_programs",
                existing_transcripts_dir=root / "transcripts",
                include_wavs=False,
            )
            with tarfile.open(bundle, "r:gz") as tar:
                names = set(tar.getnames())
            self.assertIn("transcript_rules.yaml", names)
            self.assertIn("AIR_Mysuru/281226_1800_281226_16k_vaani_medium_kannada.txt", names)
            self.assertIn("AIR_Mysuru/291226_0600_291226_16k_vaani_medium_kannada.txt", names)
            # Only raw (D-1) transcripts should be packed, not derived (D-1) combined files.
            self.assertNotIn("AIR_Mysuru/281226_combined_clean_kannada.txt", names)

    def test_dharwad_morning_multi_time_does_not_drift_following_slots_to_pm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            st_dir = work / "AIR_Dharwad"
            st_dir.mkdir(parents=True)
            raw = st_dir / "281226_0645_281226_16k_vaani_medium_kannada.txt"
            raw.write_text(
                "\n".join([
                    "ಪ್ರಿಯ ಕೇಳುಗರಿ ಇಂದು ನಮ್ಮ ಇಲಯದಿಂದ ಪ್ರಸಾರವಾಗುವ ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯ.",
                    "ಏಳು ಗಂಟೆ ನಲವತ್ತೈದು ನಿಮಿಷಕ್ಕೆ ಏಳು ಗಂಟೆ ಐವತ್ತೈದು ನಿಮಿಷಕ್ಕೆ ಮಧ್ಯಾಹ್ನ ಒಂದು ಗಂಟೆ ಮೂವತ್ತು ನಿಮಿಷಕ್ಕೆ ಕನ್ನಡ ಚಿತ್ರಗೀತೆಗಳು.",
                    "ಏಳು ಗಂಟೆ ಐವತ್ತು ನಿಮಿಷಕ್ಕೆ ಕೆ ಎ ಲಿ ರೇಡಿಯಾ ಡಾಕ್ಟರ್ ವಿಷಯ ಸ್ತನ ಕ್ಯಾನ್ಸರ್.",
                    "ಎಂಟು ಗಂಟೆ ಮೂವತ್ತು ನಿಮಿಷಕ್ಕೆ ಆಯುಷ್ವಾಣಿ ಪ್ರಯೋಜಿತ ಕಾರ್ಯಕ್ರಮ ವಿಷಯ ಅಮೃತ ಬಳ್ಳಿ.",
                    "ಉಸ್ತಾದ ಚೊಟೆ ರಹಿಮದ್ ಖಾನ್ ಅವರ ಸಿತಾರ್ ವಾದನ ಕೇಳುತ್ತಿರಿ ಎಂಟು ಗಂಟೆ ಮೂವತ್ತೈದು ನಿಮಿಷಕ್ಕೆ.",
                    "ಹನ್ನೊಂದು ಗಂಟೆಯ ಮೂವತ್ತು ನಿಮಿಷಕ್ಕೆ ರೇಷ್ಮ ಆರ್ ಭಟ್ಟವರ ಶಾಸ್ತ್ರೀಯ ಗಾಯನ.",
                    "ಹತ್ತು ಗಂಟೆಗೆ ಸಂಸತ್ತಿನ ಪ್ರಶ್ನೌತ್ತರ ಪ್ರಸಾರ ದಿಲ್ಲಿ ಕೇಂದ್ರದಿಂದ ಇದುವರೆಗೆ ಇಂದು ನಮ್ಮ ನಿಲಯದಿಂದ ಪ್ರಸಾರವಾಗುವ ಕಾರ್ಯಕ್ರಮಗಳನ್ನ ಪರಿಚಯಿಸಿಕೊಂಡಿರಿ.",
                    "ಎಎಂ ಆಕಾಶವಾಣಿ ಸಂಪ್ರತಿ ವಾರ್ತಾ ಹಸುಯಂತಾಂ ಪ್ರವಾಚಕಹ ಪುನೀತ ತ್ರಿಪಾಠಿ.",
                ]),
                encoding="utf-8",
            )
            slots = self.dmp.extract_dated_slots_from_raw(raw, work, None)
            by_hhmm = {s["hhmm"]: s["text"] for s in slots}
            self.assertIn("0750", by_hhmm)
            self.assertIn("0830", by_hhmm)
            self.assertIn("0835", by_hhmm)
            self.assertIn("1130", by_hhmm)
            self.assertNotIn("1950", by_hhmm)
            self.assertNotIn("2030", by_hhmm)
            # Post-title slot canonicalized to HHMM <title>
            self.assertTrue(str(by_hhmm["0835"]).startswith("0835 ಉಸ್ತಾದ"))
            # Sanskrit news tail must not leak into 2200
            self.assertNotIn("ಸಂಪ್ರತಿ ವಾರ್ತಾ", str(by_hhmm.get("2200", "")))

    def test_mysuru_rebroadcast_and_clock_seconds_and_shared_title_chains(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            st_dir = work / "AIR_Mysuru"
            st_dir.mkdir(parents=True)
            raw = st_dir / "291226_0600_291226_16k_vaani_medium_kannada.txt"
            raw.write_text(
                "\n".join([
                    "ಆಕಾಶವಾಣಿ ಮೈಸೂರು fm 100 6 ಸಮಯ ಆರು ಗಂಟೆ ಮೂವತ್ತೈದು ಸೆಕೆಂಡುಗಳು ಇಂದು ನಮ್ಮ ನಿಲಯದಿಂದ ಪ್ರಸಾರವಾಗುವ ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯ.",
                    "ಆರು ಗಂಟೆ ಹತ್ತು ನಿಮಿಷಕ್ಕೆ ಗೀತಾರಾಧನ.",
                    "ಆರು ಮೂವತ್ತೈದಕ್ಕೆ ಸಾಧಾಕರ ಸೋಪಾನ ಲೇಖನ ಮತ್ತು ಪ್ರಸ್ತುತಿ ಟಿಎಸ್ಕೋಪಾಲ್ ಮರುಪ್ರಸಾರ ಸಂಜೆ ಆರು ಗಂಟೆ ಹತ್ತು ನಿಮಿಷಕ್ಕೆ.",
                    "ನಂಬಿಕೆಗೆ ಆಯುರ್ವೇದ ಸಂಪತ್ ಮಧುಮೇಹ ನಿಯಂತ್ರಣದಲ್ಲಿ ಆಯುರ್ವೇದದ ಮಹತ್ವ.",
                    "ಏಳುನಲ್ವತ್ತೈದು ಮಧ್ಯಾಹ್ನ ಎರಡುನಲ್ವತ್ತು ರಾತ್ರಿ ಏಳುನಲ್ವತ್ತೈದು ಹಾಗೂ ಎಂಟುಹದಿನೈದಕ್ಕೆ ಚಿತ್ರಗಿತಗಳನ್ನು ಆಲಿಸುವಿರಿ.",
                    "ಹತ್ತು ಗಂಟೆಗೆ ದೆಹಲಿ ಕೇಂದ್ರದಿಂದ ಸಂಸತ್ತಿನ ಪ್ರಶ್ನೋತ್ತರ ಅವಧಿಯ ಕಲಾಭಗಳ ಪ್ರಸಾರ.",
                    "ಇದು ಆಕಾಶ್ವಾನಿ ನೀರ್ ರೇಟ್ ವಿಸಿ ಪ್ರಮೋದ್ ಲೋಕಸಭಾ ಸ್ಯಾಟ್ ತಿಲ್ ಲೇಟ್ ಲಾಸ್ಟ್ ನೈಟ್.",
                ]),
                encoding="utf-8",
            )
            slots = self.dmp.extract_dated_slots_from_raw(raw, work, None)
            by_hhmm = {s["hhmm"]: str(s["text"]) for s in slots}
            # Clock-seconds announcement must not overwrite 0635
            self.assertIn("ಸಾಧಾಕರ ಸೋಪಾನ", by_hhmm["0635"])
            # 1810 rebroadcast must copy 0635's title and NOT steal Ayurveda Sampath
            self.assertIn("ಸಾಧಾಕರ ಸೋಪಾನ", by_hhmm["1810"])
            self.assertNotIn("ಆಯುರ್ವೇದ", by_hhmm["1810"])
            # Multi-time chain shares title without bare period stubs
            self.assertIn("ಚಿತ್ರಗಿತಗಳನ್ನು", by_hhmm["0745"])
            self.assertIn("ಚಿತ್ರಗಿತಗಳನ್ನು", by_hhmm["1440"])
            self.assertIn("ಚಿತ್ರಗಿತಗಳನ್ನು", by_hhmm["1945"])
            # English Lok Sabha news must not leak into 2200
            self.assertNotIn("ಲೋಕಸಭಾ", by_hhmm.get("2200", ""))

    def test_llm_guardrails_hhmm_lock_kanglish_and_strip_alt(self) -> None:
        # Enforces leading HHMM + space even if LLM dropped or mutated it
        self.assertEqual(self.dmp._enforce_line_hhmm("0610 ಗೀತಾರಾಧನ.", "0610ಗೀತಾರಾಧನ."), "0610 ಗೀತಾರಾಧನ.")
        self.assertEqual(self.dmp._enforce_line_hhmm("1030 ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು.", "0630 ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು."), "1030 ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು.")
        self.assertEqual(self.dmp._enforce_line_hhmm("2200 ಸಂಸತ್ತಿನ ಪ್ರಶ್ನೋತ್ತರ.", "Question Hour of Parliament."), "2200 Question Hour of Parliament.")
        # Detects Kanglish in Stage 2 English
        self.assertTrue(
            self.dmp.is_kanglish_line(
                "0830 ಪ್ರಾಯೋಜಿತ ಕಾರ್ಯಕ್ರಮ ಆಯುಷ್ವಾಣಿ",
                "0830 Praarjit karya krama Ayushwani Visiya Amruthaballi avara sandarshana.",
            )
        )
        self.assertFalse(
            self.dmp.is_kanglish_line(
                "0830 ಪ್ರಾಯೋಜಿತ ಕಾರ್ಯಕ್ರಮ ಆಯುಷ್ವಾಣಿ",
                "0830 Sponsored program Ayushvani on the topic of Amruthaballi.",
            )
        )
        # Strips bare || left by Stage 2
        self.assertEqual(
            self.dmp._strip_alt_fallback("At 1235, Devaranamas. || Program offering from Dharwad."),
            "At 1235, Devaranamas.",
        )

    def test_stage35_kannada_spelling_polish_guardrails(self) -> None:
        prompt = self.dmp.build_kannada_spelling_polish_prompt()
        self.assertIn("orthography", prompt)
        self.assertIn("ಅವರು ಹಾಡಿರುವ", prompt)

        # Accepts valid Kannada spacing & spelling improvement
        ok, out = self.dmp._is_valid_spelling_polish(
            "0715 ಬಿ.ಆರ್. ಛಾಯಾ ವರುಹಾಡಿರುವ ಭಾವಗೀತೆಗಳು.",
            "0715 ಬಿ.ಆರ್. ಛಾಯಾ ಅವರು ಹಾಡಿರುವ ಭಾವಗೀತೆಗಳು.",
        )
        self.assertTrue(ok)
        self.assertEqual(out, "0715 ಬಿ.ಆರ್. ಛಾಯಾ ಅವರು ಹಾಡಿರುವ ಭಾವಗೀತೆಗಳು.")

        # Rejects truncated hallucination (< 60% of source length) and preserves original
        src = "1850 ಕೃಷಿರಂಗ ಕಿಸಾನ್ ವಾಣಿಯಲ್ಲಿ ಸಮಗ್ರ ಗ್ರಾಮೀಣ ಅಭಿವೃದ್ಧಿ ಕುರಿತು ಬಾನುಲಿ ಸರಣಿ ಕಾರ್ಯಕ್ರಮ."
        ok_trunc, out_trunc = self.dmp._is_valid_spelling_polish(src, "1850 ಕೃಷಿರಂಗ.")
        self.assertFalse(ok_trunc)
        self.assertEqual(out_trunc, src)

        # Rejects English refusal and restores original
        ok_en, out_en = self.dmp._is_valid_spelling_polish(
            src,
            "1850 I cannot proofread this line because it is a radio schedule.",
        )
        self.assertFalse(ok_en)
        self.assertEqual(out_en, src)

        # Fixes mutated HHMM while accepting valid Kannada polish
        ok_ts, out_ts = self.dmp._is_valid_spelling_polish(
            "1030 ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳ ಕಾರ್ಯಕ್ರಮ.",
            "0630 ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳ ಕಾರ್ಯಕ್ರಮ.",
        )
        self.assertTrue(ok_ts)
        self.assertTrue(out_ts.startswith("1030 "))

    def test_static_slot_bypass_does_not_overwrite_truncated_different_show(self) -> None:
        day_slots = {
            "0645": {"kn": "ಕೆಎಂಸಿ ರೇಡಿಯೋ ಡಾಕ್ಟರ್", "en": "KMC Radio Doctor", "static": True},
            "0610": {"kn": "ಗೀತಾರಾಧನ", "en": "Geetharadhana", "static": True},
        }
        llm_lines, bypassed = self.dmp.split_static_slot_lines(
            ["0610 ಗೀತಾರಾಧನ.", "0645 ಪ್ರಾರ."],
            day_slots,
            field="kn",
        )
        self.assertIn(0, bypassed)
        self.assertNotIn(1, bypassed)
        self.assertEqual(llm_lines, ["0645 ಪ್ರಾರ."])

    def test_time_parser_kannada_suffix_post_title_and_stub_filtering(self) -> None:
        # Must not leave orphan 'ಗೆ' from '2200 ಗಂಟೆಗೆ'
        self.assertEqual(
            extract_timed_segments("2200 ಗಂಟೆಗೆ ದೆಹಲಿಯಿಂದ ಸಂಸತ್ತಿನ ಪ್ರಶ್ನೋತ್ತರ."),
            [("22:00", "ದೆಹಲಿಯಿಂದ ಸಂಸತ್ತಿನ ಪ್ರಶ್ನೋತ್ತರ.")],
        )
        # Must recover post-title English lines
        self.assertEqual(
            extract_timed_segments("Listen to the Sitar performance by Ustad Chhote Rahim Khan at 2035."),
            [("20:35", "Listen to the Sitar performance by Ustad Chhote Rahim Khan")],
        )
        # Must drop bare period/conjunction stubs
        self.assertEqual(extract_timed_segments("0745 ಮಧ್ಯಾಹ್ನ.\n1945 ಹಾಗೂ.\n1440 Afternoon."), [])

    def test_service_prep_does_not_skip_evening_bulletin_after_morning_combined(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive = root / "fm_archive" / "Week52" / "291226_Tuesday" / "AIR_Mysuru"
            archive.mkdir(parents=True)
            (archive / "0600_291226.m4a").write_bytes(b"a")
            (archive / "1800_291226.m4a").write_bytes(b"b")
            tx = root / "transcripts" / "AIR_Mysuru"
            tx.mkdir(parents=True)
            # Morning 06:00 raw + combined exist, but 18:00 raw does NOT yet exist.
            (tx / "291226_0600_291226_16k_vaani_medium_kannada.txt").write_text("0610 ಗೀತಾರಾಧನ", encoding="utf-8")
            (tx / "291226_combined_clean_kannada.txt").write_text("0610 ಗೀತಾರಾಧನ", encoding="utf-8")

            cfg = PipelineConfig(
                ssh_host="x",
                remote_archive_dir="/r",
                remote_transcripts_dir="/t",
                bulletin_windows={
                    "AIR_Mysuru": (
                        BulletinWindow.parse("06:00-06:05", includes_next_day=False),  # type: ignore[arg-type]
                        BulletinWindow.parse("18:00-18:05", includes_next_day=True),  # type: ignore[arg-type]
                    )
                },
            )
            svc = PipelineService(
                config_provider=types.SimpleNamespace(get=lambda: cfg),  # type: ignore[arg-type]
                transfer=types.SimpleNamespace(),  # type: ignore[arg-type]
                transcoder=types.SimpleNamespace(),  # type: ignore[arg-type]
                colab_runner=types.SimpleNamespace(),  # type: ignore[arg-type]
                archive_dir=root / "fm_archive",
                transcripts_dir=root / "transcripts",
                web_dir=root / "web",
                station_config_path=PROJECT_ROOT / "config" / "stations.yaml",
                program_headings_path=PROJECT_ROOT / "config" / "program_headings.yaml",
            )
            discovered = svc._discover_local_bulletin_files(
                cfg, date_mode="today", local_today=date(2026, 12, 29), force=False
            )
            names = [item.local_path.name for item in discovered]
            self.assertNotIn("0600_291226.m4a", names)
            self.assertIn("1800_291226.m4a", names)

    def test_late_night_2300_bulletin_maps_all_slots_to_next_day(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st_dir = root / "AIR_Mysuru"
            st_dir.mkdir(parents=True)
            raw_2300 = st_dir / "281226_2300_281226_16k_vaani_medium_kannada.txt"
            raw_2300.write_text(
                "ಇದು ಆಕಾಶವಾಣಿ ಮೈಸೂರು ಸಮಯ ಹನ್ನೊಂದು ಗಂಟೆ ಒಂದು ನಿಮಿಷ.\n"
                "ನಾಳೆ ನಮ್ಮ ನಿಲಯದಿಂದ ಪ್ರಸಾರವಾಗಲಿರುವ ಕಾರ್ಯಕ್ರಮಗಳ ಪರಿಚಯವನ್ನು ಮಾಡಿಕೊಳ್ಳೋಣ.\n"
                "ಬೆಳಿಗ್ಗೆ ಆರು ಗಂಟೆ ಹತ್ತು ನಿಮಿಷಕ್ಕೆ ಗೀತಾರಾಧನ.\n"
                "ಹತ್ತು ಗಂಟೆಗೆ ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ ಕಾರ್ಯಕ್ರಮ.\n"
                "ಸಂಜೆ ಆರು ಗಂಟೆ ಮೂವತ್ತು ನಿಮಿಷಕ್ಕೆ ಅವಲೋಕನ.\n",
                encoding="utf-8",
            )
            station_cfg = {
                "stations": {"AIR_Mysuru": {"display_name": "Mysuru"}},
                "bulletin_schedules": {
                    "AIR_Mysuru": {
                        "2300": {"includes_next_day": True, "covers": ["next_morning"]},
                    }
                },
                "bulletin_defaults": {"tolerance_minutes": 20},
            }
            slots = self.dmp.extract_dated_slots_from_raw(raw_2300, root, station_cfg)
            self.assertTrue(slots)
            target_dates = {s["target_date"] for s in slots}
            self.assertEqual(target_dates, {"291226"})
            hhmms = {s["hhmm"] for s in slots}
            self.assertIn("0610", hhmms)
            self.assertIn("1000", hhmms)
            self.assertIn("1830", hhmms)


if __name__ == "__main__":
    unittest.main()
