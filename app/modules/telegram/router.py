"""Thin FastAPI router for admin Telegram reporter inspection and on-demand sends."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from app.modules.auth import require_admin, require_same_origin

from .dependencies import TelegramServiceDep
from .schemas import TelegramSendResponse, TelegramStatusResponse

router = APIRouter(prefix="/api/telegram", tags=["telegram"])


@router.get("/status", response_model=TelegramStatusResponse)
def get_telegram_status(
    service: TelegramServiceDep,
    _: None = Depends(require_admin),
) -> TelegramStatusResponse:
    """Return non-secret Telegram reporter configuration and delivery status."""
    status = service.get_status()
    return TelegramStatusResponse(
        enabled=status.enabled,
        configured=status.configured,
        interval_seconds=status.interval_seconds,
        suppress_when_idle=status.suppress_when_idle,
        deduplicate_unchanged=status.deduplicate_unchanged,
        chat_count=status.chat_count,
        last_sent_at=status.last_sent_at,
        last_reason=status.last_reason,
    )


@router.post("/send-now", response_model=TelegramSendResponse)
def send_telegram_update_now(
    service: TelegramServiceDep,
    _: None = Depends(require_admin),
    __: None = Depends(require_same_origin),
) -> TelegramSendResponse:
    """Trigger an immediate active-user listening update to configured Telegram chats."""
    result = service.send_update(force=True)
    return TelegramSendResponse(
        sent=result.sent,
        reason=result.reason,
        active_listeners=result.active_listeners,
        recipients=result.recipients,
        message=result.message,
    )


@router.post("/ops-check")
def run_telegram_ops_check(
    service: TelegramServiceDep,
    force: bool = Query(default=False),
    check_streams: bool = Query(default=True),
    _: None = Depends(require_admin),
    __: None = Depends(require_same_origin),
) -> JSONResponse:
    """Run proactive ops health checks (disk, stale stations, pending WAVs, Colab CU, live streams)."""
    result = service.run_ops_check(force=force, include_live_streams=check_streams)
    return JSONResponse(content={"ok": True, **result})


@router.post("/daily-digest")
def send_telegram_daily_digest(
    service: TelegramServiceDep,
    force: bool = Query(default=True),
    _: None = Depends(require_admin),
    __: None = Depends(require_same_origin),
) -> JSONResponse:
    """Send the silent daily health digest immediately to configured Telegram chats."""
    result = service.send_daily_digest(force=force)
    return JSONResponse(content={"ok": True, **result})
