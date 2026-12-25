"""Public entry point for the YAML-only regular_programs module."""

from __future__ import annotations

from .models import RegularScheduleCorpus, RegularScheduleSlot
from .repository import (
    FileSystemRegularScheduleProvider,
    YamlRegularCatalogProvider,
)
from .router import router
from .service import RegularProgramsService

__all__ = [
    "FileSystemRegularScheduleProvider",
    "RegularProgramsService",
    "RegularScheduleCorpus",
    "RegularScheduleSlot",
    "YamlRegularCatalogProvider",
    "router",
]
