"""Public entry point for the tags module."""

from __future__ import annotations

from .models import ManualTagRecord, ScheduleBroadcast, TagExclusionRecord, TagRuleRecord, normalize_tag
from .repository import (
    FileSystemScheduleCorpusProvider,
    SettingsTagVisibilityProvider,
    TagsRepository,
)
from .router import router
from .service import TagsService

__all__ = [
    "FileSystemScheduleCorpusProvider",
    "ManualTagRecord",
    "ScheduleBroadcast",
    "SettingsTagVisibilityProvider",
    "TagExclusionRecord",
    "TagRuleRecord",
    "TagsRepository",
    "TagsService",
    "normalize_tag",
    "router",
]
