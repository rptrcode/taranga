"""Thin read-only FastAPI router for YAML-driven recurring shows."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Response

from .dependencies import RegularProgramsServiceDep, ViewerHiddenTagsDep

router = APIRouter()


@router.get("/api/regular-programs", tags=["regular_programs"])
def list_regular_programs(
    response: Response,
    service: RegularProgramsServiceDep,
    hidden_tags: ViewerHiddenTagsDep,
    station_id: str | None = Query(default=None),
) -> dict[str, Any]:
    """Return recurring shows grouped by start time from YAML configs and schedule data."""
    response.headers["Cache-Control"] = "no-store"
    return service.list_regular_programs(station_id=station_id, hidden_tags=hidden_tags)
