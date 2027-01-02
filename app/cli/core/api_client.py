"""Centralized HTTP client for the CLI frontend (mirrors static/js/core/apiClient.js)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any

import httpx

DEFAULT_BASE_URL = "http://127.0.0.1:8069"
DEFAULT_SESSION_FILE = Path.home() / ".config" / "taranga-rewrite" / "session.json"
ADMIN_SESSION_PATH = "/api/admin/session"
_COOKIE_PATHS = {
    "taranga_admin_session": "/api",
    "taranga_admin_remember": "/api/admin/session",
}
_LOG = logging.getLogger(__name__)


class CliApiError(Exception):
    """Structured HTTP/connection error raised by TarangaApiClient."""

    def __init__(self, message: str, status_code: int | None = None, payload: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class TarangaApiClient:
    """Thin httpx wrapper routing all CLI requests through the Taranga FastAPI API."""

    def __init__(
        self,
        base_url: str | None = None,
        *,
        session_file: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        resolved_url = (base_url or os.environ.get("TARANGA_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.base_url = resolved_url
        self.session_file = session_file or DEFAULT_SESSION_FILE
        self._cookies: dict[str, str] = self._load_cookies()
        self._client = httpx.Client(
            base_url=self.base_url,
            transport=transport,
            timeout=timeout,
            headers={"Origin": self.base_url},
        )
        for name, value in self._cookies.items():
            self._client.cookies.set(
                name,
                value,
                path=_COOKIE_PATHS.get(name, "/"),
            )

    def close(self) -> None:
        self._client.close()

    def request_json(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        persist_cookies: bool = False,
    ) -> Any:
        """Send an HTTP request and return decoded JSON, raising CliApiError on failure."""
        response = self._send(method, path, params=params, json_body=json_body)
        if persist_cookies or (method.upper() == "GET" and path.split("?", 1)[0] == ADMIN_SESSION_PATH):
            self._save_cookies()
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise CliApiError(f"Expected JSON from {method} {path}", status_code=response.status_code) from exc

    def request_raw(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Send an HTTP request and return the raw httpx.Response."""
        return self._send(method, path, params=params)

    def get(self, path: str, *, params: dict[str, Any] | None = None) -> Any:
        return self.request_json("GET", path, params=params)

    def post(
        self,
        path: str,
        json_body: dict[str, Any] | None = None,
        *,
        params: dict[str, Any] | None = None,
        persist_cookies: bool = False,
    ) -> Any:
        return self.request_json(
            "POST",
            path,
            params=params,
            json_body=json_body,
            persist_cookies=persist_cookies,
        )

    def put(self, path: str, json_body: dict[str, Any] | None = None) -> Any:
        return self.request_json("PUT", path, json_body=json_body)

    def delete(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        persist_cookies: bool = False,
    ) -> Any:
        return self.request_json("DELETE", path, params=params, persist_cookies=persist_cookies)

    def head(self, path: str) -> httpx.Response:
        return self.request_raw("HEAD", path)

    def _send(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
    ) -> httpx.Response:
        try:
            response = self._client.request(method, path, params=params, json=json_body)
        except httpx.HTTPError as exc:
            raise CliApiError(f"Failed to reach {self.base_url}{path}: {exc}") from exc
        self._normalize_auth_cookies()

        if response.status_code == 401 and path.startswith("/api/") and path.split("?", 1)[0] != ADMIN_SESSION_PATH:
            try:
                session_response = self._client.get(ADMIN_SESSION_PATH)
                self._normalize_auth_cookies()
                session_data = session_response.json() if session_response.is_success else {}
                if isinstance(session_data, dict) and session_data.get("authenticated") is True:
                    self._save_cookies()
                    response = self._client.request(method, path, params=params, json=json_body)
                    self._normalize_auth_cookies()
            except (httpx.HTTPError, ValueError):
                # Preserve the original endpoint's auth error when session recovery is unavailable.
                pass

        if response.status_code >= 400:
            detail: str
            payload: Any = None
            try:
                payload = response.json()
                detail = str(payload.get("detail") or payload) if isinstance(payload, dict) else str(payload)
            except ValueError:
                detail = response.text.strip() or f"HTTP {response.status_code}"
            raise CliApiError(detail, status_code=response.status_code, payload=payload)
        return response

    def _normalize_auth_cookies(self) -> None:
        """Keep one host-independent CLI cookie per Taranga auth name and preserve its path."""
        jar = self._client.cookies.jar
        for name, path in _COOKIE_PATHS.items():
            matches = [cookie for cookie in jar if cookie.name == name]
            if not matches:
                continue
            latest_value = matches[-1].value
            for cookie in matches:
                jar.clear(cookie.domain, cookie.path, cookie.name)
            self._client.cookies.set(name, latest_value, path=path)

    def _load_cookies(self) -> dict[str, str]:
        if not self.session_file.is_file():
            return {}
        try:
            data = json.loads(self.session_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {str(k): str(v) for k, v in data.items()}
        except (OSError, ValueError) as exc:
            _LOG.warning("Failed to load CLI session cookies from %s: %s", self.session_file, exc)
        return {}

    def _save_cookies(self) -> None:
        cookies = {cookie.name: cookie.value for cookie in self._client.cookies.jar}
        try:
            self.session_file.parent.mkdir(parents=True, exist_ok=True)
            if not cookies:
                if self.session_file.exists():
                    self.session_file.unlink()
                return
            self.session_file.write_text(json.dumps(cookies), encoding="utf-8")
            os.chmod(self.session_file, 0o600)
        except OSError as exc:
            _LOG.warning("Failed to persist CLI session cookies to %s: %s", self.session_file, exc)
