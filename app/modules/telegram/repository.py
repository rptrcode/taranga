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
    OpsAlertsSettings,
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

        ops_raw = raw.get("ops_alerts") if isinstance(raw.get("ops_alerts"), dict) else {}
        ignored_raw = ops_raw.get("ignored_stations")
        ignored_stations = (
            tuple(str(s).strip() for s in ignored_raw if str(s).strip())
            if isinstance(ignored_raw, list)
            else ("FM_Amrutvarshini",)
        )
        qh_mode = str(ops_raw.get("quiet_hours_mode") or "silent").strip().lower()
        if qh_mode not in ("silent", "defer"):
            qh_mode = "silent"

        ops_cfg = OpsAlertsSettings(
            enabled=bool(ops_raw.get("enabled", True)),
            check_interval_seconds=max(60, _as_int(ops_raw.get("check_interval_seconds"), 1800)),
            cooldown_seconds=max(60, _as_int(ops_raw.get("cooldown_seconds"), 21600)),
            quiet_hours_ist=str(ops_raw.get("quiet_hours_ist", "23:00-07:00") or "").strip(),
            quiet_hours_mode=qh_mode,
            send_recovery_notices=bool(ops_raw.get("send_recovery_notices", True)),
            alert_on_failed_sync_job=bool(ops_raw.get("alert_on_failed_sync_job", True)),
            alert_on_service_startup=bool(ops_raw.get("alert_on_service_startup", True)),
            min_disk_free_gb=max(0.0, _as_float(ops_raw.get("min_disk_free_gb"), 5.0)),
            max_disk_used_pct=max(0.0, _as_float(ops_raw.get("max_disk_used_pct"), 90.0)),
            stale_station_hours=max(0.0, _as_float(ops_raw.get("stale_station_hours"), 24.0)),
            ignored_stations=ignored_stations,
            min_colab_cu=max(0.0, _as_float(ops_raw.get("min_colab_cu"), 10.0)),
            max_pending_wavs=max(0, _as_int(ops_raw.get("max_pending_wavs"), 25)),
            corrupt_audio_spike_threshold=max(0, _as_int(ops_raw.get("corrupt_audio_spike_threshold"), 5)),
            check_live_streams=bool(ops_raw.get("check_live_streams", True)),
            live_stream_timeout_seconds=max(2.0, _as_float(ops_raw.get("live_stream_timeout_seconds"), 8.0)),
            daily_digest_enabled=bool(ops_raw.get("daily_digest_enabled", True)),
            daily_digest_time_ist=str(ops_raw.get("daily_digest_time_ist", "08:00") or "08:00").strip(),
        )

        settings = TelegramSettings(
            enabled=bool(raw.get("enabled", True)),
            interval_seconds=interval_int,
            suppress_when_idle=bool(raw.get("suppress_when_idle", True)),
            deduplicate_unchanged=bool(raw.get("deduplicate_unchanged", True)),
            api_base_url=str(raw.get("api_base_url") or DEFAULT_API_BASE_URL).rstrip("/"),
            request_timeout_seconds=timeout_float,
            ops_alerts=ops_cfg,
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
        disable_notification: bool = False,
    ) -> None:
        url = f"{api_base_url.rstrip('/')}/bot{bot_token}/sendMessage"
        payload: dict[str, object] = {
            "chat_id": chat_id,
            "text": text,
            "disable_web_page_preview": True,
        }
        if disable_notification:
            payload["disable_notification"] = True
        with httpx.Client(timeout=timeout_seconds) as client:
            response = client.post(url, json=payload)
            response.raise_for_status()


def _as_int(raw: object, fallback: int) -> int:
    try:
        return int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return fallback


def _as_float(raw: object, fallback: float) -> float:
    try:
        return float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return fallback
