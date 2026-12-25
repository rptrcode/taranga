"""Protocol interfaces for the schedules module."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from .models import ProgramCatalog, TranscriptBulletin


class ProgramCatalogProvider(Protocol):
    """Provides canonical recurring show headings, per-station slots, and station metadata."""

    def get_catalog(self) -> ProgramCatalog: ...

    def get_stations_manifest(self) -> list[dict[str, Any]]: ...


class TranscriptRepository(Protocol):
    """Lists and reads schedule bulletin transcript files from storage."""

    def list_bulletins(self, station_id: str | None = None) -> list[TranscriptBulletin]: ...

    def read_transcript(self, station_id: str, source: str) -> str | None: ...


class ScheduleDataRepository(Protocol):
    """Resolves public generated schedule JSON files (stations.json, <station_id>.json)."""

    def resolve_data_file(self, filename: str) -> Path | None: ...

    def read_station_summary(self, station_id: str) -> tuple[int, int] | None: ...
