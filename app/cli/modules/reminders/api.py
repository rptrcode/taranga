"""HTTP-only API client wrappers for the reminders CLI module."""

from __future__ import annotations

from typing import Any

from app.cli.core import TarangaApiClient


def list_reminders(client: TarangaApiClient) -> dict[str, Any]:
    return client.get("/api/reminders")


def create_reminder(client: TarangaApiClient, payload: dict[str, Any]) -> dict[str, Any]:
    return client.post("/api/reminders", json_body=payload)


def update_reminder(
    client: TarangaApiClient,
    reminder_id: int,
    payload: dict[str, Any],
) -> dict[str, Any]:
    return client.put(f"/api/reminders/{reminder_id}", json_body=payload)


def delete_reminder(client: TarangaApiClient, reminder_id: int) -> dict[str, Any]:
    return client.delete(f"/api/reminders/{reminder_id}")


def fetch_feed_ics(client: TarangaApiClient) -> str:
    return client.request_raw("GET", "/feeds/reminders.ics").text


def fetch_single_ics(client: TarangaApiClient, reminder_id: int) -> str:
    return client.request_raw("GET", f"/api/reminders/{reminder_id}.ics").text
