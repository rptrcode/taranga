"""Small focused Protocol interfaces for the Telegram reporter module."""

from __future__ import annotations

from typing import Any, Protocol

from .models import TelegramSettings


class PresenceSnapshotProtocol(Protocol):
    """Read-only contract over auth.PresenceService for active listener snapshots."""

    def get_now_playing(self) -> Any:
        ...


class TelegramConfigProviderProtocol(Protocol):
    """Live YAML configuration provider for non-secret Telegram reporter settings."""

    def load_settings(self) -> TelegramSettings:
        ...


class TelegramTransportProtocol(Protocol):
    """Outbound transport for delivering formatted Telegram messages."""

    def send_message(
        self,
        *,
        bot_token: str,
        chat_id: str,
        text: str,
        api_base_url: str,
        timeout_seconds: float,
        disable_notification: bool = False,
    ) -> None:
        ...
