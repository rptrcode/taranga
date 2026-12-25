"""FastAPI dependency wiring for the regular_programs module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from app.modules.auth import ADMIN_COOKIE_NAME
from app.modules.settings import parse_tag_preference

from .service import RegularProgramsService


def get_regular_programs_service(request: Request) -> RegularProgramsService:
    """Return the application-scoped RegularProgramsService instance."""
    return request.app.state.regular_programs_service


def get_viewer_hidden_tags(request: Request) -> set[str]:
    """Return lowercased hidden tags for guests, or empty set for signed-in admins."""
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if request.app.state.auth_service.is_authenticated(token):
        return set()
    settings_service = getattr(request.app.state, "settings_service", None)
    if settings_service is None:
        return set()
    settings = settings_service.get_settings(is_admin=True)
    return {t.strip().lower() for t in parse_tag_preference(settings.get("hidden_tags", "[]")) if t.strip()}


RegularProgramsServiceDep = Annotated[
    RegularProgramsService, Depends(get_regular_programs_service)
]
ViewerHiddenTagsDep = Annotated[set[str], Depends(get_viewer_hidden_tags)]
