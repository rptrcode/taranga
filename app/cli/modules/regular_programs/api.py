"""HTTP API calls for the read-only regular_programs CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


def list_regular_programs(client: TarangaApiClient, *, station_id: str = "") -> dict[str, Any]:
    params = {"station_id": station_id} if station_id else None
    return client.get("/api/regular-programs", params=params)
