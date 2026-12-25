"""FastAPI dependency providers for the reminders module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from .service import RemindersService


def get_reminders_service(request: Request) -> RemindersService:
    """Resolve the application-scoped RemindersService."""
    return request.app.state.reminders_service


RemindersServiceDep = Annotated[RemindersService, Depends(get_reminders_service)]
