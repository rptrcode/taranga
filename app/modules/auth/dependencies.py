"""FastAPI dependency wiring and request guards for the auth module."""

from __future__ import annotations

from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, Request, Response

from app.core.exceptions import ForbiddenError, UnauthorizedError

from .service import ADMIN_COOKIE_NAME, AuthService, PresenceService


def get_auth_service(request: Request) -> AuthService:
    """Return the application-scoped AuthService instance."""
    return request.app.state.auth_service


def get_presence_service(request: Request) -> PresenceService:
    """Return the application-scoped PresenceService instance."""
    return request.app.state.presence_service


AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
PresenceServiceDep = Annotated[PresenceService, Depends(get_presence_service)]


def require_same_origin(request: Request) -> None:
    """Reject cross-origin browser requests before mutating admin or presence state."""
    origin = request.headers.get("origin")
    if (origin is not None and urlsplit(origin).netloc != request.headers.get("host")) or (
        request.headers.get("sec-fetch-site") in {"cross-site", "same-site"}
    ):
        raise ForbiddenError("Use Taranga's own site to make this change")


def require_admin(
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> None:
    """FastAPI dependency guarding admin-only endpoints."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not auth_service.is_authenticated(token):
        raise UnauthorizedError("Admin sign-in required")
    response.headers["Cache-Control"] = "no-store"
    if request.method not in {"GET", "HEAD"}:
        require_same_origin(request)
