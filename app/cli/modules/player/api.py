"""HTTP API calls for the player CLI module."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from app.cli.core import TarangaApiClient


class PlayerCliApi:
    """Routes player archive/service-worker checks through TarangaApiClient."""

    def __init__(self, client: TarangaApiClient) -> None:
        self._client = client

    def check_archive(self, rel_path: str) -> dict[str, Any]:
        encoded = "/".join(quote(seg, safe="") for seg in rel_path.split("/") if seg)
        res = self._client.head(f"/archive/{encoded}")
        return {
            "rel_path": rel_path,
            "status_code": res.status_code,
            "content_type": res.headers.get("content-type", ""),
            "content_length": int(res.headers.get("content-length") or 0),
            "accept_ranges": res.headers.get("accept-ranges", ""),
        }

    def check_service_worker(self) -> dict[str, Any]:
        res = self._client.request_raw("GET", "/sw.js")
        return {
            "status_code": res.status_code,
            "content_type": res.headers.get("content-type", ""),
            "cache_control": res.headers.get("cache-control", ""),
            "bytes": len(res.content),
        }
