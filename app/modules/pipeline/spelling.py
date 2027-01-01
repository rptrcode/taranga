"""Deterministic Kannada spelling normalization, retroactive cleanup, and audit helper."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import os
from pathlib import Path
import re
from types import MappingProxyType
from typing import Any, Callable, Mapping

import yaml

from app.core.config import load_yaml_mapping

_KN_WORD_RE = re.compile(r"[\u0C80-\u0CFF]+")


@dataclass(frozen=True)
class KannadaSpellingRules:
    """Compiled single-pass Kannada spelling replacement table."""

    pattern: re.Pattern[str] | None
    replacements: Mapping[str, str]
    wrong_words: frozenset[str]
    canonical_words: frozenset[str]

    @property
    def total_rules(self) -> int:
        return len(self.replacements)


class _UniqueKeySafeLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys instead of silently overwriting them."""


def _construct_unique_mapping(loader: _UniqueKeySafeLoader, node: yaml.MappingNode, deep: bool = False) -> dict[Any, Any]:
    loader.flatten_mapping(node)
    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in result
        except TypeError as exc:
            raise yaml.constructor.ConstructorError(
                "while constructing a spelling config mapping",
                node.start_mark,
                "mapping keys must be scalar values",
                key_node.start_mark,
            ) from exc
        if duplicate:
            raise yaml.constructor.ConstructorError(
                "while constructing a spelling config mapping",
                node.start_mark,
                f"duplicate mapping key {key!r}",
                key_node.start_mark,
            )
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueKeySafeLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_unique_mapping,
)


def _load_spelling_config(path: Path) -> dict[str, Any]:
    """Load and validate the versioned spelling YAML without hiding parse errors."""
    try:
        loaded = yaml.load(path.read_text(encoding="utf-8"), Loader=_UniqueKeySafeLoader)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Invalid Kannada spelling config {path}: {exc}") from exc
    if not isinstance(loaded, dict):
        raise ValueError(f"Kannada spelling config {path} must contain a YAML mapping")
    if loaded.get("schema_version") != 2:
        raise ValueError(f"Kannada spelling config {path} requires schema_version: 2")
    extra_keys = set(loaded) - {"schema_version", "phrases", "words"}
    if extra_keys:
        raise ValueError(f"Kannada spelling config {path} has unsupported keys: {sorted(extra_keys)}")
    return loaded


def load_kannada_spelling_rules(
    spelling_yaml_path: Path | None,
    *,
    program_headings_path: Path | None = None,
    regular_programs_dir: Path | None = None,
) -> KannadaSpellingRules:
    """Load canonical Kannada spelling rules from YAML plus aliases from headings/regular programs."""
    replacements: dict[str, str] = {}
    wrong_words: set[str] = set()
    canonical_words: set[str] = set()

    if spelling_yaml_path is not None and Path(spelling_yaml_path).is_file():
        path = Path(spelling_yaml_path)
        raw = _load_spelling_config(path)
        for section in ("phrases", "words"):
            canonical_groups = raw.get(section)
            if not isinstance(canonical_groups, dict):
                raise ValueError(f"Kannada spelling config {path} field {section!r} must be a mapping")
            for canonical, variants in canonical_groups.items():
                if not isinstance(canonical, str) or not canonical.strip() or not _KN_WORD_RE.search(canonical):
                    raise ValueError(f"Kannada spelling config {path} has an invalid canonical value in {section!r}")
                if not isinstance(variants, list) or not variants:
                    raise ValueError(
                        f"Kannada spelling config {path} variants for {canonical!r} must be a non-empty list"
                    )
                canonical = canonical.strip()
                canonical_words.update(_KN_WORD_RE.findall(canonical))
                for variant in variants:
                    if not isinstance(variant, str) or not variant.strip() or not _KN_WORD_RE.search(variant):
                        raise ValueError(
                            f"Kannada spelling config {path} has an invalid variant under {canonical!r}"
                        )
                    wrong = variant.strip()
                    if wrong == canonical:
                        raise ValueError(f"Kannada spelling config {path} maps {canonical!r} to itself")
                    if wrong in replacements:
                        previous = replacements[wrong]
                        raise ValueError(
                            f"Kannada spelling config {path} maps variant {wrong!r} more than once "
                            f"({previous!r} and {canonical!r})"
                        )
                    if section == "words" and not _KN_WORD_RE.fullmatch(wrong):
                        raise ValueError(
                            f"Kannada spelling config {path} word variants must be single Kannada words: {wrong!r}"
                        )
                    replacements[wrong] = canonical
                    if section == "words":
                        wrong_words.add(wrong)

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
                        if a_str and a_str != c_str:
                            replacements.setdefault(a_str, c_str)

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

    ordered_variants = sorted(replacements, key=len, reverse=True)
    matcher = (
        re.compile(
            rf"(?<![\u0C80-\u0CFF])(?P<variant>{'|'.join(re.escape(v) for v in ordered_variants)})(?![\u0C80-\u0CFF])",
            re.UNICODE,
        )
        if ordered_variants
        else None
    )
    return KannadaSpellingRules(
        pattern=matcher,
        replacements=MappingProxyType(replacements),
        wrong_words=frozenset(wrong_words),
        canonical_words=frozenset(w for w in canonical_words if len(w) >= 3),
    )


def apply_kannada_spelling_fixes(text: str, rules: KannadaSpellingRules) -> tuple[str, int]:
    """Apply phrase and word spelling fixes to `text`, returning `(cleaned_text, replacements_count)`."""
    if not text or rules.pattern is None:
        return text, 0
    total_subs = 0

    def replace(match: re.Match[str]) -> str:
        nonlocal total_subs
        total_subs += 1
        return rules.replacements[match.group("variant")]

    return rules.pattern.sub(replace, text), total_subs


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
