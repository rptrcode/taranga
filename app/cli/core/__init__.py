"""Shared HTTP client and error types for the Taranga CLI frontend."""

from .api_client import CliApiError, DEFAULT_BASE_URL, TarangaApiClient

__all__ = ["CliApiError", "DEFAULT_BASE_URL", "TarangaApiClient"]
