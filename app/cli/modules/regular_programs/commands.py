"""Click command wiring for the read-only regular_programs HTTP-only CLI module."""

from __future__ import annotations

from typing import Any

import click

from app.cli.core import CliApiError

from . import api, view


@click.group("regular-programs", help="Inspect YAML-configured and detected recurring shows.")
def regular_programs_group() -> None:
    """Regular programs command group."""


def _filter_recorded_regular_programs(data: dict[str, Any]) -> dict[str, Any]:
    """Filter regular-programs payload to entries with at least one available recording."""
    def _has_rec(item: dict[str, Any]) -> bool:
        episodes = item.get("episodes")
        if isinstance(episodes, list) and episodes:
            return any(bool(ep.get("archive_files")) for ep in episodes if isinstance(ep, dict))
        if isinstance(item.get("recorded_days_count"), int):
            return item["recorded_days_count"] > 0
        if isinstance(item.get("recorded_dates"), list):
            return len(item["recorded_dates"]) > 0
        return bool(item.get("archive_files"))

    out = dict(data)
    if isinstance(data.get("programs"), list):
        out["programs"] = [p for p in data["programs"] if isinstance(p, dict) and _has_rec(p)]
    if isinstance(data.get("groups"), list):
        new_groups = []
        for grp in data["groups"]:
            if not isinstance(grp, dict):
                continue
            progs = [p for p in (grp.get("programs") or []) if isinstance(p, dict) and _has_rec(p)]
            if progs:
                new_groups.append({**grp, "programs": progs})
        out["groups"] = new_groups
    return out


@regular_programs_group.command("list")
@click.option("--station", "station_id", default="", help="Optional station ID filter.")
@click.option(
    "--recorded-only/--include-unrecorded",
    default=True,
    help="Show only regular programs with available recordings (default: on).",
)
@click.pass_obj
def list_cmd(obj: dict[str, Any], station_id: str, recorded_only: bool) -> None:
    """List recurring programs grouped by start time."""
    try:
        data = api.list_regular_programs(obj["client"], station_id=station_id)
    except CliApiError as exc:
        raise click.ClickException(str(exc)) from exc
    if recorded_only and isinstance(data, dict):
        data = _filter_recorded_regular_programs(data)
    view.render_regular_programs(data, as_json=obj["as_json"])
