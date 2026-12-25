"""Pure domain service for formatting and sending active-user Telegram updates."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
import threading
from typing import Callable

from .interfaces import (
    PresenceSnapshotProtocol,
    TelegramConfigProviderProtocol,
    TelegramTransportProtocol,
)
from .models import TelegramSendResult, TelegramStatus

_LOG = logging.getLogger(__name__)


def parse_chat_ids(raw: str | None) -> tuple[str, ...]:
    """Parse comma-separated Telegram chat IDs from environment variable."""
    if not raw:
        return ()
    return tuple(item.strip() for item in str(raw).split(",") if item.strip())


class TelegramReporterService:
    """Formats active-listener snapshots and dispatches periodic updates to Telegram."""

    def __init__(
        self,
        presence_provider: PresenceSnapshotProtocol,
        config_provider: TelegramConfigProviderProtocol,
        transport: TelegramTransportProtocol,
        *,
        bot_token: str | None = None,
        chat_ids: tuple[str, ...] | None = None,
        now_provider: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._presence = presence_provider
        self._config_provider = config_provider
        self._transport = transport
        self._explicit_token = bot_token
        self._explicit_chat_ids = chat_ids
        self._now = now_provider
        self._lock = threading.Lock()
        self._last_digest: str | None = None
        self._last_sent_at: str | None = None
        self._last_reason: str = "never_sent"

    def _resolve_credentials(self) -> tuple[str, tuple[str, ...]]:
        token = (
            self._explicit_token
            if self._explicit_token is not None
            else os.environ.get("TARANGA_TELEGRAM_BOT_TOKEN", "").strip()
        )
        chats = (
            self._explicit_chat_ids
            if self._explicit_chat_ids is not None
            else parse_chat_ids(os.environ.get("TARANGA_TELEGRAM_CHAT_IDS", ""))
        )
        return token, chats

    def get_interval_seconds(self) -> int:
        """Return the current configured reporting interval in seconds."""
        return self._config_provider.load_settings().interval_seconds

    def get_status(self) -> TelegramStatus:
        """Return safe non-secret operational status for admin inspection."""
        cfg = self._config_provider.load_settings()
        token, chats = self._resolve_credentials()
        with self._lock:
            last_sent_at = self._last_sent_at
            last_reason = self._last_reason
        return TelegramStatus(
            enabled=cfg.enabled,
            configured=bool(token and chats),
            interval_seconds=cfg.interval_seconds,
            suppress_when_idle=cfg.suppress_when_idle,
            deduplicate_unchanged=cfg.deduplicate_unchanged,
            chat_count=len(chats),
            last_sent_at=last_sent_at,
            last_reason=last_reason,
        )

    def build_report(self) -> tuple[int, str, str]:
        """Build `(active_listeners, message_text, digest)` from current presence snapshot."""
        snapshot = self._presence.get_now_playing()
        profiles = list(getattr(snapshot, "profiles", ()) or ())
        recordings = list(getattr(snapshot, "recordings", ()) or ())

        names_by_browser: dict[str, str] = {}
        playing_browsers: set[str] = set()
        for prof in profiles:
            bid = str(getattr(prof, "browser_id", "") or "")
            uname = str(getattr(prof, "username", "") or "").strip()
            name = str(getattr(prof, "display_name", "") or "").strip()
            names_by_browser[bid] = name or uname or f"Listener {bid[:6]}"
            if getattr(prof, "playing", False):
                playing_browsers.add(bid)

        recs_by_browser: dict[str, list[str]] = {}
        for rec in recordings:
            rec_path = str(getattr(rec, "recording_path", "") or getattr(rec, "filename", ""))
            for bid in getattr(rec, "browser_ids", ()) or ():
                recs_by_browser.setdefault(str(bid), []).append(rec_path)

        active_browsers = sorted(playing_browsers | set(recs_by_browser.keys()))
        if not active_browsers:
            return 0, "Taranga: No active listeners right now.", "idle"

        lines = [f"Taranga Active Listeners ({len(active_browsers)}):"]
        digest_parts: list[str] = []
        for bid in active_browsers:
            label = names_by_browser.get(bid, f"Listener {bid[:6]}")
            files = sorted(recs_by_browser.get(bid, []))
            activity = ", ".join(files) if files else "Live Radio"
            lines.append(f"- {label}: {activity}")
            digest_parts.append(f"{bid}|{label}|{activity}")

        return len(active_browsers), "\n".join(lines), "\n".join(digest_parts)

    def send_update(self, *, force: bool = False) -> TelegramSendResult:
        """Evaluate current listeners and send a Telegram update if policy allows."""
        cfg = self._config_provider.load_settings()
        token, chats = self._resolve_credentials()

        if not force and not cfg.enabled:
            return self._record(False, "disabled", 0, 0)
        if not token or not chats:
            return self._record(False, "not_configured", 0, 0)

        active_count, message, digest = self.build_report()
        if not force and cfg.suppress_when_idle and active_count == 0:
            return self._record(False, "idle_suppressed", 0, 0, message=message)

        with self._lock:
            if not force and cfg.deduplicate_unchanged and digest == self._last_digest:
                self._last_reason = "unchanged_suppressed"
                return TelegramSendResult(
                    sent=False,
                    reason="unchanged_suppressed",
                    active_listeners=active_count,
                    recipients=0,
                    message=message,
                )

        sent_count = 0
        for chat_id in chats:
            try:
                self._transport.send_message(
                    bot_token=token,
                    chat_id=chat_id,
                    text=message,
                    api_base_url=cfg.api_base_url,
                    timeout_seconds=cfg.request_timeout_seconds,
                )
                sent_count += 1
            except Exception as exc:  # noqa: BLE001
                _LOG.warning("Failed to deliver Telegram update to chat %s: %s", chat_id, exc)

        if sent_count == 0:
            return self._record(False, "delivery_failed", active_count, 0, message=message)

        with self._lock:
            self._last_digest = digest
            self._last_sent_at = self._now().isoformat()
            self._last_reason = "sent"
        return TelegramSendResult(
            sent=True,
            reason="sent",
            active_listeners=active_count,
            recipients=sent_count,
            message=message,
        )

    def _record(
        self,
        sent: bool,
        reason: str,
        active_listeners: int,
        recipients: int,
        *,
        message: str = "",
    ) -> TelegramSendResult:
        with self._lock:
            self._last_reason = reason
        return TelegramSendResult(
            sent=sent,
            reason=reason,
            active_listeners=active_listeners,
            recipients=recipients,
            message=message,
        )
