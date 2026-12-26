"""Domain models for the Telegram active-user listening reporter."""

from __future__ import annotations

from dataclasses import dataclass, field

MIN_INTERVAL_SECONDS = 30
DEFAULT_INTERVAL_SECONDS = 600
DEFAULT_API_BASE_URL = "https://api.telegram.org"
DEFAULT_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class OpsAlertsSettings:
    """Non-secret proactive ops alert settings loaded from config/telegram.yaml (`ops_alerts`)."""

    enabled: bool = True
    check_interval_seconds: int = 1800
    cooldown_seconds: int = 21600
    quiet_hours_ist: str = "23:00-07:00"
    quiet_hours_mode: str = "silent"  # "silent" | "defer"
    send_recovery_notices: bool = True
    alert_on_failed_sync_job: bool = True
    alert_on_service_startup: bool = True
    min_disk_free_gb: float = 5.0
    max_disk_used_pct: float = 90.0
    stale_station_hours: float = 24.0
    ignored_stations: tuple[str, ...] = ("FM_Amrutvarshini",)
    min_colab_cu: float = 10.0
    max_pending_wavs: int = 25
    corrupt_audio_spike_threshold: int = 5
    check_live_streams: bool = True
    live_stream_timeout_seconds: float = 8.0
    daily_digest_enabled: bool = True
    daily_digest_time_ist: str = "08:00"


@dataclass(frozen=True)
class TelegramSettings:
    """Non-secret runtime settings loaded from config/telegram.yaml."""

    enabled: bool = True
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS
    suppress_when_idle: bool = True
    deduplicate_unchanged: bool = True
    api_base_url: str = DEFAULT_API_BASE_URL
    request_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ops_alerts: OpsAlertsSettings = field(default_factory=OpsAlertsSettings)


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
