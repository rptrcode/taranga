"""HTTP API calls for the favorites CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


class FavoritesCliApi:
    """Thin HTTP wrapper over `/api/favorites` endpoints."""

    def __init__(self, client: TarangaApiClient) -> None:
        self._client = client

    def list_favorites(self) -> dict[str, Any]:
        return self._client.get("/api/favorites")

    def add_favorite(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._client.post("/api/favorites", json_body=payload)

    def toggle_favorite(self, payload: dict[str, Any]) -> dict[str, Any]:
        return self._client.post("/api/favorites/toggle", json_body=payload)

    def delete_favorite(self, *, station_id: str, schedule_date: str, slot_time: str) -> dict[str, Any]:
        return self._client.delete(
            "/api/favorites",
            params={
                "station_id": station_id,
                "schedule_date": schedule_date,
                "slot_time": slot_time,
            },
        )
