"""Deterministic Kannada spelling normalization, retroactive cleanup, and audit helper."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Any, Callable

from app.core.config import load_yaml_mapping

_KN_WORD_RE = re.compile(r"[\u0C80-\u0CFF]+")


@dataclass(frozen=True)
class KannadaSpellingRules:
    """Compiled Kannada phrase & word replacement rules."""

    phrases: tuple[tuple[re.Pattern[str], str, str], ...]
    words: tuple[tuple[re.Pattern[str], str, str], ...]
    wrong_words: frozenset[str]
    canonical_words: frozenset[str]

    @property
    def total_rules(self) -> int:
        return len(self.phrases) + len(self.words)


def _compile_kn_boundary_pattern(term: str) -> re.Pattern[str]:
    """Compile a Kannada-script boundary-safe regex (avoids Python `\\b` bug on Kannada vowel signs)."""
    return re.compile(rf"(?<![\u0C80-\u0CFF]){re.escape(term)}(?![\u0C80-\u0CFF])", re.UNICODE)


def load_kannada_spelling_rules(
    spelling_yaml_path: Path | None,
    *,
    program_headings_path: Path | None = None,
    regular_programs_dir: Path | None = None,
) -> KannadaSpellingRules:
    """Load canonical Kannada spelling rules from YAML plus aliases from headings/regular programs."""
    phrases_map: dict[str, str] = {}
    words_map: dict[str, str] = {}
    canonical_words: set[str] = set()

    if spelling_yaml_path is not None and Path(spelling_yaml_path).is_file():
        raw = load_yaml_mapping(Path(spelling_yaml_path))
        for wrong, right in (raw.get("phrases") or {}).items():
            w, r = str(wrong).strip(), str(right).strip()
            if w and r and w != r:
                phrases_map[w] = r
                canonical_words.update(_KN_WORD_RE.findall(r))
        for wrong, right in (raw.get("words") or {}).items():
            w, r = str(wrong).strip(), str(right).strip()
            if w and r and w != r:
                words_map[w] = r
                canonical_words.update(_KN_WORD_RE.findall(r))

    if program_headings_path is not None and Path(program_headings_path).is_file():
        headings_raw = load_yaml_mapping(Path(program_headings_path))
        common = headings_raw.get("common_program_headings")
        if isinstance(common, dict):
            for canonical, aliases in common.items():
                c_str = str(canonical).strip()
                if not c_str:
                    continue
                canonical_words.update(_KN_WORD_RE.findall(c_str))
                if isinstance(aliases, list):
                    for alias in aliases:
                        a_str = str(alias).strip()
                        if a_str and a_str != c_str and a_str not in phrases_map and a_str not in words_map:
                            if " " in a_str or " " in c_str:
                                phrases_map[a_str] = c_str
                            else:
                                words_map[a_str] = c_str

    if regular_programs_dir is not None and Path(regular_programs_dir).is_dir():
        for rp_path in sorted(Path(regular_programs_dir).glob("*.yaml")):
            rp_raw = load_yaml_mapping(rp_path)
            for item in rp_raw.get("programs") or []:
                if not isinstance(item, dict):
                    continue
                title = item.get("title")
                kn_title = str(title.get("kn") or "").strip() if isinstance(title, dict) else ""
                if kn_title:
                    canonical_words.update(_KN_WORD_RE.findall(kn_title))

    # Apply longest phrases first so multi-word corrections take priority over single-word ones.
    compiled_phrases = tuple(
        (_compile_kn_boundary_pattern(w), w, r)
        for w, r in sorted(phrases_map.items(), key=lambda kv: len(kv[0]), reverse=True)
    )
    compiled_words = tuple(
        (_compile_kn_boundary_pattern(w), w, r)
        for w, r in sorted(words_map.items(), key=lambda kv: len(kv[0]), reverse=True)
    )
    wrong_words = frozenset(
        w for w in words_map.keys() if _KN_WORD_RE.fullmatch(w)
    )
    return KannadaSpellingRules(
        phrases=compiled_phrases,
        words=compiled_words,
        wrong_words=wrong_words,
        canonical_words=frozenset(w for w in canonical_words if len(w) >= 3),
    )


def apply_kannada_spelling_fixes(text: str, rules: KannadaSpellingRules) -> tuple[str, int]:
    """Apply phrase and word spelling fixes to `text`, returning `(cleaned_text, replacements_count)`."""
    if not text or rules.total_rules == 0:
        return text, 0
    total_subs = 0
    out = text
    for pat, _wrong, right in rules.phrases:
        out, n = pat.subn(right, out)
        total_subs += n
    for pat, _wrong, right in rules.words:
        out, n = pat.subn(right, out)
        total_subs += n
    return out, total_subs


def clean_transcripts_spelling(
    *,
    transcripts_dir: Path,
    rules: KannadaSpellingRules,
    stations: list[str] | None = None,
    apply: bool = False,
    emit: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Retroactively apply deterministic Kannada spelling rules to `*_combined_clean_kannada.txt` files."""
    t_root = Path(transcripts_dir)
    if not t_root.is_dir():
        return {"files_scanned": 0, "files_changed": 0, "replacements": 0, "apply": apply, "changed_files": []}

    allowed = set(stations) if stations else None
    targets = sorted(
        p
        for p in t_root.glob("*/*_combined_clean_kannada.txt")
        if p.is_file() and (allowed is None or p.parent.name in allowed)
    )
    total = len(targets)
    files_changed = 0
    total_replacements = 0
    changed_files: list[dict[str, Any]] = []

    for idx, path in enumerate(targets, 1):
        rel = path.relative_to(t_root).as_posix()
        if emit is not None and (idx == 1 or idx == total or idx % 10 == 0):
            emit(f"prep [{idx}/{total}] spelling-clean {rel}")
        original = path.read_text(encoding="utf-8", errors="replace")
        cleaned, count = apply_kannada_spelling_fixes(original, rules)
        if count > 0 and cleaned != original:
            files_changed += 1
            total_replacements += count
            changed_files.append({"file": rel, "replacements": count})
            if apply:
                tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
                tmp.write_text(cleaned, encoding="utf-8")
                os.replace(tmp, path)

    if emit is not None:
        mode = "applied" if apply else "dry-run"
        emit(
            f"spelling-clean ({mode}): scanned={total} files_changed={files_changed} "
            f"replacements={total_replacements}"
        )
    return {
        "files_scanned": total,
        "files_changed": files_changed,
        "replacements": total_replacements,
        "apply": apply,
        "changed_files": changed_files,
    }


def _bounded_levenshtein(a: str, b: str, max_dist: int = 2) -> int:
    """Compute Levenshtein distance between `a` and `b`, short-circuiting above `max_dist`."""
    if abs(len(a) - len(b)) > max_dist:
        return max_dist + 1
    if a == b:
        return 0
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        row_min = i
        for j, cb in enumerate(b, 1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            curr.append(val)
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[-1]


def audit_kannada_spelling(
    *,
    transcripts_dir: Path,
    rules: KannadaSpellingRules,
    min_count: int = 2,
    max_distance: int = 2,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Mine frequent Kannada words in transcripts within edit distance 1..max_distance of canonical words."""
    t_root = Path(transcripts_dir)
    if not t_root.is_dir():
        return []

    counts: Counter[str] = Counter()
    for p in sorted(t_root.glob("*/*_combined_clean_kannada.txt")):
        if p.is_file():
            counts.update(_KN_WORD_RE.findall(p.read_text(encoding="utf-8", errors="ignore")))

    canonical_list = sorted(w for w in rules.canonical_words if len(w) >= 4)
    canonical_set = set(canonical_list)
    already_mapped = set(rules.wrong_words)

    suggestions: list[dict[str, Any]] = []
    for word, cnt in counts.most_common():
        if cnt < min_count or len(word) < 4:
            continue
        if word in canonical_set or word in already_mapped:
            continue
        best_target: str | None = None
        best_dist = max_distance + 1
        for target in canonical_list:
            if target[0] != word[0] and abs(len(target) - len(word)) > 1:
                continue
            d = _bounded_levenshtein(word, target, max_dist=max_distance)
            if 1 <= d < best_dist:
                best_dist = d
                best_target = target
                if d == 1:
                    break
        if best_target is not None:
            suggestions.append({
                "observed": word,
                "suggested": best_target,
                "count": cnt,
                "distance": best_dist,
            })
            if len(suggestions) >= limit:
                break
    return suggestions
