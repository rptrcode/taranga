"""Pure domain service for formatting and sending active-user Telegram updates."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import threading
from typing import Any, Callable
from zoneinfo import ZoneInfo

from .interfaces import (
    PresenceSnapshotProtocol,
    TelegramConfigProviderProtocol,
    TelegramTransportProtocol,
)
from .models import TelegramSendResult, TelegramStatus
from .ops_alerts import (
    build_daily_digest,
    check_colab_cu,
    check_disk_space,
    check_live_streams,
    check_pending_wavs,
    check_stale_stations,
    is_past_hhmm,
    is_within_quiet_hours,
    probe_stream_url,
)

_LOG = logging.getLogger(__name__)
_IST_TZ = ZoneInfo("Asia/Kolkata")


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
        archive_dir: Path | None = None,
        pending_wavs_dir: Path | None = None,
        stations_manifest_provider: Callable[[], list[dict[str, Any]]] | None = None,
        colab_usage_provider: Callable[[], dict[str, Any] | None] | None = None,
        stream_probe_fn: Callable[[str, float], tuple[bool, str]] = probe_stream_url,
    ) -> None:
        self._presence = presence_provider
        self._config_provider = config_provider
        self._transport = transport
        self._explicit_token = bot_token
        self._explicit_chat_ids = chat_ids
        self._now = now_provider
        self._archive_dir = archive_dir
        self._pending_wavs_dir = pending_wavs_dir
        self._stations_manifest_provider = stations_manifest_provider
        self._colab_usage_provider = colab_usage_provider
        self._stream_probe_fn = stream_probe_fn
        self._lock = threading.Lock()
        self._last_digest: str | None = None
        self._last_sent_at: str | None = None
        self._last_sent_ts: float | None = None
        self._last_reason: str = "never_sent"
        self._alert_last_sent_ts: dict[str, float] = {}
        self._active_alert_keys: set[str] = set()
        self._last_daily_digest_date: str = ""

    def set_ops_providers(
        self,
        *,
        archive_dir: Path | None = None,
        pending_wavs_dir: Path | None = None,
        stations_manifest_provider: Callable[[], list[dict[str, Any]]] | None = None,
        colab_usage_provider: Callable[[], dict[str, Any] | None] | None = None,
    ) -> None:
        """Attach runtime ops providers after app wiring."""
        if archive_dir is not None:
            self._archive_dir = archive_dir
        if pending_wavs_dir is not None:
            self._pending_wavs_dir = pending_wavs_dir
        if stations_manifest_provider is not None:
            self._stations_manifest_provider = stations_manifest_provider
        if colab_usage_provider is not None:
            self._colab_usage_provider = colab_usage_provider

    def get_ops_check_interval_seconds(self) -> int:
        return self._config_provider.load_settings().ops_alerts.check_interval_seconds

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

    def get_next_send_delay_seconds(self) -> float:
        """Return seconds until the next active-listener update is due (clamped >= 1.0)."""
        interval = float(self._config_provider.load_settings().interval_seconds)
        now_ts = self._now().timestamp()
        with self._lock:
            last_ts = self._last_sent_ts
        if last_ts is None:
            return max(1.0, interval)
        elapsed = now_ts - last_ts
        if elapsed < 0 or elapsed >= interval:
            return max(1.0, interval)
        return max(1.0, interval - elapsed)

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

        now_dt = self._now()
        now_ts = now_dt.timestamp()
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
            if (
                not force
                and self._last_sent_ts is not None
                and (now_ts - self._last_sent_ts) < cfg.interval_seconds
            ):
                self._last_reason = "interval_suppressed"
                return TelegramSendResult(
                    sent=False,
                    reason="interval_suppressed",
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
            self._last_sent_at = now_dt.isoformat()
            self._last_sent_ts = now_ts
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

    def _deliver_text(self, text: str, *, disable_notification: bool = False) -> tuple[bool, int, str]:
        cfg = self._config_provider.load_settings()
        token, chats = self._resolve_credentials()
        if not token or not chats:
            return False, 0, "not_configured"
        sent_count = 0
        for chat_id in chats:
            try:
                self._transport.send_message(
                    bot_token=token,
                    chat_id=chat_id,
                    text=text,
                    api_base_url=cfg.api_base_url,
                    timeout_seconds=cfg.request_timeout_seconds,
                    disable_notification=disable_notification,
                )
                sent_count += 1
            except Exception as exc:  # noqa: BLE001
                _LOG.warning("Failed to deliver Telegram alert to chat %s: %s", chat_id, exc)
        if sent_count == 0:
            return False, 0, "delivery_failed"
        return True, sent_count, "sent"

    def send_ops_alert(
        self,
        alert_key: str,
        text: str,
        *,
        critical: bool = False,
        silent: bool = False,
        force: bool = False,
    ) -> dict[str, Any]:
        """Deliver an ops alert respecting enabled flag, cooldown, and quiet hours."""
        cfg = self._config_provider.load_settings()
        ops = cfg.ops_alerts
        if not force and (not cfg.enabled or not ops.enabled):
            return {"sent": False, "reason": "disabled", "recipients": 0, "message": text}

        now_dt = self._now()
        now_ts = now_dt.timestamp()
        now_ist = now_dt.astimezone(_IST_TZ)

        in_quiet = is_within_quiet_hours(ops.quiet_hours_ist, now_ist)
        if not force and in_quiet and not critical and ops.quiet_hours_mode == "defer":
            return {"sent": False, "reason": "quiet_hours_deferred", "recipients": 0, "message": text}

        effective_silent = bool(silent or (in_quiet and not critical and ops.quiet_hours_mode == "silent"))

        with self._lock:
            last_ts = self._alert_last_sent_ts.get(alert_key, 0.0)
            if not force and last_ts > 0 and (now_ts - last_ts) < ops.cooldown_seconds:
                return {"sent": False, "reason": "cooldown_suppressed", "recipients": 0, "message": text}

        ok, recipients, reason = self._deliver_text(text, disable_notification=effective_silent)
        if ok:
            with self._lock:
                self._alert_last_sent_ts[alert_key] = now_ts
        return {"sent": ok, "reason": reason, "recipients": recipients, "silent": effective_silent, "message": text}

    def notify_sync_job_failed(
        self,
        *,
        job_id: int,
        title: str,
        exit_code: int | None,
        summary_text: str | None = None,
    ) -> dict[str, Any]:
        """Immediately alert Telegram when a background sync job fails."""
        ops = self._config_provider.load_settings().ops_alerts
        if not ops.alert_on_failed_sync_job:
            return {"sent": False, "reason": "disabled", "recipients": 0}
        tail = (summary_text or "").strip()
        if len(tail) > 500:
            tail = "…\n" + tail[-500:]
        lines = [f"🚨 Taranga Sync Job #{job_id} Failed (exit {exit_code})", f"Job: {title}"]
        if tail:
            lines.append(tail)
        return self.send_ops_alert(f"sync_job_failed:{job_id}", "\n".join(lines), critical=True, force=False)

    def notify_corrupt_audio_spike(
        self,
        *,
        bad_count: int,
        action: str,
        sample_files: list[str] | None = None,
    ) -> dict[str, Any]:
        """Alert Telegram when #44 archive cleanup removes >= threshold bad files in one run."""
        ops = self._config_provider.load_settings().ops_alerts
        if ops.corrupt_audio_spike_threshold <= 0 or bad_count < ops.corrupt_audio_spike_threshold:
            return {"sent": False, "reason": "below_threshold", "recipients": 0}
        samples = ", ".join((sample_files or [])[:5])
        msg = f"⚠️ Taranga Audio Quality Spike: {bad_count} corrupt/silent file(s) ({action})"
        if samples:
            msg += f"\nExamples: {samples}"
        return self.send_ops_alert("corrupt_audio_spike", msg, critical=False)

    def notify_service_startup(self) -> dict[str, Any]:
        """Send a brief silent notice when `taranga.service` starts or restarts."""
        ops = self._config_provider.load_settings().ops_alerts
        if not ops.alert_on_service_startup:
            return {"sent": False, "reason": "disabled", "recipients": 0}
        now_ist = self._now().astimezone(_IST_TZ).strftime("%d %b %H:%M IST")
        return self.send_ops_alert(
            "service_startup",
            f"🔄 Taranga service started ({now_ist})",
            critical=False,
            silent=True,
            force=True,
        )

    def send_daily_digest(self, *, force: bool = False) -> dict[str, Any]:
        """Send the 1x/day silent morning health digest."""
        cfg = self._config_provider.load_settings()
        ops = cfg.ops_alerts
        if not force and (not cfg.enabled or not ops.enabled or not ops.daily_digest_enabled):
            return {"sent": False, "reason": "disabled", "recipients": 0}

        now_ist = self._now().astimezone(_IST_TZ)
        today_str = now_ist.strftime("%Y-%m-%d")
        with self._lock:
            already_sent = self._last_daily_digest_date == today_str
        if not force and (already_sent or not is_past_hhmm(ops.daily_digest_time_ist, now_ist)):
            return {"sent": False, "reason": "not_due", "recipients": 0}

        active_count, _, _ = self.build_report()
        colab_usage = self._colab_usage_provider() if self._colab_usage_provider else None
        text = build_daily_digest(
            archive_dir=self._archive_dir or Path("fm_archive"),
            pending_wavs_dir=self._pending_wavs_dir or Path("web/pending_wavs"),
            colab_usage=colab_usage,
            active_listeners=active_count,
            now_ist=now_ist,
        )
        ok, recipients, reason = self._deliver_text(text, disable_notification=True)
        if ok:
            with self._lock:
                self._last_daily_digest_date = today_str
        return {"sent": ok, "reason": reason, "recipients": recipients, "silent": True, "message": text}

    def run_ops_check(
        self,
        *,
        force: bool = False,
        include_live_streams: bool = True,
    ) -> dict[str, Any]:
        """Run all periodic ops health checks, batch active findings into 1 message, and send recovery notices."""
        cfg = self._config_provider.load_settings()
        ops = cfg.ops_alerts
        now_dt = self._now()
        now_ts = now_dt.timestamp()
        now_ist = now_dt.astimezone(_IST_TZ)

        findings: list[dict[str, Any]] = []
        if self._archive_dir is not None:
            disk = check_disk_space(
                self._archive_dir,
                min_free_gb=ops.min_disk_free_gb,
                max_used_pct=ops.max_disk_used_pct,
            )
            if disk:
                findings.append(disk)

        manifest = self._stations_manifest_provider() if self._stations_manifest_provider else []
        station_ids = [str(st["id"]) for st in manifest if isinstance(st, dict) and st.get("id")]

        if self._archive_dir is not None and station_ids:
            stale = check_stale_stations(
                self._archive_dir,
                station_ids=station_ids,
                stale_hours=ops.stale_station_hours,
                ignored_stations=ops.ignored_stations,
                now_ts=now_ts,
            )
            if stale:
                findings.append(stale)

        if self._pending_wavs_dir is not None:
            wavs = check_pending_wavs(self._pending_wavs_dir, max_pending_wavs=ops.max_pending_wavs)
            if wavs:
                findings.append(wavs)

        if self._colab_usage_provider is not None and ops.min_colab_cu > 0:
            try:
                colab_data = self._colab_usage_provider()
            except Exception:  # noqa: BLE001
                colab_data = None
            colab_finding = check_colab_cu(colab_data, min_colab_cu=ops.min_colab_cu)
            if colab_finding:
                findings.append(colab_finding)

        if include_live_streams and ops.check_live_streams and manifest:
            streams = check_live_streams(
                manifest,
                timeout_seconds=ops.live_stream_timeout_seconds,
                probe_fn=self._stream_probe_fn,
            )
            if streams:
                findings.append(streams)

        current_keys = {f["key"] for f in findings}
        with self._lock:
            recovered_keys = sorted(self._active_alert_keys - current_keys)
            # Only alert on keys that are new OR past cooldown (unless forced)
            due_findings = [
                f
                for f in findings
                if force
                or f["key"] not in self._active_alert_keys
                or (now_ts - self._alert_last_sent_ts.get(f["key"], 0.0)) >= ops.cooldown_seconds
            ]

        alert_result: dict[str, Any] = {"sent": False, "reason": "all_ok", "recipients": 0}
        if due_findings:
            is_critical = any(f.get("severity") == "critical" for f in due_findings)
            header = f"⚠️ Taranga Ops Alert ({now_ist.strftime('%d %b %H:%M IST')}):"
            body = "\n".join(f"- {f['summary']}" for f in due_findings)
            alert_result = self.send_ops_alert(
                "ops_batch",
                f"{header}\n{body}",
                critical=is_critical,
                force=force,
            )
            if alert_result.get("sent"):
                with self._lock:
                    for f in due_findings:
                        self._alert_last_sent_ts[f["key"]] = now_ts
                    self._active_alert_keys |= {f["key"] for f in due_findings}

        recovery_result: dict[str, Any] | None = None
        if recovered_keys:
            with self._lock:
                self._active_alert_keys -= set(recovered_keys)
            if ops.send_recovery_notices and cfg.enabled and ops.enabled:
                ok, rec_count, rec_reason = self._deliver_text(
                    f"✅ Taranga Ops Recovered: {', '.join(recovered_keys)}",
                    disable_notification=True,
                )
                recovery_result = {"sent": ok, "reason": rec_reason, "recipients": rec_count, "keys": recovered_keys}

        digest_result = self.send_daily_digest(force=False)

        return {
            "findings": findings,
            "finding_count": len(findings),
            "alert": alert_result,
            "recovery": recovery_result,
            "daily_digest": digest_result,
        }
