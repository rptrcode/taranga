"""Protocol interfaces for the favorites module."""

from __future__ import annotations

from typing import Any, Protocol

from .models import FavoriteProgram


class FavoritesRepositoryProtocol(Protocol):
    """Persistence contract for shared/legacy favorites."""

    def list_all(self) -> list[FavoriteProgram]:
        """Return all persisted favorites ordered newest-first."""
        ...

    def exists(self, station_id: str, schedule_date: str, slot_time: str) -> bool:
        """Check whether a favorite entry already exists for the given slot."""
        ...

    def upsert(self, item: FavoriteProgram) -> FavoriteProgram:
        """Insert or update a favorite entry and return the stored record."""
        ...

    def delete(self, station_id: str, schedule_date: str, slot_time: str) -> bool:
        """Delete a favorite entry, returning True if a row was removed."""
        ...


class ScheduleDataLookupProtocol(Protocol):
    """Read-only lookup of per-station schedule JSON files for favorite enrichment."""

    def load_station_schedule(self, station_id: str) -> dict[str, Any] | None:
        """Return parsed `<station_id>.json` schedule data, or None if absent."""
        ...
