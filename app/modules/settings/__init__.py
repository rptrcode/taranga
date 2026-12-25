"""Public entry point for the settings module."""

from __future__ import annotations

from .models import DEFAULT_SETTINGS
from .repository import SettingsRepository, YamlSettingsProvider
from .router import router
from .service import SettingsService, parse_tag_preference

__all__ = [
    "DEFAULT_SETTINGS",
    "SettingsRepository",
    "SettingsService",
    "YamlSettingsProvider",
    "parse_tag_preference",
    "router",
]
