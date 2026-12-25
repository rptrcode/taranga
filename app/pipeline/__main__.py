"""Module entrypoint for `python -m app.pipeline`."""

from __future__ import annotations

from .cli import pipeline_cli

if __name__ == "__main__":
    pipeline_cli()
