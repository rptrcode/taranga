"""FastAPI dependency wiring for the settings module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.modules.auth import ADMIN_COOKIE_NAME

from .service import SettingsService


def get_settings_service(request: Request) -> SettingsService:
    """Return the application-scoped SettingsService instance."""
    return request.app.state.settings_service


def get_is_admin(request: Request) -> bool:
    """Determine whether the current request holds a valid admin session cookie."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    return request.app.state.auth_service.is_authenticated(token)


SettingsServiceDep = Annotated[SettingsService, Depends(get_settings_service)]
IsAdminDep = Annotated[bool, Depends(get_is_admin)]
