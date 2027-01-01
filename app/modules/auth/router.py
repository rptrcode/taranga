"""Thin FastAPI router for admin sessions, presence heartbeats, and Now Playing."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request, Response

from .dependencies import (
    AuthServiceDep,
    PresenceServiceDep,
    require_admin,
    require_same_origin,
)
from .schemas import (
    AdminAuthResultResponse,
    AdminLoginRequest,
    AdminSessionStatusResponse,
    ListenerNameResponse,
    ListenerNameUpdateRequest,
    ListenerProfileResponse,
    NowPlayingRecordingResponse,
    NowPlayingResponse,
    PresenceCountsResponse,
    PresenceUpdateRequest,
)
from .service import ADMIN_COOKIE_NAME, REMEMBER_COOKIE_NAME, REMEMBER_TTL_SECONDS

router = APIRouter()


@router.get("/api/admin/session", tags=["admin"], response_model=AdminSessionStatusResponse)
def get_admin_session(
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> AdminSessionStatusResponse:
    """Report whether admin sign-in is configured and whether the current session is active."""
    response.headers["Cache-Control"] = "no-store"
    token = request.cookies.get(ADMIN_COOKIE_NAME)
    if not auth_service.is_authenticated(token):
        resumed = auth_service.resume_remembered_session(request.cookies.get(REMEMBER_COOKIE_NAME))
        if resumed:
            token, remember_token = resumed
            response.set_cookie(ADMIN_COOKIE_NAME, token, max_age=auth_service.session_ttl_seconds, path="/api", httponly=True, samesite="strict", secure=request.url.scheme == "https")
            response.set_cookie(REMEMBER_COOKIE_NAME, remember_token, max_age=REMEMBER_TTL_SECONDS, path="/api/admin/session", httponly=True, samesite="strict", secure=request.url.scheme == "https")
    status = auth_service.get_session_status(token)
    return AdminSessionStatusResponse(
        configured=status.configured,
        authenticated=status.authenticated,
    )


@router.post(
    "/api/admin/session",
    tags=["admin"],
    dependencies=[Depends(require_same_origin)],
    response_model=AdminAuthResultResponse,
)
def login_admin(
    payload: AdminLoginRequest,
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> AdminAuthResultResponse:
    """Verify the admin password and issue a fresh HttpOnly session cookie."""
    token = auth_service.login(
        payload.password,
        previous_token=request.cookies.get(ADMIN_COOKIE_NAME),
        previous_remember_token=request.cookies.get(REMEMBER_COOKIE_NAME),
        remember=payload.remember,
    )
    session_token, remember_token = token
    response.set_cookie(
        ADMIN_COOKIE_NAME,
        session_token,
        max_age=auth_service.session_ttl_seconds,
        path="/api",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    if remember_token:
        response.set_cookie(REMEMBER_COOKIE_NAME, remember_token, max_age=REMEMBER_TTL_SECONDS, path="/api/admin/session", httponly=True, samesite="strict", secure=request.url.scheme == "https")
    else:
        response.delete_cookie(REMEMBER_COOKIE_NAME, path="/api/admin/session", httponly=True, samesite="strict", secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    return AdminAuthResultResponse(authenticated=True)


@router.delete(
    "/api/admin/session",
    tags=["admin"],
    dependencies=[Depends(require_same_origin)],
    response_model=AdminAuthResultResponse,
)
def logout_admin(
    request: Request,
    response: Response,
    auth_service: AuthServiceDep,
) -> AdminAuthResultResponse:
    """Revoke the current admin session token and clear its cookie."""
    auth_service.logout(request.cookies.get(ADMIN_COOKIE_NAME), request.cookies.get(REMEMBER_COOKIE_NAME))
    response.delete_cookie(
        ADMIN_COOKIE_NAME,
        path="/api",
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
    )
    response.delete_cookie(REMEMBER_COOKIE_NAME, path="/api/admin/session", httponly=True, samesite="strict", secure=request.url.scheme == "https")
    response.headers["Cache-Control"] = "no-store"
    return AdminAuthResultResponse(authenticated=False)


@router.post(
    "/api/presence",
    tags=["system"],
    dependencies=[Depends(require_same_origin)],
    response_model=PresenceCountsResponse,
)
def update_presence(
    payload: PresenceUpdateRequest,
    presence_service: PresenceServiceDep,
) -> PresenceCountsResponse:
    """Refresh a listener window heartbeat and return aggregate counts."""
    counts = presence_service.update_presence(
        browser_id=payload.browser_id,
        username=payload.username,
        window_id=payload.window_id,
        is_page=payload.is_page,
        playing=payload.playing,
        closed=payload.closed,
        recordings=payload.recordings,
    )
    return PresenceCountsResponse(
        open_pages=counts.open_pages,
        playing_users=counts.playing_users,
    )


@router.get(
    "/api/admin/now-playing",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    response_model=NowPlayingResponse,
)
async def get_now_playing(presence_service: PresenceServiceDep) -> NowPlayingResponse:
    """List active archive recordings and online listener profiles for signed-in admins."""
    snapshot = await asyncio.to_thread(presence_service.get_now_playing)
    return NowPlayingResponse(
        recordings=[
            NowPlayingRecordingResponse(
                station_id=rec.station_id,
                filename=rec.filename,
                recording_path=rec.recording_path,
                listeners=rec.listeners,
                browser_ids=list(rec.browser_ids),
                usernames=list(rec.usernames),
            )
            for rec in snapshot.recordings
        ],
        profiles=[
            ListenerProfileResponse(
                browser_id=prof.browser_id,
                username=prof.username,
                display_name=prof.display_name,
                playing=prof.playing,
            )
            for prof in snapshot.profiles
        ],
    )


@router.put(
    "/api/admin/listener-name",
    tags=["admin"],
    dependencies=[Depends(require_admin)],
    response_model=ListenerNameResponse,
)
def update_listener_name(
    payload: ListenerNameUpdateRequest,
    presence_service: PresenceServiceDep,
) -> ListenerNameResponse:
    """Assign or clear an admin display name for a browser profile."""
    saved = presence_service.set_listener_name(payload.browser_id, payload.display_name)
    return ListenerNameResponse(display_name=saved)
