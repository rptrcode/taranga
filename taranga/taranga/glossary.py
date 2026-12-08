"""Build and incrementally update a Kannada FM radio glossary JSON from transcripts.

Why this exists:
- Stage 3 of the Colab 4-stage pipeline uses a domain glossary of recurring Kannada
  radio terms so Gemma-2 snaps Whisper ASR typos to the right standard spellings.
- Instead of maintaining that list manually, this module scans Kannada `.txt`
  transcripts locally (via `taranga build-glossary`), counts frequent Kannada
  words, filters out known ASR noise tokens, and exports a `glossary.json` file
  that can be uploaded to Google Drive and updated automatically by the Colab run.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import datetime
import json
from pathlib import Path
import re
from typing import Any

# Matches pure Kannada-script words of at least 3 Unicode characters (U+0C80..U+0CFF).
KANNADA_WORD_RE = re.compile(r"[\u0C80-\u0CFF]+")

# Default ASR hallucination / noise tokens, known Whisper misspellings, and generic filler words to exclude.
DEFAULT_STOPWORDS: tuple[str, ...] = (
    # Whisper ASR hallucinations / music-intro repetition loops
    "ಡೂಡೂ",
    "ಜೋರಿ",
    "ಫೋಟೋಸ್",
    "ಅಂಡ್",
    "ಹ್ಯಾಪಿ",
    "ನಾನ್ಸಿ",
    "ಜರ್ನಿ",
    "ವಿಶೀವನ",
    "ನೋಡತಾ",
    "ಹೇಳ್ತೀವಿ",
    # Frequent Whisper ASR misspellings (never teach Stage 3 LLM these typos)
    "ಆಕಾಶ್ವಾಣಿ",
    "ಆಕಾಶಬಾಣಿ",
    "ನಿಮಷಕ್ಕೆ",
    "ಮಿಷಕ್ಕೆ",
    "ನಿಮಷ್ಯಕ್ಕೆ",
    "ನಮಷೆಗೆ",
    "ರಿಮೆಷ್ಯಕ್ಕೆ",
    "ಮುಷುಕ್ಕೆ",
    "ಗಂಟು",
    "ಗಂಟ",
    "ಗುಂಟೆ",
    "ಕಟ್ಟಿಗೆ",
    "ಕಟ್ಟೆ",
    "ಕಟ್ಟಾ",
    "ಮೂವತ್ತೆಂದು",
    "ಮುವತ್ತು",
    "ಮೂವತ್ತ",
    "ಎರೆಡು",
    "ಬೆಳಿಗೆ",
    "ಮಧ್ಯಾಹ್ನು",
    "ಮದಾನ",
    "ನಾಳು",
    "ನಾಲು",
    "ಸೆಂಡ್ಸ್",
    "ಪ್ರಾಯಜಿತ",
    "ಪ್ರಯೋಜಿತ",
    "ಪ್ರಾಯುಜಿತ",
    "ಪ್ರಾಜುತ",
    "ಪ್ರಾಯುಚಿತ",
    "ಪ್ರಾಶಿತ",
    "ಪ್ರಾರ್ಶಿತ",
    "ಪ್ರಾರ್ಥಿಕ",
    "ಪ್ರಾಯೋಜಿಕರು",
    "ಪ್ರಯೋಜಕರು",
    "ಪ್ರಾಜಕರು",
    "ಪ್ರಾಜಕುರು",
    "ಪ್ರಾಯುಜಕರು",
    "ಬಾನುಲ್ಲಿ",
    "ಭಾನುಲಿ",
    "ಬಾನುಳಿ",
    "ಬಾಂಡುಳಿ",
    "ಬಾನುಹಿಸರಣಿ",
    "ನೀಲಾಯದಿಂದ",
    "ನಿಲ್ಲಿಯದಿಂದ",
    "ರಾಜ್ಯವೇಪಿ",
    "ರಾಜ್ಯವೆಪಿ",
    "ವ್ಯಾಪಿಜಾಲದಲ್ಲಿ",
    "ಕೇಳುತ್ತಿರಿ",
    "ಕೆಳ್ಳುತ್ತಿರಿ",
    "ಕಿಳುವಿರಿ",
    "ಪ್ರಸುದ್ಧಿ",
    "ಪ್ರಸ್ತಿತಿ",
    "ಪ್ರಸುತಿ",
    "ಶಾಸ್ತ್ರಿಯ",
    "ಶಾಸ್ತ್ರೇ",
    "ಗೀತಗಳ",
    "ಚಿತ್ರಗೀತಗಳ",
    "ಭಾವಗೀತಗಳು",
    "ಶೂತ್ರುಗಳ",
    "ಶೋತ್ರುಗಳ",
    "ಶ್ವತ್ರುಗಳ",
    "ಶುರೋತ್ರಗಳ",
    "ಶ್ರೋತ್ರಗಳ",
    "ಶ್ರೋತ್ರುಗಳ",
    "ಶೃತ್ರುಗಳ",
    "ಶ್ರೋದ್ರಗಳ",
    "ಸಾಬ್ತಾಹಿಕ",
    "ಅಭಿವೃದ್ಧ",
    "ಸಂಸ್ಕೃತ್ತದಲ್ಲಿ",
    "ವಜನಾಮೃತ",
    "ನವ್ರ",
    "ಒನಸ್ಪಂದನ",
    "ಶುಭವದೆಯ",
    "ಚಿತ್ರಥಾನ",
    "ಸಖ್ಯ",
    "ಸಹಿಲಿ",
    "ಧನಶ್ಯ",
    "ಫೋನಿನ್",
    "ಫೋನಿಂಗ್",
    "ಫೋನಿನ",
    "ದಾರಬಾಡ",
    "ಧಾರಬಾಡ",
    "ಧಾರ್ವಾಡ",
    "ಧಾರವಡ",
    "ಮೈಸೂರನ",
    "ಸಾಧ್ಯಕರ",
    "ಲೈಖನ",
    "ಲೈಕನ",
    "ಮುನ್ನಚರಿಕೆಗಳು",
    "ಮೊನ್ನೆಚ್ರಿಕೆಗಳು",
    "ಕಿಸಾನುವಾಡಿ",
    "ಕಿಸಾನ್ವಾಣಿ",
    "ಅಯುರ್ವೆದ",
    "ಆಯುರ್ವೇದ್ಯ",
    "ಸ್ವಾಸಕೋಶ",
    "ಏಟ್ಸ್",
    "ಅಭಿಲಾಶ",
    "ಪುಷ್ಪಾಹಾರ್",
    # Generic high-frequency Kannada function / filler words
    "ಇದು",
    "ನಮ್ಮ",
    "ಅವರ",
    "ಇಲ್ಲಿ",
    "ಅಲ್ಲಿ",
    "ಅಂತ",
    "ನಂತರ",
    "ಇನ್ನು",
    "ಇದೆ",
    "ಅಂದ್ರೆ",
    "ಎಂದು",
    "ಏನು",
    "ಇಷ್ಟು",
    "ನಿಮ್ಮ",
    "ನಮಗೆ",
    "ನಾವು",
    "ಹಾಗೂ",
    "ಮತ್ತು",
    "ಮತ್ತೆ",
    "ಇದರಲ್ಲಿ",
    "ಅವರಿಂದ",
    "ಅವರೊಂದಿಗೆ",
)

# Log and non-Kannada derived suffixes that must be ignored when scanning a directory.
IGNORED_FILENAMES: set[str] = {
    "transcription_timing_debug.txt",
    "clean_translate_timing.txt",
    "pipeline_timing.txt",
    "pipeline_4stage_timing.txt",
}


def is_kannada_transcript_file(path: Path) -> bool:
    """Return True if `path` is a Kannada .txt transcript (excluding English/Romanized/logs)."""
    if not path.is_file() or path.suffix.lower() != ".txt":
        return False
    if path.name in IGNORED_FILENAMES:
        return False
    if path.stem.endswith("_english") or path.stem.endswith("_romanized"):
        return False
    return True


def count_kannada_words_in_text(
    text: str,
    *,
    min_length: int = 3,
    stopwords: set[str] | None = None,
) -> Counter[str]:
    """Count Kannada-script words in `text` meeting `min_length` and not in `stopwords`."""
    blocked = stopwords or set()
    counts: Counter[str] = Counter()
    for word in KANNADA_WORD_RE.findall(text):
        if len(word) >= min_length and word not in blocked:
            counts[word] += 1
    return counts


def _extract_slot_titles_from_station_config(
    station_config_path: Path | None,
) -> list[str]:
    """Collect canonical Kannada `kn` show titles from `station_config.json` regular/weekly slots."""
    if station_config_path is None or not station_config_path.is_file():
        return []
    try:
        data = json.loads(station_config_path.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, dict) or not isinstance(data.get("stations"), dict):
        return []

    titles: list[str] = []
    seen: set[str] = set()
    for st_cfg in data["stations"].values():
        if not isinstance(st_cfg, dict):
            continue
        reg = st_cfg.get("regular_slots", {})
        if isinstance(reg, dict):
            for slot in reg.values():
                if isinstance(slot, dict) and isinstance(slot.get("kn"), str):
                    t = slot["kn"].strip()
                    if t and t not in seen:
                        seen.add(t)
                        titles.append(t)
        wk = st_cfg.get("weekly_slots", {})
        if isinstance(wk, dict):
            for day_map in wk.values():
                if isinstance(day_map, dict):
                    for slot in day_map.values():
                        if isinstance(slot, dict) and isinstance(slot.get("kn"), str):
                            t = slot["kn"].strip()
                            if t and t not in seen:
                                seen.add(t)
                                titles.append(t)
    return titles


def build_glossary_from_directory(
    input_dir: Path | Sequence[Path],
    *,
    output_path: Path,
    min_frequency: int = 50,
    top_n: int | None = None,
    min_length: int = 3,
    merge_existing: bool = False,
    station_config_path: Path | None = None,
) -> dict[str, Any]:
    """Scan all Kannada `.txt` files under `input_dir` (one or more paths) and write `glossary.json`.

    Writes Option 2 schema (`"manual_words": [...]`, `"glossary": {"word": count}`, `"stopwords": [...]`).
    When multiple directories are provided, duplicate transcript filenames across directories
    are counted once (first seen wins) so overlapping transcript folders are never double-counted.
    Preserves existing `manual_words` and `stopwords` if `output_path` already exists, and
    retains only non-stopword Kannada words occurring at least `min_frequency` times
    (default: 50) in `"glossary"` (optionally capped by `top_n`).
    """
    input_paths = [input_dir] if isinstance(input_dir, Path) else list(input_dir)
    if not input_paths:
        raise ValueError("At least one input path is required.")

    txt_files: list[Path] = []
    seen_names: set[str] = set()
    for root in input_paths:
        if not root.exists():
            raise FileNotFoundError(f"Input path not found: {root}")
        candidates = (
            [root]
            if root.is_file()
            else sorted(p for p in root.rglob("*.txt") if is_kannada_transcript_file(p))
        )
        for p in candidates:
            if p.name not in seen_names:
                seen_names.add(p.name)
                txt_files.append(p)

    if not txt_files:
        joined = ", ".join(str(p) for p in input_paths)
        raise FileNotFoundError(f"No Kannada .txt transcripts found under: {joined}")

    stopwords: set[str] = set(DEFAULT_STOPWORDS)
    manual_words: list[str] = []
    word_counts: Counter[str] = Counter()
    prev_files_scanned = 0

    # Preserve existing manual_words and stopwords if output_path already exists so
    # hand-curated entries are never lost when refreshing counts; also merge counts
    # when merge_existing=True.
    if output_path.is_file():
        try:
            existing = json.loads(output_path.read_text(encoding="utf-8"))
            if isinstance(existing, dict):
                stopwords.update(w for w in existing.get("stopwords", []) if isinstance(w, str))
                seen_manual: set[str] = set()
                for w in existing.get("manual_words", []):
                    if isinstance(w, str):
                        cleaned = w.strip()
                        if cleaned and cleaned not in stopwords and cleaned not in seen_manual:
                            seen_manual.add(cleaned)
                            manual_words.append(cleaned)
                if merge_existing:
                    # Support both Option 2 ("glossary": {word: count}) and legacy ("word_counts": {word: count}).
                    raw_counts = (
                        existing.get("glossary")
                        if isinstance(existing.get("glossary"), dict)
                        else existing.get("word_counts", {})
                    )
                    if isinstance(raw_counts, dict):
                        for w, c in raw_counts.items():
                            if isinstance(w, str) and isinstance(c, int) and w not in stopwords:
                                word_counts[w] += c
                    prev_files_scanned = int(existing.get("files_scanned", 0))
        except Exception:
            pass

    # Also merge canonical show titles from station_config.json (regular_slots & weekly_slots)
    # into manual_words so Stage 3 always has exact spellings for recurring shows.
    seen_manual_final = set(manual_words)
    for title in _extract_slot_titles_from_station_config(station_config_path):
        if title not in stopwords and title not in seen_manual_final:
            seen_manual_final.add(title)
            manual_words.append(title)

    for txt_path in txt_files:
        text = txt_path.read_text(encoding="utf-8", errors="ignore")
        word_counts.update(
            count_kannada_words_in_text(text, min_length=min_length, stopwords=stopwords)
        )

    # Auto-counted glossary map retains only non-stopword Kannada words occurring >= min_frequency.
    qualifying_pairs = sorted(
        ((w, c) for w, c in word_counts.items() if c >= min_frequency and w not in stopwords),
        key=lambda item: (-item[1], item[0]),
    )
    if top_n is not None and top_n > 0:
        qualifying_pairs = qualifying_pairs[:top_n]

    glossary_map = dict(qualifying_pairs)

    payload: dict[str, Any] = {
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "min_frequency": min_frequency,
        "top_n": top_n,
        "min_length": min_length,
        "files_scanned": prev_files_scanned + len(txt_files),
        "manual_words": manual_words,
        "glossary": glossary_map,
        "stopwords": sorted(stopwords),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload
