"""Thin FastAPI router for program reminders and RFC 5545 calendar feeds."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from .dependencies import RemindersServiceDep
from .schemas import (
    ReminderCreateRequest,
    ReminderMutationResponse,
    RemindersListResponse,
    ReminderUpdateRequest,
)

router = APIRouter()


def _request_base_url(request: Request) -> str:
    return str(request.base_url).rstrip("/")


@router.get("/api/reminders", tags=["reminders"], response_model=RemindersListResponse)
def list_reminders(
    request: Request,
    reminders_service: RemindersServiceDep,
) -> RemindersListResponse:
    """List all saved program reminders with calendar feed URLs and YAML config presets."""
    return RemindersListResponse(
        **reminders_service.list_reminders(base_url=_request_base_url(request))
    )


@router.post(
    "/api/reminders",
    status_code=201,
    tags=["reminders"],
    response_model=ReminderMutationResponse,
)
def create_reminder(
    payload: ReminderCreateRequest,
    request: Request,
    reminders_service: RemindersServiceDep,
) -> ReminderMutationResponse:
    """Create a one-time or recurring program reminder."""
    result = reminders_service.create_reminder(
        station_id=payload.station_id,
        station_name=payload.station_name,
        program_kn=payload.program_kn,
        program_en=payload.program_en,
        program_rom=payload.program_rom,
        schedule_date=payload.schedule_date,
        slot_time=payload.slot_time,
        duration_minutes=payload.duration_minutes,
        repeat_type=payload.repeat_type,
        repeat_days=payload.repeat_days,
        repeat_until=payload.repeat_until,
        lead_minutes=payload.lead_minutes,
        enabled=payload.enabled,
        notes=payload.notes,
        base_url=_request_base_url(request),
    )
    return ReminderMutationResponse(**result)


@router.put(
    "/api/reminders/{reminder_id}",
    tags=["reminders"],
    response_model=ReminderMutationResponse,
)
def update_reminder(
    reminder_id: int,
    payload: ReminderUpdateRequest,
    request: Request,
    reminders_service: RemindersServiceDep,
) -> ReminderMutationResponse:
    """Update an existing program reminder (increments iCalendar SEQUENCE)."""
    result = reminders_service.update_reminder(
        reminder_id,
        updates=payload.model_dump(exclude_unset=True),
        base_url=_request_base_url(request),
    )
    return ReminderMutationResponse(**result)


@router.delete(
    "/api/reminders/{reminder_id}",
    tags=["reminders"],
    response_model=ReminderMutationResponse,
)
def delete_reminder(
    reminder_id: int,
    request: Request,
    reminders_service: RemindersServiceDep,
) -> ReminderMutationResponse:
    """Delete a program reminder."""
    result = reminders_service.delete_reminder(
        reminder_id,
        base_url=_request_base_url(request),
    )
    return ReminderMutationResponse(**result)


@router.get("/feeds/reminders.ics", tags=["reminders"])
def get_reminders_calendar_feed(
    request: Request,
    reminders_service: RemindersServiceDep,
) -> Response:
    """Serve a live subscribable RFC 5545 .ics calendar feed for native Android Calendar sync."""
    ics_text = reminders_service.build_feed_ics(base_url=_request_base_url(request))
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="taranga-reminders.ics"',
            "Cache-Control": "no-cache",
        },
    )


@router.get("/api/reminders/{reminder_id}.ics", tags=["reminders"])
def download_single_reminder_ics(
    reminder_id: int,
    request: Request,
    reminders_service: RemindersServiceDep,
) -> Response:
    """Download a single reminder as an importable .ics event for native Android Calendar."""
    ics_text, filename = reminders_service.build_single_ics(
        reminder_id,
        base_url=_request_base_url(request),
    )
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-cache",
        },
    )
