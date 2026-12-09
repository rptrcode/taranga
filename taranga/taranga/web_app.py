"""FastAPI application factory for the FM schedule web UI, MP3 archive, and tag API.

Architecture notes:
- Uses an application factory (``create_app``) instead of module-level globals so
  tests and CLI invocations can inject custom ``web_dir``, ``archive_dir``, and
  ``db_path`` cleanly.
- Starlette's ``FileResponse`` natively handles HTTP ``Range`` requests (``206
  Partial Content``), ``HEAD``, ``ETag``, and ``Last-Modified`` for MP3 seeking.
- Authentication is intentionally deferred; when deploying publicly on OCI,
  add a FastAPI dependency on write routes (``POST`` / ``DELETE`` under ``/api/tags``).
"""

from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Any

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

from .tag_store import TagStore


class _SelectiveGZipMiddleware:
    """Compress JSON/HTML/API responses (>= 1 KiB) while bypassing /archive/ MP3 streams.

    This shrinks multi-month web/data/*.json payloads by ~85% over the wire without
    interfering with HTTP Range (206 Partial Content) seeking on audio files.
    """

    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and str(scope.get("path", "")).startswith("/archive/"):
            await self.app(scope, receive, send)
            return
        await self.gzip_app(scope, receive, send)


class AddTagRequest(BaseModel):
    """Payload for attaching one or more topic tags to a scheduled program."""

    station_id: str = Field(..., min_length=1)
    station_name: str = ""
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)
    tag: str = ""
    tags: list[str] | None = None
    program_kn: str = ""
    program_en: str = ""
    archive_files: list[dict[str, Any]] = Field(default_factory=list)


class DeleteTagRequest(BaseModel):
    """Payload for detaching a single topic tag from a scheduled program."""

    station_id: str = Field(..., min_length=1)
    schedule_date: str = Field(..., min_length=1)
    slot_time: str = Field(..., min_length=1)
    tag: str = Field(..., min_length=1)


class RenameTagRequest(BaseModel):
    """Payload for renaming (or merging) a tag across all attached programs."""

    old_tag: str = Field(..., min_length=1)
    new_tag: str = Field(..., min_length=1)


class UpdateSettingsRequest(BaseModel):
    """Payload for updating one or more persisted UI settings."""

    settings: dict[str, Any] = Field(default_factory=dict)


def create_app(
    web_dir: Path,
    archive_dir: Path,
    db_path: Path | None = None,
) -> FastAPI:
    """Build and return a configured FastAPI instance."""
    resolved_web_dir = Path(web_dir).resolve()
    resolved_archive_dir = Path(archive_dir).resolve()
    resolved_db_path = Path(db_path).resolve() if db_path is not None else (resolved_web_dir / "tags.db")

    store = TagStore(resolved_db_path)

    app = FastAPI(
        title="ತರಂಗ (Taranga) — FM Radio Schedule & Archive API",
        version="1.0.0",
        description="Multi-station FM schedule viewer, MP3 archive streamer, and SQLite topic tagger.",
    )
    app.add_middleware(_SelectiveGZipMiddleware, minimum_size=1024)
    # Expose store and paths on app.state for easy inspection in tests/extensions.
    app.state.tag_store = store
    app.state.web_dir = resolved_web_dir
    app.state.archive_dir = resolved_archive_dir
    app.state.db_path = resolved_db_path

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, Any]:
        """Lightweight liveness check for reverse proxies and monitors."""
        return {
            "status": "ok",
            "web_dir": str(resolved_web_dir),
            "archive_dir": str(resolved_archive_dir),
            "db_path": str(resolved_db_path),
        }

    @app.get("/api/tags", tags=["tags"])
    def list_tags() -> dict[str, Any]:
        """Return all topic tag counts and a per-program tag lookup map."""
        return store.list_tags()

    @app.get("/api/tags/programs", tags=["tags"])
    def list_tagged_programs(tag: str = Query(default="")) -> dict[str, Any]:
        """Return all programs matching a topic tag (or all tagged programs if omitted)."""
        return store.list_tagged_programs(tag_filter=tag)

    @app.post("/api/tags", status_code=201, tags=["tags"])
    def add_tags(payload: AddTagRequest) -> dict[str, Any]:
        """Attach one or more tags (comma-separated string or list) to a program."""
        raw_tags: list[str] | str = payload.tags if payload.tags is not None else payload.tag
        try:
            return store.add_tags(
                station_id=payload.station_id,
                station_name=payload.station_name,
                schedule_date=payload.schedule_date,
                slot_time=payload.slot_time,
                raw_tags=raw_tags,
                program_kn=payload.program_kn,
                program_en=payload.program_en,
                archive_files=payload.archive_files,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.delete("/api/tags", tags=["tags"])
    def delete_tag(
        payload: DeleteTagRequest | None = Body(default=None),
        station_id: str | None = Query(default=None),
        schedule_date: str | None = Query(default=None),
        slot_time: str | None = Query(default=None),
        tag: str | None = Query(default=None),
    ) -> dict[str, Any]:
        """Remove a tag from a program (accepts JSON body or query parameters)."""
        st_id = payload.station_id if payload is not None else (station_id or "")
        sched_date = payload.schedule_date if payload is not None else (schedule_date or "")
        s_time = payload.slot_time if payload is not None else (slot_time or "")
        tag_val = payload.tag if payload is not None else (tag or "")
        try:
            return store.remove_tag(
                station_id=st_id,
                schedule_date=sched_date,
                slot_time=s_time,
                tag=tag_val,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/tags/rename", tags=["tags"])
    def rename_tag(payload: RenameTagRequest) -> dict[str, Any]:
        """Rename a tag across all attached programs, merging duplicates cleanly."""
        try:
            return store.rename_tag(old_tag=payload.old_tag, new_tag=payload.new_tag)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/settings", tags=["settings"])
    def get_settings() -> dict[str, Any]:
        """Return persisted user UI settings merged with defaults."""
        return {"settings": store.get_settings()}

    @app.api_route("/api/settings", methods=["PUT", "POST"], tags=["settings"])
    def update_settings(payload: UpdateSettingsRequest) -> dict[str, Any]:
        """Persist one or more user UI settings to SQLite."""
        try:
            updated = store.update_settings(payload.settings)
            return {"ok": True, "settings": updated}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/settings/reset", tags=["settings"])
    def reset_settings() -> dict[str, Any]:
        """Reset all user UI settings back to defaults."""
        return {"ok": True, "settings": store.reset_settings()}

    @app.api_route("/archive/{rel_path:path}", methods=["GET", "HEAD"], tags=["archive"])
    def serve_archive_file(rel_path: str) -> FileResponse:
        """Stream an archived MP3 file with path-traversal protection and Range seeking."""
        try:
            target = (resolved_archive_dir / rel_path.lstrip("/")).resolve()
        except OSError as exc:
            raise HTTPException(status_code=404, detail="Archive file not found") from exc

        if not target.is_relative_to(resolved_archive_dir) or not target.is_file():
            raise HTTPException(status_code=404, detail="Archive file not found")

        content_type, _ = mimetypes.guess_type(str(target))
        return FileResponse(path=target, media_type=content_type or "audio/mpeg")

    # Mount static web UI last so /api/*, /docs, /openapi.json, and /archive/* match first.
    if resolved_web_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(resolved_web_dir), html=True), name="web")

    return app
