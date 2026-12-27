"""Protocol interfaces for the YAML-only regular_programs module."""

from __future__ import annotations

from typing import Any, Protocol

from .models import RegularScheduleCorpus


class RegularScheduleProviderProtocol(Protocol):
    """Provides mtime-cached broadcast slots and raw regular_programs clusters."""

    def load_corpus(self) -> RegularScheduleCorpus:
        ...


class RegularCatalogProviderProtocol(Protocol):
    """Provides configured daily and weekly recurring slots per station from YAML."""

    def load_station_slots(self) -> dict[str, tuple[list[dict[str, Any]], list[dict[str, Any]]]]:
        ...

    def load_excluded_auto_detected_titles(self) -> dict[str, tuple[str, ...]]:
        ...

    def load_min_auto_detected_days(self) -> int:
        ...
