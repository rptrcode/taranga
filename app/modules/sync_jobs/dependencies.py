"""FastAPI dependency wiring for the sync_jobs module."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request

from .service import SyncJobsService


def get_sync_jobs_service(request: Request) -> SyncJobsService:
    """Return the application-scoped SyncJobsService instance."""
    return request.app.state.sync_jobs_service


SyncJobsServiceDep = Annotated[SyncJobsService, Depends(get_sync_jobs_service)]
