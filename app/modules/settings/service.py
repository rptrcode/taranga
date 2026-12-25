"""Pure domain service for UI settings merging, validation, guest redaction, and reset."""

from __future__ import annotations

import json
import logging
import re

from app.core.exceptions import ValidationError

from .interfaces import SettingsRepositoryProtocol, YamlDefaultsProviderProtocol
from .models import DEFAULT_SETTINGS, PRESERVED_ON_RESET_KEYS

_LOG = logging.getLogger(__name__)
_SETTING_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_MAX_VALUE_LEN = 16384


def parse_tag_preference(raw: str) -> list[str]:
    """Parse a JSON array or comma-separated tag preference list into clean tag names."""
    text = (raw or "").strip()
    if not text:
        return []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(item).strip() for item in parsed if str(item).strip()]
        except ValueError:
            _LOG.warning("Failed to parse JSON tag preference; falling back to CSV split")
    return [part.strip() for part in text.split(",") if part.strip()]


class SettingsService:
    """Manages merged UI settings with precedence: defaults < ui_settings.yaml < SQLite."""

    def __init__(
        self,
        repository: SettingsRepositoryProtocol,
        yaml_provider: YamlDefaultsProviderProtocol,
    ) -> None:
        self._repo = repository
        self._yaml = yaml_provider

    def get_settings(self, *, is_admin: bool) -> dict[str, str]:
        """Return merged settings, redacting hidden tag preferences for non-admin guests."""
        merged = self._load_merged()
        if not is_admin:
            hidden_raw = merged.pop("hidden_tags", "")
            hidden = {tag.lower() for tag in parse_tag_preference(hidden_raw)}
            if hidden and "tag_display_order" in merged:
                ordered = parse_tag_preference(merged["tag_display_order"])
                visible = [tag for tag in ordered if tag.lower() not in hidden]
                merged["tag_display_order"] = json.dumps(visible, ensure_ascii=False)
        return merged

    def update_settings(self, updates: dict[str, str | int | float | bool]) -> dict[str, str]:
        """Validate and persist one or more settings, returning the freshly merged map."""
        if not updates:
            raise ValidationError("No settings provided")

        normalized: dict[str, str] = {}
        for raw_key, raw_val in updates.items():
            key = str(raw_key).strip()
            if not _SETTING_KEY_RE.fullmatch(key):
                raise ValidationError(f"Invalid setting key: {raw_key!r}")
            if isinstance(raw_val, bool):
                value = "true" if raw_val else "false"
            else:
                value = str(raw_val)
            if len(value) > _MAX_VALUE_LEN:
                raise ValidationError(f"Setting value too long for key: {key}")
            normalized[key] = value

        self._repo.upsert_many(normalized)
        _LOG.info("Updated %d shared UI setting(s): %s", len(normalized), sorted(normalized))
        return self._load_merged()

    def reset_settings(self) -> dict[str, str]:
        """Reset shared display settings while retaining guest tag visibility (`hidden_tags`)."""
        self._repo.clear_except(PRESERVED_ON_RESET_KEYS)
        _LOG.info("Reset shared UI settings (preserved=%s)", sorted(PRESERVED_ON_RESET_KEYS))
        return self._load_merged()

    def _load_merged(self) -> dict[str, str]:
        merged = dict(DEFAULT_SETTINGS)
        merged.update(self._yaml.load_defaults())
        merged.update(self._repo.get_all())
        return merged
