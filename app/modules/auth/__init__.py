"""Public entry point for the auth module."""

from __future__ import annotations

from .dependencies import AuthServiceDep, require_admin, require_same_origin
from .repository import (
    FileSystemArchivePathValidator,
    ListenerNameRepository,
    RememberTokenRepository,
    YamlStationIdsProvider,
)
from .router import router
from .service import ADMIN_COOKIE_NAME, AuthService, PresenceService

__all__ = [
    "ADMIN_COOKIE_NAME",
    "AuthService",
    "AuthServiceDep",
    "FileSystemArchivePathValidator",
    "ListenerNameRepository",
    "PresenceService",
    "RememberTokenRepository",
    "YamlStationIdsProvider",
    "require_admin",
    "require_same_origin",
    "router",
]
