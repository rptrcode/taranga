"""YAML config provider and httpx Telegram Bot API transport."""

from __future__ import annotations

import logging
from pathlib import Path
import threading

import httpx

from app.core.config import load_yaml_mapping

from .models import (
    DEFAULT_API_BASE_URL,
    DEFAULT_INTERVAL_SECONDS,
    DEFAULT_TIMEOUT_SECONDS,
    MIN_INTERVAL_SECONDS,
    TelegramSettings,
)

_LOG = logging.getLogger(__name__)


class YamlTelegramConfigProvider:
    """Reads non-secret Telegram reporter settings from config/telegram.yaml with mtime caching."""

    def __init__(self, config_path: Path) -> None:
        self._path = Path(config_path)
        self._lock = threading.Lock()
        self._cached_sig: tuple[int, int] | None = None
        self._cached_settings: TelegramSettings = TelegramSettings()

    def load_settings(self) -> TelegramSettings:
        """Return live TelegramSettings (safe defaults when file is absent)."""
        sig: tuple[int, int] | None = None
        if self._path.is_file():
            try:
                st = self._path.stat()
                sig = (st.st_mtime_ns, st.st_size)
            except OSError as exc:
                _LOG.warning("Unable to stat %s: %s", self._path, exc)

        with self._lock:
            if sig is not None and self._cached_sig == sig:
                return self._cached_settings

        raw = load_yaml_mapping(self._path) if sig is not None else {}
        interval = raw.get("interval_seconds", DEFAULT_INTERVAL_SECONDS)
        try:
            interval_int = max(MIN_INTERVAL_SECONDS, int(interval))
        except (TypeError, ValueError):
            interval_int = DEFAULT_INTERVAL_SECONDS

        timeout = raw.get("request_timeout_seconds", DEFAULT_TIMEOUT_SECONDS)
        try:
            timeout_float = max(1.0, float(timeout))
        except (TypeError, ValueError):
            timeout_float = DEFAULT_TIMEOUT_SECONDS

        settings = TelegramSettings(
            enabled=bool(raw.get("enabled", True)),
            interval_seconds=interval_int,
            suppress_when_idle=bool(raw.get("suppress_when_idle", True)),
            deduplicate_unchanged=bool(raw.get("deduplicate_unchanged", True)),
            api_base_url=str(raw.get("api_base_url") or DEFAULT_API_BASE_URL).rstrip("/"),
            request_timeout_seconds=timeout_float,
        )
        with self._lock:
            self._cached_sig = sig
            self._cached_settings = settings
        return settings


class HttpxTelegramTransport:
    """Sends messages to the Telegram Bot API over HTTPS using httpx."""

    def send_message(
        self,
        *,
        bot_token: str,
        chat_id: str,
        text: str,
        api_base_url: str,
        timeout_seconds: float,
    ) -> None:
        url = f"{api_base_url.rstrip('/')}/bot{bot_token}/sendMessage"
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": text,
                    "disable_web_page_preview": True,
                },
            )
            response.raise_for_status()
