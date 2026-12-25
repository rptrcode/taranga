"""Domain exceptions raised by services and mapped to HTTP responses in app/main.py."""

from __future__ import annotations


class TarangaError(Exception):
    """Base domain exception."""

    status_code: int = 500

    def __init__(self, detail: str, *, headers: dict[str, str] | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.headers = headers or {}


class ValidationError(TarangaError):
    """Invalid domain input or constraint violation."""

    status_code = 400


class UnauthorizedError(TarangaError):
    """Authentication required or credentials invalid."""

    status_code = 401


class ForbiddenError(TarangaError):
    """Authenticated caller lacks permission for this action."""

    status_code = 403


class NotFoundError(TarangaError):
    """Requested resource does not exist."""

    status_code = 404


class ConflictError(TarangaError):
    """State conflict such as duplicate resource or active job."""

    status_code = 409


class TooManyRequestsError(TarangaError):
    """Rate limit exceeded."""

    status_code = 429


class ServiceUnavailableError(TarangaError):
    """Feature or upstream dependency is unavailable or unconfigured."""

    status_code = 503
