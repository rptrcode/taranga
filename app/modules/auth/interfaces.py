"""Protocol interfaces for the auth module's external boundaries."""

from __future__ import annotations

from typing import Protocol


class ListenerNameRepositoryProtocol(Protocol):
    """Persistence boundary for admin-assigned listener display names."""

    def get_all(self) -> dict[str, str]:
        """Return all saved display names keyed by browser_id."""
        ...


class RememberTokenStoreProtocol(Protocol):
    """Persistence boundary for hashed, expiring admin remember credentials."""

    def add(self, token_hash: str, expires_at: float, now: float) -> None:
        """Store a new token digest and remove expired entries."""
        ...

    def rotate(self, token_hash: str, replacement_hash: str, now: float) -> float | None:
        """Atomically replace a valid digest and return its original expiry."""
        ...

    def revoke(self, token_hash: str) -> None:
        """Remove a token digest if it exists."""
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
