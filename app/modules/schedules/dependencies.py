"""FastAPI dependency wiring for the schedules module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from .service import SchedulesService


def get_schedules_service(request: Request) -> SchedulesService:
    """Return the application-scoped SchedulesService instance."""
    return request.app.state.schedules_service


SchedulesServiceDep = Annotated[SchedulesService, Depends(get_schedules_service)]
