"""FastAPI application factory for Taranga."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
import mimetypes
import os
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import AppConfig
from app.core.database import SQLiteDatabase
from app.core.exceptions import NotFoundError, TarangaError
from app.core.middleware import SelectiveGZipMiddleware
from app.modules.auth import (
    AuthService,
    FileSystemArchivePathValidator,
    ListenerNameRepository,
    PresenceService,
    YamlStationIdsProvider,
    router as auth_router,
)
from app.modules.favorites import (
    FavoritesRepository,
    FavoritesService,
    FileSystemScheduleLookup,
    router as favorites_router,
)
from app.modules.regular_programs import (
    FileSystemRegularScheduleProvider,
    RegularProgramsService,
    YamlRegularCatalogProvider,
    router as regular_programs_router,
)
from app.modules.schedules import (
    FileSystemScheduleDataRepository,
    FileSystemTranscriptRepository,
    SchedulesService,
    StationConfigCatalogRepository,
    router as schedules_router,
)
from app.modules.settings import (
    SettingsRepository,
    SettingsService,
    YamlSettingsProvider,
    router as settings_router,
)
from app.modules.tags import (
    FileSystemScheduleCorpusProvider,
    SettingsTagVisibilityProvider,
    TagsRepository,
    TagsService,
    router as tags_router,
)
from app.modules.sync_jobs import (
    ColabCliUsageProvider,
    FileSystemConsoleLogProvider,
    FileSystemSystemStatusProvider,
    SubprocessSyncCommandRunner,
    SyncJobsRepository,
    SyncJobsService,
    YamlSyncConfigProvider,
    router as sync_jobs_router,
)
from app.modules.telegram import (
    HttpxTelegramTransport,
    TelegramReporterService,
    YamlTelegramConfigProvider,
    router as telegram_router,
)

_EXPLICIT_AUDIO_MIME = {
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
}

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_STATIC_DIR = _PROJECT_ROOT / "static"
_TEMPLATES_DIR = _PROJECT_ROOT / "templates"
_REVALIDATE_SUFFIXES = {".js", ".css", ".webmanifest"}


class RevalidatingStaticFiles(StaticFiles):
    """StaticFiles subclass that enforces ETag revalidation for JS/CSS ES modules."""

    async def get_response(self, path: str, scope: Any) -> Any:
        response = await super().get_response(path, scope)
        if Path(path).suffix.lower() in _REVALIDATE_SUFFIXES:
            response.headers["Cache-Control"] = "no-cache"
        return response


def resolve_archive_file(archive_dir: Path, rel_path: str) -> Path:
    """Resolve an archive path safely within archive_dir, rejecting traversal or missing files."""
    if not rel_path or rel_path.startswith("/") or "\x00" in rel_path:
        raise NotFoundError("Archive file not found")
    root = archive_dir.resolve()
    target = (root / rel_path).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise NotFoundError("Archive file not found")
    return target


def create_app(
    config: AppConfig | None = None,
    *,
    admin_password: str | None = None,
    enable_scheduler: bool = True,
) -> FastAPI:
    """Create and configure the Taranga FastAPI application."""
    resolved_config = config or AppConfig.from_env()
    database = SQLiteDatabase(resolved_config.db_path)

    configured_password = (
        os.environ.get("TARANGA_ADMIN_PASSWORD", "") if admin_password is None else admin_password
    )
    auth_service = AuthService(configured_password or None)
    presence_service = PresenceService(
        listener_names=ListenerNameRepository(resolved_config.state_dir / "listener_names.json"),
        archive_validator=FileSystemArchivePathValidator(resolved_config.archive_dir),
        station_ids_provider=YamlStationIdsProvider(resolved_config.station_config_path),
    )
    settings_service = SettingsService(
        repository=SettingsRepository(resolved_config.state_dir / "user_settings.json"),
        yaml_provider=YamlSettingsProvider(resolved_config.ui_settings_path),
    )
    schedule_data_repo = FileSystemScheduleDataRepository(resolved_config.web_dir)
    schedules_service = SchedulesService(
        catalog_provider=StationConfigCatalogRepository(
            resolved_config.station_config_path,
            resolved_config.program_headings_path,
            resolved_config.carousel_topics_path,
            resolved_config.tag_translations_path,
            resolved_config.ui_strings_path,
        ),
        transcript_repository=FileSystemTranscriptRepository(
            resolved_config.config_path,
            transcripts_dir=resolved_config.transcripts_dir,
        ),
        schedule_data_repository=schedule_data_repo,
    )
    favorites_service = FavoritesService(
        repository=FavoritesRepository(database),
        schedule_lookup=FileSystemScheduleLookup(resolved_config.web_dir),
    )
    regular_programs_service = RegularProgramsService(
        schedule_provider=FileSystemRegularScheduleProvider(resolved_config.web_dir),
        catalog_provider=YamlRegularCatalogProvider(
            resolved_config.station_config_path,
            resolved_config.regular_programs_dir,
        ),
    )
    tags_service = TagsService(
        repository=TagsRepository(database),
        corpus_provider=FileSystemScheduleCorpusProvider(resolved_config.web_dir),
        visibility_provider=SettingsTagVisibilityProvider(settings_service),
        regular_programs_provider=regular_programs_service,
    )
    telegram_service = TelegramReporterService(
        presence_provider=presence_service,
        config_provider=YamlTelegramConfigProvider(resolved_config.telegram_config_path),
        transport=HttpxTelegramTransport(),
    )
    sync_config_provider = YamlSyncConfigProvider(
        resolved_config.sync_jobs_config_path,
        project_root=_PROJECT_ROOT,
    )
    sync_jobs_service = SyncJobsService(
        repository=SyncJobsRepository(resolved_config.state_dir / "sync_state.json"),
        runner=SubprocessSyncCommandRunner(sync_config_provider),
        colab_usage_provider=ColabCliUsageProvider(sync_config_provider),
        system_status_provider=FileSystemSystemStatusProvider(
            web_dir=resolved_config.web_dir,
            archive_dir=resolved_config.archive_dir,
            station_config_path=resolved_config.station_config_path,
        ),
        console_log_provider=FileSystemConsoleLogProvider(),
        config_provider=sync_config_provider,
    )

    @asynccontextmanager
    async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
        loop = asyncio.get_running_loop()
        telegram_wake_event = asyncio.Event()
        schedule_wake_event = asyncio.Event()

        def _wake_telegram() -> None:
            loop.call_soon_threadsafe(telegram_wake_event.set)

        def _wake_scheduler() -> None:
            loop.call_soon_threadsafe(schedule_wake_event.set)

        presence_service.set_on_listener_active(_wake_telegram)
        sync_jobs_service.set_on_schedule_change(_wake_scheduler)

        async def _telegram_loop() -> None:
            while True:
                interval = telegram_service.get_interval_seconds()
                result = await asyncio.to_thread(telegram_service.send_update, force=False)
                active_count = int(getattr(result, "active_count", 0) or 0)
                if active_count == 0:
                    # 0 listeners connected: sleep indefinitely until a listener connects.
                    telegram_wake_event.clear()
                    await telegram_wake_event.wait()
                else:
                    await asyncio.sleep(interval)

        async def _sync_scheduler_loop() -> None:
            max_sleep_cap = 3600.0  # 1h safety cap for clock-jump resilience
            while True:
                schedule_wake_event.clear()
                delay = await asyncio.to_thread(sync_jobs_service.seconds_until_next_due)
                if delay is None:
                    await schedule_wake_event.wait()
                    continue
                if delay > 0:
                    with suppress(asyncio.TimeoutError):
                        await asyncio.wait_for(
                            schedule_wake_event.wait(),
                            timeout=min(delay, max_sleep_cap),
                        )
                    if schedule_wake_event.is_set():
                        continue
                await asyncio.to_thread(sync_jobs_service.tick_due_schedules)

        tasks = [asyncio.create_task(_telegram_loop())]
        if enable_scheduler:
            tasks.append(asyncio.create_task(_sync_scheduler_loop()))
        try:
            yield
        finally:
            presence_service.set_on_listener_active(None)
            sync_jobs_service.set_on_schedule_change(None)
            for t in tasks:
                t.cancel()
            for t in tasks:
                with suppress(asyncio.CancelledError):
                    await t

    app = FastAPI(title="ತರಂಗ (Taranga)", version="2.0.0", lifespan=_lifespan)
    app.state.config = resolved_config
    app.state.database = database
    app.state.auth_service = auth_service
    app.state.presence_service = presence_service
    app.state.settings_service = settings_service
    app.state.schedules_service = schedules_service
    app.state.favorites_service = favorites_service
    app.state.regular_programs_service = regular_programs_service
    app.state.tags_service = tags_service
    app.state.telegram_service = telegram_service
    app.state.sync_jobs_service = sync_jobs_service

    app.add_middleware(SelectiveGZipMiddleware, minimum_size=1024)

    @app.exception_handler(TarangaError)
    async def handle_domain_error(_request: Request, exc: TarangaError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=exc.headers or None,
        )

    @app.get("/api/health", tags=["system"])
    def health() -> dict[str, Any]:
        """Lightweight liveness check preserving the legacy contract."""
        return {
            "status": "ok",
            "web_dir": str(resolved_config.web_dir),
            "archive_dir": str(resolved_config.archive_dir),
            "transcripts_dir": str(resolved_config.transcripts_dir),
            "db_path": str(resolved_config.db_path),
            "state_dir": str(resolved_config.state_dir),
        }

    app.include_router(auth_router)
    app.include_router(settings_router)
    app.include_router(schedules_router)
    app.include_router(favorites_router)
    app.include_router(regular_programs_router)
    app.include_router(tags_router)
    app.include_router(telegram_router)
    app.include_router(sync_jobs_router)

    @app.get("/", include_in_schema=False)
    def serve_index() -> FileResponse:
        """Serve the Taranga HTML shell loading modular ES frontends."""
        index_path = _TEMPLATES_DIR / "base.html"
        if not index_path.is_file():
            raise NotFoundError("UI shell not found")
        return FileResponse(
            path=index_path,
            media_type="text/html; charset=utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/sw.js", include_in_schema=False)
    def serve_service_worker() -> FileResponse:
        """Serve the pass-through PWA service worker from root scope for background playback."""
        sw_path = _STATIC_DIR / "sw.js"
        if not sw_path.is_file():
            raise NotFoundError("Service worker not found")
        return FileResponse(
            path=sw_path,
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/manifest.webmanifest", include_in_schema=False)
    def serve_web_manifest() -> FileResponse:
        """Serve the PWA web app manifest from root scope for mobile installability."""
        manifest_path = _STATIC_DIR / "manifest.webmanifest"
        if not manifest_path.is_file():
            raise NotFoundError("Web manifest not found")
        return FileResponse(
            path=manifest_path,
            media_type="application/manifest+json",
            headers={"Cache-Control": "no-cache"},
        )

    @app.api_route("/archive/{rel_path:path}", methods=["GET", "HEAD"], tags=["archive"])
    def serve_archive_file(rel_path: str) -> FileResponse:
        """Stream an archived audio file (.mp3/.m4a) with path-traversal protection and Range seeking."""
        target = resolve_archive_file(resolved_config.archive_dir, rel_path)
        content_type = (
            _EXPLICIT_AUDIO_MIME.get(target.suffix.lower())
            or mimetypes.guess_type(str(target))[0]
            or "audio/mpeg"
        )
        return FileResponse(path=target, media_type=content_type)

    @app.api_route(
        "/api/{rest:path}",
        methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        include_in_schema=False,
    )
    def unknown_api_endpoint(rest: str) -> None:
        raise NotFoundError(f"API endpoint '/api/{rest}' not found.")

    if _STATIC_DIR.is_dir():
        app.mount("/static", RevalidatingStaticFiles(directory=str(_STATIC_DIR)), name="static")

    return app


app = create_app()
