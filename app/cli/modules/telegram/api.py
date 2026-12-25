"""HTTP-only API client wrappers for the Telegram CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


def get_status(client: TarangaApiClient) -> dict[str, Any]:
    """Fetch GET /api/telegram/status."""
    return client.get("/api/telegram/status")


def send_now(client: TarangaApiClient) -> dict[str, Any]:
    """Trigger POST /api/telegram/send-now."""
    return client.post("/api/telegram/send-now", json={})
