"""FastAPI dependency wiring for the favorites module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from .service import FavoritesService


def get_favorites_service(request: Request) -> FavoritesService:
    """Return the application-scoped FavoritesService instance."""
    return request.app.state.favorites_service


FavoritesServiceDep = Annotated[FavoritesService, Depends(get_favorites_service)]
