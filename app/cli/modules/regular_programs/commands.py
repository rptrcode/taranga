"""Click command wiring for the read-only regular_programs HTTP-only CLI module."""

from __future__ import annotations

from typing import Any

import click

from app.cli.core import CliApiError

from . import api, view


@click.group("regular-programs", help="Inspect YAML-configured and detected recurring shows.")
def regular_programs_group() -> None:
    """Regular programs command group."""


@regular_programs_group.command("list")
@click.option("--station", "station_id", default="", help="Optional station ID filter.")
@click.pass_obj
def list_cmd(obj: dict[str, Any], station_id: str) -> None:
    """List recurring programs grouped by start time."""
    try:
        data = api.list_regular_programs(obj["client"], station_id=station_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    view.render_regular_programs(data, as_json=obj["as_json"])
