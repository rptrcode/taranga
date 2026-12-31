"""Thin FastAPI router for program catalogs, schedule JSONs, and admin bulletin transcripts."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app.modules.auth import require_admin

from .dependencies import SchedulesServiceDep
from .models import TRANSCRIPT_SOURCE_PATTERN, TRANSCRIPT_STATION_PATTERN
from .rss_feed import build_all_stations_rss_xml, build_station_rss_xml, build_stations_opml
from .schemas import (
    OnNowResponse,
    ProgramCatalogResponse,
    ResolveSlotResponse,
    ScheduleSearchHitResponse,
    ScheduleSearchResponse,
    TranscriptBulletinResponse,
    TranscriptListResponse,
    TranscriptReindexResponse,
    TranscriptSearchResponse,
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


@router.post(
    "/api/schedules/archive-maintenance",
    tags=["schedule"],
    dependencies=[Depends(require_admin)],
)
def run_archive_maintenance_endpoint(
    request: Request,
    schedules_service: SchedulesServiceDep,
    station_id: str | None = Query(default=None, pattern=TRANSCRIPT_STATION_PATTERN, max_length=128),
    date: str | None = Query(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    cleanup: bool = Query(default=True),
    combine: bool = Query(default=True),
    tag: bool = Query(default=True),
    dry_run: bool = Query(default=True),
    force_cleanup: bool = Query(default=False),
    force_tag: bool = Query(default=False),
    limit: int | None = Query(default=None, ge=1, le=500),
) -> JSONResponse:
    """Run archive quality cleanup (#44), 1-hour combining, and ID3/MP4 tagging (#47)."""
    from .audio_maintenance import load_audio_maintenance_config, run_archive_maintenance

    app_cfg = request.app.state.config
    cfg_dir = app_cfg.station_config_path.parent
    maint_cfg = load_audio_maintenance_config(
        cfg_dir / "audio_metadata.yaml",
        base_dir=cfg_dir.parent,
    )
    manifest = schedules_service.get_stations_manifest()
    labels = {
        str(st["id"]): str(
            (st.get("name_kn") if maint_cfg.default_language == "kn" else st.get("name"))
            or st.get("name")
            or st["id"]
        )
        for st in manifest
    }

    def _load_sched(st_id: str):
        try:
            return schedules_service.load_normalized_schedule_json(f"{st_id}.json")
        except Exception:
            return None

    res = run_archive_maintenance(
        app_cfg.archive_dir,
        cfg=maint_cfg,
        schedules_loader=_load_sched,
        station_labels=labels,
        station_id=station_id,
        date_str=date,
        do_cleanup=cleanup,
        do_combine=combine,
        do_tag=tag,
        dry_run=dry_run,
        force_cleanup=force_cleanup,
        force_tag=force_tag,
        limit=limit,
        state_path=maint_cfg.state_path,
    )
    if not dry_run and isinstance(res.get("cleanup"), dict):
        bad_count = int(res["cleanup"].get("bad_count") or 0)
        tg = getattr(request.app.state, "telegram_service", None)
        if tg is not None and bad_count > 0:
            samples = [f.get("rel_path", "") for f in (res["cleanup"].get("files") or [])[:5]]
            tg.notify_corrupt_audio_spike(
                bad_count=bad_count,
                action=str(res["cleanup"].get("action") or "delete"),
                sample_files=samples,
            )
    return JSONResponse(content={"ok": True, **res})


@router.get(
    "/api/schedules/resolve-slot",
    tags=["schedule"],
    response_model=ResolveSlotResponse,
)
def resolve_schedule_slot(
    schedules_service: SchedulesServiceDep,
    station_id: str = Query(..., min_length=1, max_length=64),
    date: str = Query(..., pattern=r"^\d{4}-\d{2}-\d{2}$"),
    time: str = Query(..., pattern=r"^\d{1,2}:\d{2}$"),
) -> ResolveSlotResponse:
    """Resolve a live bookmark (station, date, time) to schedule metadata and/or archive audio + seek offset."""
    result = schedules_service.resolve_slot(
        station_id=station_id,
        date_str=date,
        time_str=time,
    )
    return ResolveSlotResponse(**result)


@router.get(
    "/api/schedules/transcript-search",
    tags=["schedule"],
    response_model=TranscriptSearchResponse,
)
def search_schedule_transcripts(
    schedules_service: SchedulesServiceDep,
    q: str = Query(..., min_length=1, max_length=200),
    station_id: str | None = Query(default=None, max_length=64),
    lang: str = Query(default="all", pattern="^(all|kn|en)$"),
    recorded_only: bool = Query(default=False),
    limit: int = Query(default=30, ge=1, le=100),
) -> TranscriptSearchResponse:
    """Listener-facing full-text search across cleaned Kannada and English bulletin transcripts."""
    result = schedules_service.search_transcripts(
        q,
        station_id=station_id,
        lang=None if lang == "all" else lang,
        recorded_only=recorded_only,
        limit=limit,
    )
    return TranscriptSearchResponse(**result)


@router.post(
    "/api/schedules/transcript-search/reindex",
    tags=["schedule"],
    dependencies=[Depends(require_admin)],
    response_model=TranscriptReindexResponse,
)
def reindex_schedule_transcripts(
    schedules_service: SchedulesServiceDep,
) -> TranscriptReindexResponse:
    """Force an incremental SQLite FTS5 reindex of cleaned bulletin transcripts."""
    stats = schedules_service.reindex_transcripts()
    return TranscriptReindexResponse(ok=True, **stats)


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
    return JSONResponse(
        content={
            "all_rss_kn": f"{base}/feeds/all.xml?lang=kn",
            "all_rss_en": f"{base}/feeds/all.xml?lang=en",
            "opml_kn": f"{base}/feeds/all.opml?lang=kn",
            "opml_en": f"{base}/feeds/all.opml?lang=en",
            "feeds": feeds,
        },
        headers={"Cache-Control": "no-store"},
    )


@router.api_route("/feeds/all.xml", methods=["GET", "HEAD"], tags=["schedule"])
def get_all_stations_rss_feed(
    request: Request,
    schedules_service: SchedulesServiceDep,
    lang: str = Query(default="kn", pattern="^(kn|en)$"),
    limit: int = Query(default=200, ge=1, le=500),
    tag: str | None = Query(default=None, max_length=120),
) -> Response:
    """Serve a combined RSS 2.0 podcast feed across all stations (deduplicating syndicated shows)."""
    stations = schedules_service.get_stations_manifest()
    payloads: list[tuple[dict[str, Any], dict[str, Any]]] = []
    for st in stations:
        st_id = str(st.get("id") or "").strip()
        if not st_id:
            continue
        try:
            payload = schedules_service.load_normalized_schedule_json(f"{st_id}.json")
            payloads.append((st, payload))
        except Exception:
            continue
    xml_body = build_all_stations_rss_xml(
        payloads,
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


@router.api_route("/feeds/all.opml", methods=["GET", "HEAD"], tags=["schedule"])
def get_all_stations_opml(
    request: Request,
    schedules_service: SchedulesServiceDep,
    lang: str = Query(default="kn", pattern="^(kn|en)$"),
) -> Response:
    """Serve an OPML 2.0 subscription file listing all station RSS feeds for bulk podcast import."""
    stations = schedules_service.get_stations_manifest()
    opml_body = build_stations_opml(
        stations,
        base_url=str(request.base_url),
        lang=lang,
    )
    return Response(
        content=opml_body,
        media_type="text/x-opml; charset=utf-8",
        headers={
            "Cache-Control": "no-store",
            "Content-Disposition": f'attachment; filename="taranga-stations-{lang}.opml"',
        },
    )


@router.api_route("/feeds/{station_id}.xml", methods=["GET", "HEAD"], tags=["schedule"])
def get_station_rss_feed(
    station_id: str,
    request: Request,
    schedules_service: SchedulesServiceDep,
    lang: str = Query(default="kn", pattern="^(kn|en)$"),
    limit: int = Query(default=200, ge=1, le=500),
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
