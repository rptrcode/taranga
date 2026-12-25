"""FastAPI dependency wiring for the tags module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.modules.auth import ADMIN_COOKIE_NAME

from .service import TagsService


def get_tags_service(request: Request) -> TagsService:
    """Return the application-scoped TagsService instance."""
    return request.app.state.tags_service


def get_is_admin(request: Request) -> bool:
    """Determine whether the current request holds a valid admin session cookie."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    return request.app.state.auth_service.is_authenticated(token)


TagsServiceDep = Annotated[TagsService, Depends(get_tags_service)]
IsAdminDep = Annotated[bool, Depends(get_is_admin)]
