"""Thin FastAPI router for program catalogs, schedule JSONs, and admin bulletin transcripts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app.modules.auth import require_admin

from .dependencies import SchedulesServiceDep
from .models import TRANSCRIPT_SOURCE_PATTERN, TRANSCRIPT_STATION_PATTERN
from .rss_feed import build_station_rss_xml
from .schemas import (
    OnNowResponse,
    ProgramCatalogResponse,
    ScheduleSearchHitResponse,
    ScheduleSearchResponse,
    TranscriptBulletinResponse,
    TranscriptListResponse,
    TranscriptTextResponse,
)

router = APIRouter()


@router.get("/api/program-catalog", tags=["system"], response_model=ProgramCatalogResponse)
def get_program_catalog(schedules_service: SchedulesServiceDep) -> ProgramCatalogResponse:
    """Return canonical recurring show headings from config/stations.yaml and config/program_headings.yaml."""
    catalog = schedules_service.get_program_catalog()
    return ProgramCatalogResponse(**catalog.to_dict())


@router.get(
    "/api/schedule-transcripts",
    tags=["schedule"],
    dependencies=[Depends(require_admin)],
    response_model=TranscriptListResponse,
)
def list_schedule_transcripts(
    schedules_service: SchedulesServiceDep,
    station_id: str | None = Query(default=None, pattern=TRANSCRIPT_STATION_PATTERN, max_length=128),
) -> TranscriptListResponse:
    """List bulletin dates, names, and readable variants, optionally for one station."""
    bulletins = schedules_service.list_transcripts(station_id=station_id)
    return TranscriptListResponse(
        transcripts=[TranscriptBulletinResponse(**item.to_dict()) for item in bulletins]
    )


@router.get(
    "/api/clean-kannada-schedule",
    include_in_schema=False,
    dependencies=[Depends(require_admin)],
    response_model=TranscriptTextResponse,
)
@router.get(
    "/api/schedule-transcript",
    tags=["schedule"],
    dependencies=[Depends(require_admin)],
    response_model=TranscriptTextResponse,
)
def get_schedule_transcript(
    schedules_service: SchedulesServiceDep,
    station_id: str = Query(pattern=TRANSCRIPT_STATION_PATTERN, max_length=128),
    source: str = Query(pattern=TRANSCRIPT_SOURCE_PATTERN, max_length=255),
) -> TranscriptTextResponse:
    """Read a cleaned Kannada, English, or raw Vaani Medium transcript by filename."""
    text = schedules_service.get_transcript_text(station_id=station_id, source=source)
    return TranscriptTextResponse(text=text)


@router.get("/api/schedules/search", tags=["schedule"], response_model=ScheduleSearchResponse)
def search_schedules(
    schedules_service: SchedulesServiceDep,
    q: str = Query(min_length=1, max_length=120),
    station_id: str | None = Query(default=None, pattern=TRANSCRIPT_STATION_PATTERN, max_length=128),
    recorded_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
) -> ScheduleSearchResponse:
    """Search Kannada, English, and romanized program titles across dates and stations."""
    hits = schedules_service.search_schedules(
        q,
        station_id=station_id,
        recorded_only=recorded_only,
        limit=limit,
    )
    return ScheduleSearchResponse(
        query=q.strip(),
        total=len(hits),
        results=[ScheduleSearchHitResponse(**item) for item in hits],
    )


@router.get("/api/schedules/on-now", tags=["schedule"], response_model=OnNowResponse)
def get_schedules_on_now(
    schedules_service: SchedulesServiceDep,
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    time: str | None = Query(default=None, pattern=r"^\d{1,2}:\d{2}$"),
) -> OnNowResponse:
    """Return currently airing and next upcoming programs across all configured stations (IST)."""
    data = schedules_service.get_on_now(date_str=date, time_str=time)
    return OnNowResponse(**data)


@router.get("/data/{filename}", tags=["schedule"], response_model=None)
def get_schedule_data_file(
    filename: str,
    schedules_service: SchedulesServiceDep,
) -> FileResponse | JSONResponse:
    """Serve stations.json live from config/stations.yaml, or generated <station_id>.json."""
    if filename == "stations.json":
        stations = schedules_service.get_stations_manifest()
        if stations:
            return JSONResponse(
                content={"stations": stations},
                headers={"Cache-Control": "no-store"},
            )
    payload = schedules_service.load_normalized_schedule_json(filename)
    return JSONResponse(
        content=payload,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/feeds/index.json", tags=["schedule"])
def list_podcast_feeds(
    request: Request,
    schedules_service: SchedulesServiceDep,
) -> JSONResponse:
    """List available per-station RSS/podcast feed URLs."""
    base = str(request.base_url).rstrip("/")
    stations = schedules_service.get_stations_manifest()
    feeds = [
        {
            "station_id": st["id"],
            "name": st.get("name", st["id"]),
            "name_kn": st.get("name_kn", st["id"]),
            "rss_kn": f"{base}/feeds/{st['id']}.xml?lang=kn",
            "rss_en": f"{base}/feeds/{st['id']}.xml?lang=en",
        }
        for st in stations
    ]
    return JSONResponse(content={"feeds": feeds}, headers={"Cache-Control": "no-store"})


@router.get("/feeds/{station_id}.xml", tags=["schedule"])
def get_station_rss_feed(
    station_id: str,
    request: Request,
    schedules_service: SchedulesServiceDep,
    lang: str = Query(default="kn", pattern="^(kn|en)$"),
    limit: int = Query(default=50, ge=1, le=200),
    tag: str | None = Query(default=None, max_length=120),
) -> Response:
    """Serve an RSS 2.0 podcast feed of recorded episodes for a station (optionally filtered by program/tag)."""
    payload = schedules_service.load_normalized_schedule_json(f"{station_id}.json")
    xml_body = build_station_rss_xml(
        payload,
        base_url=str(request.base_url),
        lang=lang,
        limit=limit,
        tag=tag,
    )
    return Response(
        content=xml_body,
        media_type="application/rss+xml; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )
