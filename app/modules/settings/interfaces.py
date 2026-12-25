"""Protocol interfaces for the settings module's external boundaries."""

from __future__ import annotations

from typing import Protocol


class SettingsRepositoryProtocol(Protocol):
    """Persistence boundary for saved SQLite user settings."""

    def get_all(self) -> dict[str, str]:
        """Return all persisted key-value pairs."""
        ...

    def upsert_many(self, updates: dict[str, str]) -> None:
        """Persist one or more setting key-value pairs atomically."""
        ...

    def clear_except(self, preserved_keys: frozenset[str]) -> None:
        """Delete all saved settings except keys in preserved_keys."""
        ...


class YamlDefaultsProviderProtocol(Protocol):
    """Reads live default overrides from ui_settings.yaml."""

    def load_defaults(self) -> dict[str, str]:
        """Return flat string key-value defaults from ui_settings.yaml."""
        ...
