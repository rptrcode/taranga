"""Public entry point for the favorites module."""

from __future__ import annotations

from .models import FavoriteProgram, make_program_key
from .repository import FavoritesRepository, FileSystemScheduleLookup
from .router import router
from .service import FavoritesService

__all__ = [
    "FavoriteProgram",
    "FavoritesRepository",
    "FavoritesService",
    "FileSystemScheduleLookup",
    "make_program_key",
    "router",
]
