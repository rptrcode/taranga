"""FastAPI dependency wiring for the Telegram reporter module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from .service import TelegramReporterService


def get_telegram_service(request: Request) -> TelegramReporterService:
    """Return the application-scoped TelegramReporterService instance."""
    return request.app.state.telegram_service


TelegramServiceDep = Annotated[TelegramReporterService, Depends(get_telegram_service)]
