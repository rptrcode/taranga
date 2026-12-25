"""Protocol interfaces for the auth module's external boundaries."""

from __future__ import annotations

from typing import Protocol


class ListenerNameRepositoryProtocol(Protocol):
    """Persistence boundary for admin-assigned listener display names."""

    def get_all(self) -> dict[str, str]:
        """Return all saved display names keyed by browser_id."""
        ...

    def set_name(self, browser_id: str, display_name: str) -> None:
        """Save a display name or remove it when blank."""
        ...


class ArchivePathValidatorProtocol(Protocol):
    """Validates and canonicalizes an archive-relative audio path."""

    def validate(self, rel_path: str) -> str | None:
        """Return canonical relative path if valid and existing, else None."""
        ...


class StationIdsProviderProtocol(Protocol):
    """Provides configured station IDs for inferring station labels from recording paths."""

    def get_station_ids(self) -> set[str]:
        """Return the set of known station IDs."""
        ...
