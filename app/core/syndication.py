"""Shared mtime-cached loader and resolver for `config/syndicated_programs.yaml`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from app.core.config import load_yaml_mapping

_DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "syndicated_programs.yaml"
_WS_RE = re.compile(r"\s+")
_TRAILING_PUNCT_RE = re.compile(r"[\s.,:;—–\-/|]+$")


def _norm(text: str) -> str:
    return _TRAILING_PUNCT_RE.sub("", _WS_RE.sub(" ", text.strip())).casefold()


@dataclass(frozen=True)
class SyndicatedProgramSpec:
    """Canonical cross-station syndicated program definition."""

    syndicated_id: str
    title_kn: str
    title_en: str
    preferred_stations: tuple[str, ...]
    match_keys: frozenset[str]


@dataclass(frozen=True)
class SyndicatedCatalog:
    """Indexed lookup table for syndicated programs."""

    specs_by_id: dict[str, SyndicatedProgramSpec]
    key_to_id: dict[str, str]
    default_preferred_stations: tuple[str, ...]

    def resolve_id(
        self,
        *,
        title_kn: str = "",
        title_en: str = "",
        configured_tag: str = "",
    ) -> str | None:
        """Return canonical `syndicated_id` if any provided label matches a configured syndicated show."""
        for raw in (configured_tag, title_kn, title_en):
            if not raw:
                continue
            head = raw.partition("\n")[0]
            normed = _norm(head)
            if normed and normed in self.key_to_id:
                return self.key_to_id[normed]
        return None

    def station_rank(self, syndicated_id: str, station_id: str) -> tuple[int, str]:
        """Return sortable preference rank `(index, station_id)` for selecting primary/fallback audio."""
        spec = self.specs_by_id.get(syndicated_id)
        prefs = spec.preferred_stations if (spec and spec.preferred_stations) else self.default_preferred_stations
        try:
            idx = prefs.index(station_id)
        except ValueError:
            idx = len(prefs)
        return (idx, station_id)


def load_syndicated_catalog(config_path: Path | None = None) -> SyndicatedCatalog:
    """Load `config/syndicated_programs.yaml` via mtime-cached YAML mapping."""
    path = config_path or _DEFAULT_CONFIG_PATH
    raw = load_yaml_mapping(path)
    default_prefs_raw = raw.get("default_preferred_stations")
    default_prefs = tuple(
        str(s).strip() for s in (default_prefs_raw or []) if str(s).strip()
    ) if isinstance(default_prefs_raw, list) else ()

    programs_raw = raw.get("programs")
    specs_by_id: dict[str, SyndicatedProgramSpec] = {}
    key_to_id: dict[str, str] = {}

    if isinstance(programs_raw, dict):
        for syn_id, entry in programs_raw.items():
            if not isinstance(syn_id, str) or not isinstance(entry, dict):
                continue
            clean_id = syn_id.strip()
            if not clean_id:
                continue
            title = entry.get("title") if isinstance(entry.get("title"), dict) else {}
            title_kn = str(title.get("kn") or "").strip()
            title_en = str(title.get("en") or "").strip()
            prefs_raw = entry.get("preferred_stations")
            prefs = tuple(
                str(s).strip() for s in (prefs_raw or []) if str(s).strip()
            ) if isinstance(prefs_raw, list) else default_prefs

            keys: set[str] = set()
            for candidate in (
                title_kn,
                title_en,
                *(entry.get("aliases_kn") or []),
                *(entry.get("aliases_en") or []),
            ):
                normed = _norm(str(candidate or ""))
                if normed:
                    keys.add(normed)
                    key_to_id.setdefault(normed, clean_id)

            specs_by_id[clean_id] = SyndicatedProgramSpec(
                syndicated_id=clean_id,
                title_kn=title_kn,
                title_en=title_en,
                preferred_stations=prefs,
                match_keys=frozenset(keys),
            )

    return SyndicatedCatalog(
        specs_by_id=specs_by_id,
        key_to_id=key_to_id,
        default_preferred_stations=default_prefs,
    )
