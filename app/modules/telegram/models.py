"""Domain models for the Telegram active-user listening reporter."""

from __future__ import annotations

from dataclasses import dataclass

MIN_INTERVAL_SECONDS = 30
DEFAULT_INTERVAL_SECONDS = 300
DEFAULT_API_BASE_URL = "https://api.telegram.org"
DEFAULT_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class TelegramSettings:
    """Non-secret runtime settings loaded from config/telegram.yaml."""

    enabled: bool = True
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    suppress_when_idle: bool = True
    deduplicate_unchanged: bool = True
    api_base_url: str = DEFAULT_API_BASE_URL
    request_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS


@dataclass(frozen=True)
class TelegramSendResult:
    """Outcome of a single Telegram active-user listening report attempt."""

    sent: bool
    reason: str
    active_listeners: int
    recipients: int
    message: str = ""


@dataclass(frozen=True)
class TelegramStatus:
    """Operational status snapshot for the Telegram reporter (never exposes secrets)."""

    enabled: bool
    configured: bool
    interval_seconds: int
    suppress_when_idle: bool
    deduplicate_unchanged: bool
    chat_count: int
    last_sent_at: str | None
    last_reason: str
