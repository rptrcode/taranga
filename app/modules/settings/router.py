"""Thin FastAPI router for shared UI settings."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response

from app.modules.auth import require_admin

from .dependencies import IsAdminDep, SettingsServiceDep
from .schemas import SettingsMutationResponse, SettingsResponse, UpdateSettingsRequest

router = APIRouter()


@router.get("/api/settings", tags=["settings"], response_model=SettingsResponse)
def get_settings(
    response: Response,
    settings_service: SettingsServiceDep,
    is_admin: IsAdminDep,
) -> SettingsResponse:
    """Return persisted UI settings merged with built-in defaults and ui_settings.yaml."""
    response.headers["Cache-Control"] = "no-store"
    return SettingsResponse(settings=settings_service.get_settings(is_admin=is_admin))


@router.api_route(
    "/api/settings",
    methods=["PUT", "POST"],
    tags=["settings"],
    dependencies=[Depends(require_admin)],
    response_model=SettingsMutationResponse,
)
def update_settings(
    payload: UpdateSettingsRequest,
    settings_service: SettingsServiceDep,
) -> SettingsMutationResponse:
    """Persist one or more shared UI settings to SQLite."""
    updated = settings_service.update_settings(payload.settings)
    return SettingsMutationResponse(ok=True, settings=updated)


@router.post(
    "/api/settings/reset",
    tags=["settings"],
    dependencies=[Depends(require_admin)],
    response_model=SettingsMutationResponse,
)
def reset_settings(settings_service: SettingsServiceDep) -> SettingsMutationResponse:
    """Reset shared display settings while retaining guest tag visibility."""
    return SettingsMutationResponse(ok=True, settings=settings_service.reset_settings())
