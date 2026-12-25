"""Pydantic v2 response schemas for the Telegram reporter API."""

from __future__ import annotations

from pydantic import BaseModel


class TelegramStatusResponse(BaseModel):
    """Response payload for GET /api/telegram/status."""

    enabled: bool
    configured: bool
    interval_seconds: int
    suppress_when_idle: bool
    deduplicate_unchanged: bool
    chat_count: int
    last_sent_at: str | None = None
    last_reason: str = ""


class TelegramSendResponse(BaseModel):
    """Response payload for POST /api/telegram/send-now."""

    sent: bool
    reason: str
    active_listeners: int
    recipients: int
    message: str = ""
