"""ASGI middleware for selective response compression."""

from __future__ import annotations

from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send


class SelectiveGZipMiddleware:
    """Compress JSON/HTML/API responses (>= 1 KiB) while bypassing /archive/ and SSE /stream routes."""

    def __init__(self, app: ASGIApp, minimum_size: int = 1024) -> None:
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            path = str(scope.get("path", ""))
            if path.startswith("/archive/") or path.endswith("/stream"):
                await self.app(scope, receive, send)
                return
        await self.gzip_app(scope, receive, send)
