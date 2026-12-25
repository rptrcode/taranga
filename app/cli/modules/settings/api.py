"""HTTP API calls for the settings CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


class SettingsCliApi:
    """Routes settings CLI requests through TarangaApiClient."""

    def __init__(self, client: TarangaApiClient) -> None:
        self._client = client

    def get_settings(self) -> dict[str, Any]:
        return self._client.get("/api/settings")

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        return self._client.put("/api/settings", {"settings": updates})

    def reset_settings(self) -> dict[str, Any]:
        return self._client.post("/api/settings/reset", {})
