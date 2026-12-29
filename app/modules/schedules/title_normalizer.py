"""Live mtime-cached normalizer that strips past/future broadcast tense phrasing from schedule titles."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
DEFAULT_TITLE_CLEANUP_YAML = PROJECT_ROOT / "config" / "title_cleanup.yaml"

_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class _CompiledRule:
    regex: re.Pattern[str]
    replacement: str


@dataclass(frozen=True)
class _RuleSet:
    kn: tuple[_CompiledRule, ...]
    en: tuple[_CompiledRule, ...]


_CACHE_MTIME: float | None = None
_CACHE_PATH: Path | None = None
_CACHE_RULES: _RuleSet = _RuleSet(kn=(), en=())


def _compile_list(raw_items: Any) -> tuple[_CompiledRule, ...]:
    if not isinstance(raw_items, list):
        return ()
    compiled: list[_CompiledRule] = []
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        pat = item.get("pattern")
        if not isinstance(pat, str) or not pat:
            continue
        repl = str(item.get("replacement", ""))
        flags = re.IGNORECASE if item.get("ignore_case") else 0
        try:
            compiled.append(_CompiledRule(regex=re.compile(pat, flags), replacement=repl))
        except re.error:
            continue
    return tuple(compiled)


def load_cleanup_rules(yaml_path: Path = DEFAULT_TITLE_CLEANUP_YAML) -> _RuleSet:
    """Load and mtime-cache cleanup regex rules from config/title_cleanup.yaml."""
    global _CACHE_MTIME, _CACHE_PATH, _CACHE_RULES

    if not yaml_path.exists():
        return _RuleSet(kn=(), en=())

    mtime = yaml_path.stat().st_mtime
    if _CACHE_PATH == yaml_path and _CACHE_MTIME == mtime:
        return _CACHE_RULES

    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    rules = _RuleSet(
        kn=_compile_list(data.get("kn_patterns")),
        en=_compile_list(data.get("en_patterns")),
    )
    _CACHE_PATH = yaml_path
    _CACHE_MTIME = mtime
    _CACHE_RULES = rules
    return rules


def _normalize_single_line(
    line: str,
    lang: str,
    *,
    yaml_path: Path = DEFAULT_TITLE_CLEANUP_YAML,
) -> str:
    original = _WS_RE.sub(" ", line).strip()
    if not original:
        return original

    rules = load_cleanup_rules(yaml_path)
    lang_rules = rules.kn if lang == "kn" else rules.en
    result = original
    for rule in lang_rules:
        result = rule.regex.sub(rule.replacement, result).strip()
    result = _WS_RE.sub(" ", result).strip()
    return result if result else original


def normalize_program_title(
    text: str,
    lang: str,
    *,
    yaml_path: Path = DEFAULT_TITLE_CLEANUP_YAML,
) -> str:
    """Strip tense-inflected broadcast phrasing while preserving `\\n` heading/subheading splits."""
    if not isinstance(text, str):
        return text
    if "\n" in text:
        parts = [_normalize_single_line(part, lang, yaml_path=yaml_path) for part in text.splitlines()]
        cleaned = [p for p in parts if p]
        return "\n".join(cleaned)
    return _normalize_single_line(text, lang, yaml_path=yaml_path)


def normalize_schedule_payload(
    payload: dict[str, Any],
    *,
    yaml_path: Path = DEFAULT_TITLE_CLEANUP_YAML,
) -> dict[str, Any]:
    """Normalize Kannada and English program titles across a station schedule JSON payload."""
    days = payload.get("days")
    if isinstance(days, dict):
        day_objs = [d for d in days.values() if isinstance(d, dict)]
    elif isinstance(days, list):
        day_objs = [d for d in days if isinstance(d, dict)]
    else:
        return payload

    for day in day_objs:
        slots = day.get("slots")
        if not isinstance(slots, list):
            continue
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            prog = slot.get("program")
            heading_obj = slot.get("heading")
            heading_map: dict[str, str] = dict(heading_obj) if isinstance(heading_obj, dict) else {}
            sub_obj = slot.get("subheading")
            sub_map: dict[str, str] = dict(sub_obj) if isinstance(sub_obj, dict) else {}

            if isinstance(prog, dict):
                for lang in ("kn", "en", "rom"):
                    raw_val = prog.get(lang)
                    if not isinstance(raw_val, str) or not raw_val.strip():
                        continue
                    norm_val = (
                        normalize_program_title(raw_val, lang, yaml_path=yaml_path)
                        if lang in ("kn", "en")
                        else raw_val.strip()
                    )
                    prog[lang] = norm_val
                    if "\n" in norm_val:
                        head, _, rest = norm_val.partition("\n")
                        head = head.strip()
                        rest = rest.strip()
                        if head and not heading_map.get(lang):
                            heading_map[lang] = head
                        if rest and not sub_map.get(lang) and rest.casefold() != head.casefold():
                            sub_map[lang] = rest

            for lang in ("kn", "en"):
                if isinstance(heading_map.get(lang), str) and heading_map[lang].strip():
                    heading_map[lang] = _normalize_single_line(heading_map[lang], lang, yaml_path=yaml_path)
                if isinstance(sub_map.get(lang), str) and sub_map[lang].strip():
                    sub_map[lang] = _normalize_single_line(sub_map[lang], lang, yaml_path=yaml_path)
                    if heading_map.get(lang) and sub_map[lang].casefold() == heading_map[lang].casefold():
                        sub_map.pop(lang, None)

            if heading_map:
                slot["heading"] = heading_map
            if sub_map:
                slot["subheading"] = sub_map
            elif "subheading" in slot and not sub_map:
                slot.pop("subheading", None)

            for key in ("kn", "program_kn", "title_kn"):
                val = slot.get(key)
                if isinstance(val, str) and val.strip():
                    slot[key] = normalize_program_title(val, "kn", yaml_path=yaml_path)
            for key in ("en", "program_en", "title_en"):
                val = slot.get(key)
                if isinstance(val, str) and val.strip():
                    slot[key] = normalize_program_title(val, "en", yaml_path=yaml_path)
    return payload
