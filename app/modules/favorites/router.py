"""Thin FastAPI router for shared/legacy favorites."""

from __future__ import annotations

from fastapi import APIRouter, Body, Depends, Query

from app.modules.auth import require_admin

from .dependencies import FavoritesServiceDep
from .schemas import (
    DeleteFavoriteRequest,
    FavoriteMutationResponse,
    FavoriteProgramRequest,
    FavoritesListResponse,
)

router = APIRouter()


@router.get("/api/favorites", tags=["favorites"], response_model=FavoritesListResponse)
def list_favorites(favorites_service: FavoritesServiceDep) -> FavoritesListResponse:
    """Return the legacy shared favorites list for optional import into browser favorites."""
    return FavoritesListResponse(**favorites_service.list_favorites())


@router.post(
    "/api/favorites/toggle",
    tags=["favorites"],
    dependencies=[Depends(require_admin)],
    response_model=FavoriteMutationResponse,
)
def toggle_favorite(
    payload: FavoriteProgramRequest,
    favorites_service: FavoritesServiceDep,
) -> FavoriteMutationResponse:
    """Toggle a broadcast in/out of shared favorites and return the updated list."""
    result = favorites_service.toggle_favorite(
        station_id=payload.station_id,
        station_name=payload.station_name,
        schedule_date=payload.schedule_date,
        slot_time=payload.slot_time,
        program_kn=payload.program_kn,
        program_en=payload.program_en,
        program_rom=payload.program_rom,
        archive_files=payload.archive_files,
    )
    return FavoriteMutationResponse(**result)


@router.post(
    "/api/favorites",
    status_code=201,
    tags=["favorites"],
    dependencies=[Depends(require_admin)],
    response_model=FavoriteMutationResponse,
)
def add_favorite(
    payload: FavoriteProgramRequest,
    favorites_service: FavoritesServiceDep,
) -> FavoriteMutationResponse:
    """Save a broadcast to shared favorites and return the updated list."""
    result = favorites_service.add_favorite(
        station_id=payload.station_id,
        station_name=payload.station_name,
        schedule_date=payload.schedule_date,
        slot_time=payload.slot_time,
        program_kn=payload.program_kn,
        program_en=payload.program_en,
        program_rom=payload.program_rom,
        archive_files=payload.archive_files,
    )
    return FavoriteMutationResponse(**result)


@router.delete(
    "/api/favorites",
    tags=["favorites"],
    dependencies=[Depends(require_admin)],
    response_model=FavoriteMutationResponse,
)
def delete_favorite(
    favorites_service: FavoritesServiceDep,
    payload: DeleteFavoriteRequest | None = Body(default=None),
    station_id: str | None = Query(default=None),
    schedule_date: str | None = Query(default=None),
    slot_time: str | None = Query(default=None),
) -> FavoriteMutationResponse:
    """Remove a broadcast from shared favorites (accepting JSON body or query parameters)."""
    st_id = payload.station_id if payload is not None else (station_id or "")
    sched_date = payload.schedule_date if payload is not None else (schedule_date or "")
    s_time = payload.slot_time if payload is not None else (slot_time or "")
    result = favorites_service.remove_favorite(
        station_id=st_id,
        schedule_date=sched_date,
        slot_time=s_time,
    )
    return FavoriteMutationResponse(**result)
