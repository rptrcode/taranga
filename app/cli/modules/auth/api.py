"""HTTP API calls for the auth CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


class AuthCliApi:
    """Routes auth CLI requests through TarangaApiClient."""

    def __init__(self, client: TarangaApiClient) -> None:
        self._client = client

    def get_session(self) -> dict[str, Any]:
        return self._client.get("/api/admin/session")

    def login(self, password: str, remember: bool = True) -> dict[str, Any]:
        return self._client.post(
            "/api/admin/session",
            {"password": password, "remember": remember},
            persist_cookies=True,
        )

    def logout(self) -> dict[str, Any]:
        return self._client.delete("/api/admin/session", persist_cookies=True)

    def get_now_playing(self) -> dict[str, Any]:
        return self._client.get("/api/admin/now-playing")

    def set_listener_name(self, browser_id: str, display_name: str) -> dict[str, Any]:
        return self._client.put(
            "/api/admin/listener-name",
            {"browser_id": browser_id, "display_name": display_name},
        )
