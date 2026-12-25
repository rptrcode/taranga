"""HTTP-only CLI frontend for the sync_jobs module."""

from __future__ import annotations

from .commands import sync_jobs_group

__all__ = ["sync_jobs_group"]
