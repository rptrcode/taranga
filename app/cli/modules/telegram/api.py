"""HTTP-only API client wrappers for the Telegram CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


def get_status(client: TarangaApiClient) -> dict[str, Any]:
    """Fetch GET /api/telegram/status."""
    return client.get("/api/telegram/status")


def send_now(client: TarangaApiClient) -> dict[str, Any]:
    """Trigger POST /api/telegram/send-now."""
    return client.post("/api/telegram/send-now", json_body={})


def run_ops_check(
    client: TarangaApiClient,
    *,
    force: bool = False,
    check_streams: bool = True,
) -> dict[str, Any]:
    """Trigger POST /api/telegram/ops-check."""
    return client.post(
        "/api/telegram/ops-check",
        params={"force": str(force).lower(), "check_streams": str(check_streams).lower()},
    )


def send_daily_digest(client: TarangaApiClient, *, force: bool = True) -> dict[str, Any]:
    """Trigger POST /api/telegram/daily-digest."""
    return client.post("/api/telegram/daily-digest", params={"force": str(force).lower()})
