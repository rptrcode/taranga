"""Synchronous test client backed by HTTPX ASGI transport.

In this Python 3.14 environment, AnyIO thread handoffs stall. This adapter runs
sync endpoint functions inline for deterministic API-contract tests. It does
not verify the production thread-offload behavior of those handlers.
"""

from __future__ import annotations

import asyncio
from functools import partial
from typing import Any

import anyio.to_thread
import httpx
from starlette.types import ASGIApp


async def _run_sync_in_executor(
    func: Any,
    *args: Any,
    abandon_on_cancel: bool = False,
    cancellable: bool | None = None,
    limiter: Any = None,
    **kwargs: Any,
) -> Any:
    """Execute a sync endpoint inline for deterministic in-process API tests."""
    del abandon_on_cancel, cancellable, limiter
    if isinstance(func, partial):
        args = (*func.args, *args)
        kwargs = {**(func.keywords or {}), **kwargs}
        func = func.func
    return func(*args, **kwargs)


anyio.to_thread.run_sync = _run_sync_in_executor


async def _run_asyncio_thread_inline(func: Any, /, *args: Any, **kwargs: Any) -> Any:
    """Avoid cross-thread handoff in async routes under this Python test runtime."""
    return func(*args, **kwargs)


asyncio.to_thread = _run_asyncio_thread_inline


class _InlineASGITransport(httpx.BaseTransport):
    """Bridge the CLI's synchronous HTTPX client to an ASGI app."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=self._app)
            base_url = f"{request.url.scheme}://{request.url.netloc.decode('ascii')}"
            client = httpx.AsyncClient(transport=transport, base_url=base_url)
            response = await client.request(
                request.method,
                str(request.url),
                headers=dict(request.headers),
                content=request.content,
            )
            headers = {
                name: value
                for name, value in response.headers.items()
                if name.lower() not in {"content-encoding", "content-length"}
            }
            return httpx.Response(
                response.status_code,
                headers=headers,
                content=response.content,
                request=request,
            )

        return asyncio.run(send())

    def close(self) -> None:
        """Leave the shared ASGI app available for later CLI invocations."""


class TestClient:
    """Small synchronous subset of Starlette TestClient used by this suite."""

    __test__ = False

    def __init__(self, app: ASGIApp, **_: Any) -> None:
        self.app = app
        self.cookies = httpx.Cookies()
        self._transport = _InlineASGITransport(app)

    def __enter__(self) -> TestClient:
        return self

    def __exit__(self, *_: Any) -> None:
        self.close()

    def close(self) -> None:
        self._transport.close()

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        content: bytes | str | None = None,
        headers: dict[str, str] | None = None,
        **_: Any,
    ) -> httpx.Response:
        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=self.app)
            client = httpx.AsyncClient(
                transport=transport,
                base_url="http://testserver",
                cookies=self.cookies,
            )
            return await client.request(
                method,
                url,
                params=params,
                json=json,
                content=content,
                headers=headers,
            )

        response = asyncio.run(send())
        self.cookies.update(response.cookies)
        return response

    def get(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("DELETE", url, **kwargs)

    def head(self, url: str, **kwargs: Any) -> httpx.Response:
        return self.request("HEAD", url, **kwargs)
