"""Unit tests for deterministic Kannada spelling normalization, anti-poisoning glossary, and audit."""

from __future__ import annotations

from pathlib import Path
import tarfile
import tempfile
import types
import unittest

from app.modules.pipeline.colab.batcher import ColabBatch, pack_batch_bundle
from app.modules.pipeline.glossary_stage import update_auto_glossary_cache
from app.modules.pipeline.models import PipelineConfig
from app.modules.pipeline.service import PipelineService
from app.modules.pipeline.spelling import (
    apply_kannada_spelling_fixes,
    audit_kannada_spelling,
    clean_transcripts_spelling,
    load_kannada_spelling_rules,
)

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class KannadaSpellingTests(unittest.TestCase):
    def test_boundary_safe_replacements_fix_air_typos_without_corrupting_substrings(self) -> None:
        rules = load_kannada_spelling_rules(
            PROJECT_ROOT / "config" / "kannada_spelling.yaml",
            program_headings_path=PROJECT_ROOT / "config" / "program_headings.yaml",
            regular_programs_dir=PROJECT_ROOT / "config" / "regular_programs",
        )
        raw = (
            "0610 ಆಕಾಶ್ವಾಣಿ ಮೈಸೂರು ಪ್ರಾಯಜುಕರು ಸಹಬಾಳ್ವೆ.\n"
            "0630 ರಾಜ್ಯವಾಪಿ ಪ್ರಸಾರದಲ್ಲಿ ಸಾಧಾಕರ ಸೋಪಾನ.\n"
            "1830 ಜಿಲ್ಲಾ ಭಾರತಪತ್ರ ಬಾನುಳಿ ಸರಣಿ.\n"
            "1945 ಶ್ರೋತ್ರುಗಳ ಮೆಚ್ಚಿನ ಚಿತ್ರಗಿತಗಳು.\n"
        )
        cleaned, count = apply_kannada_spelling_fixes(raw, rules)
        self.assertGreaterEqual(count, 6)
        self.assertIn("ಆಕಾಶವಾಣಿ", cleaned)
        self.assertIn("ಪ್ರಾಯೋಜಕರು", cleaned)
        self.assertIn("ರಾಜ್ಯವ್ಯಾಪಿ ಪ್ರಸಾರದಲ್ಲಿ", cleaned)
        self.assertIn("ಸಾಧಕರ ಸೋಪಾನ", cleaned)
        self.assertIn("ಜಿಲ್ಲಾ ವಾರ್ತಾ ಪತ್ರ", cleaned)
        self.assertIn("ಬಾನುಲಿ ಸರಣಿ", cleaned)
        self.assertIn("ಶ್ರೋತೃಗಳ ಮೆಚ್ಚಿನ ಚಿತ್ರಗೀತೆಗಳು", cleaned)

    def test_cross_station_schedule_variants_are_normalized(self) -> None:
        rules = load_kannada_spelling_rules(PROJECT_ROOT / "config" / "kannada_spelling.yaml")
        raw = (
            "ಕಲ್ಬುರ್ಗಿಯ ಕೇಂದ್ರದಿಂದ ವಿಕಸಿತ್ ಭಾರತ್ ಯೋಜನೆಯ ಮಾಹಿತಿ. "
            "ಸಹಾಪ್ರಸಾರದಲ್ಲಿ ನಲವತ್ತೈತು ನಿಮಿಷಕ್ಕೆ ರಾಘರಂಜನಿ ಕೇಳ್ವಿರಿ. "
            "ಬನಿತಾ ವಿಹಾರ ಮತ್ತು ಶುಭದಯ ಕರ್ನಾಟಕ ಕಾರ್ಯಕ್ರಮ."
        )

        cleaned, count = apply_kannada_spelling_fixes(raw, rules)

        self.assertEqual(count, 8)
        self.assertEqual(
            cleaned,
            "ಕಲಬುರಗಿಯ ಕೇಂದ್ರದಿಂದ ವಿಕಸಿತ ಭಾರತ ಯೋಜನೆಯ ಮಾಹಿತಿ. "
            "ಸಹಪ್ರಸಾರದಲ್ಲಿ ನಲವತ್ತೈದು ನಿಮಿಷಕ್ಕೆ ರಾಗರಂಜನಿ ಕೇಳುವಿರಿ. "
            "ವನಿತಾ ವಿಹಾರ ಮತ್ತು ಶುಭೋದಯ ಕರ್ನಾಟಕ ಕಾರ್ಯಕ್ರಮ.",
        )

    def test_compiled_matcher_prefers_longest_variant_without_chaining(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spelling_path = Path(tmp) / "kannada_spelling.yaml"
            spelling_path.write_text(
                "schema_version: 2\n"
                "phrases:\n  ಬಾನುಲಿ:\n    - 'ತಪ್ಪು ರೂಪ'\n"
                "words:\n  ವಾಹಿನಿ:\n    - ಬಾನುಲಿ\n    - ತಪ್ಪು\n",
                encoding="utf-8",
            )
            rules = load_kannada_spelling_rules(spelling_path)

        cleaned, count = apply_kannada_spelling_fixes("ತಪ್ಪು ರೂಪ ತಪ್ಪು", rules)

        self.assertEqual(cleaned, "ಬಾನುಲಿ ವಾಹಿನಿ")
        self.assertEqual(count, 2)

    def test_duplicate_variants_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            spelling_path = Path(tmp) / "kannada_spelling.yaml"
            spelling_path.write_text(
                "schema_version: 2\n"
                "phrases: {}\n"
                "words:\n  ಸರಿಯಾದುದು:\n    - ತಪ್ಪಾದುದು\n    - ತಪ್ಪಾದುದು\n",
                encoding="utf-8",
            )

            with self.assertRaisesRegex(ValueError, "more than once"):
                load_kannada_spelling_rules(spelling_path)

    def test_anti_poisoning_auto_glossary_excludes_wrong_spelling_keys(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st = root / "transcripts" / "AIR_Mysuru"
            st.mkdir(parents=True)
            (st / "281226_combined_clean_kannada.txt").write_text(
                ("ಪ್ರಯೋಜಕರು ಆಕಾಶವಾಣಿ " * 5).strip(),
                encoding="utf-8",
            )
            rules = load_kannada_spelling_rules(PROJECT_ROOT / "config" / "kannada_spelling.yaml")
            auto_glossary, files_scanned, _ = update_auto_glossary_cache(
                transcripts_dir=root / "transcripts",
                cache_path=root / "glossary_cache.json",
                min_frequency=3,
                min_length=3,
                exclude_words=rules.wrong_words,
            )
            self.assertEqual(files_scanned, 1)
            self.assertIn("ಆಕಾಶವಾಣಿ", auto_glossary)
            self.assertNotIn("ಪ್ರಯೋಜಕರು", auto_glossary)

    def test_clean_transcripts_spelling_dry_run_and_apply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st = root / "AIR_Dharwad"
            st.mkdir(parents=True)
            tx = st / "281226_combined_clean_kannada.txt"
            tx.write_text("0630 ರಾಜ್ಯವಾಪಿ ಪ್ರಸಾರದಲ್ಲಿ ಪ್ರಯೋಜಕರು.\n", encoding="utf-8")
            rules = load_kannada_spelling_rules(PROJECT_ROOT / "config" / "kannada_spelling.yaml")

            dry = clean_transcripts_spelling(transcripts_dir=root, rules=rules, apply=False)
            self.assertEqual(dry["files_changed"], 1)
            self.assertIn("ಪ್ರಯೋಜಕರು", tx.read_text(encoding="utf-8"))

            applied = clean_transcripts_spelling(transcripts_dir=root, rules=rules, apply=True)
            self.assertEqual(applied["files_changed"], 1)
            final = tx.read_text(encoding="utf-8")
            self.assertIn("ರಾಜ್ಯವ್ಯಾಪಿ ಪ್ರಸಾರದಲ್ಲಿ", final)
            self.assertIn("ಪ್ರಾಯೋಜಕರು", final)

    def test_audit_kannada_spelling_discovers_near_duplicate_variants(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            st = root / "AIR_Mysuru"
            st.mkdir(parents=True)
            # 'ಗೀತಾರಾಧನ' is canonical in AIR_Mysuru.yaml; 'ಗೀತಾರಾಧನೆ' (dist=1) should be suggested.
            (st / "281226_combined_clean_kannada.txt").write_text(
                "0610 ಗೀತಾರಾಧನೆ ಗೀತಾರಾಧನೆ ಗೀತಾರಾಧನೆ.\n",
                encoding="utf-8",
            )
            rules = load_kannada_spelling_rules(
                PROJECT_ROOT / "config" / "kannada_spelling.yaml",
                program_headings_path=PROJECT_ROOT / "config" / "program_headings.yaml",
                regular_programs_dir=PROJECT_ROOT / "config" / "regular_programs",
            )
            suggestions = audit_kannada_spelling(transcripts_dir=root, rules=rules, min_count=2, max_distance=1)
            observed = {s["observed"]: s["suggested"] for s in suggestions}
            self.assertEqual(observed.get("ಗೀತಾರಾಧನೆ"), "ಗೀತಾರಾಧನ")

    def test_pack_batch_bundle_includes_kannada_spelling_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            wav_dir = root / "pending" / "AIR_Mysuru"
            wav_dir.mkdir(parents=True)
            wav = wav_dir / "291226_0600_291226.wav"
            wav.write_bytes(b"RIFF")
            bundle = root / "meta.tar.gz"
            batch = ColabBatch(index=1, day_keys=(("AIR_Mysuru", "291226"),), wav_items=(("AIR_Mysuru", wav),))
            pack_batch_bundle(
                batch,
                bundle,
                station_config_path=PROJECT_ROOT / "config" / "stations.yaml",
                program_headings_path=PROJECT_ROOT / "config" / "program_headings.yaml",
                pipeline_config_path=PROJECT_ROOT / "config" / "pipeline.yaml",
                regular_programs_dir=PROJECT_ROOT / "config" / "regular_programs",
                include_wavs=False,
            )
            with tarfile.open(bundle, "r:gz") as tar:
                self.assertIn("kannada_spelling.yaml", set(tar.getnames()))

    def test_run_extract_auto_cleans_spelling_only_when_apply_true(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg_dir = root / "config"
            cfg_dir.mkdir()
            (cfg_dir / "stations.yaml").write_text(
                "stations:\n  AIR_Mysuru:\n    display_name: Mysuru\n    name_kn: ಮೈಸೂರು\n",
                encoding="utf-8",
            )
            (cfg_dir / "program_headings.yaml").write_text("common_program_headings: {}\n", encoding="utf-8")
            (cfg_dir / "kannada_spelling.yaml").write_text(
                "schema_version: 2\n"
                "phrases: {}\n"
                "words:\n  ಪ್ರಾಯೋಜಕರು:\n    - ಪ್ರಯೋಜಕರು\n  ಬಾನುಲಿ:\n    - ಬಾನುಳಿ\n",
                encoding="utf-8",
            )
            tx_dir = root / "transcripts" / "AIR_Mysuru"
            tx_dir.mkdir(parents=True)
            tx = tx_dir / "281226_combined_clean_kannada.txt"
            tx.write_text("0635 ಬಾನುಳಿ ಸರಣಿ ಪ್ರಯೋಜಕರು ಸಹಬಾಳ್ವೆ.\n", encoding="utf-8")

            pipe_cfg = PipelineConfig(
                ssh_host="x",
                remote_archive_dir="/r",
                remote_transcripts_dir="/t",
                readonly_legacy_prefix=root / "legacy",
            )
            svc = PipelineService(
                config_provider=types.SimpleNamespace(get_config=lambda: pipe_cfg),  # type: ignore[arg-type]
                transfer=types.SimpleNamespace(),  # type: ignore[arg-type]
                transcoder=types.SimpleNamespace(),  # type: ignore[arg-type]
                colab_runner=types.SimpleNamespace(),  # type: ignore[arg-type]
                archive_dir=root / "fm_archive",
                transcripts_dir=root / "transcripts",
                web_dir=root / "web",
                station_config_path=cfg_dir / "stations.yaml",
                program_headings_path=cfg_dir / "program_headings.yaml",
            )

            # Dry-run must NOT modify the transcript file
            svc.run_extract(apply=False)
            self.assertIn("ಪ್ರಯೋಜಕರು", tx.read_text(encoding="utf-8"))

            # Apply cleans the transcript and extracts clean JSON
            svc.run_extract(apply=True, date_mode="today")
            cleaned = tx.read_text(encoding="utf-8")
            self.assertIn("ಬಾನುಲಿ", cleaned)
            self.assertIn("ಪ್ರಾಯೋಜಕರು", cleaned)
            json_text = (root / "web" / "data" / "AIR_Mysuru.json").read_text(encoding="utf-8")
            self.assertIn("ಪ್ರಾಯೋಜಕರು", json_text)
            self.assertNotIn("ಪ್ರಯೋಜಕರು", json_text)


if __name__ == "__main__":
    unittest.main()
