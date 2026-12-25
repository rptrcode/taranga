"""Root Click CLI entrypoint for Taranga (HTTP-only frontend mirroring the Web UI)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import click
import httpx

from app.cli.core import CliApiError, DEFAULT_BASE_URL, TarangaApiClient
from app.cli.modules.auth import auth_group
from app.cli.modules.favorites import favorites_group
from app.cli.modules.player import player_group
from app.cli.modules.regular_programs import regular_programs_group
from app.cli.modules.reminders import reminders_group
from app.cli.modules.schedules import schedules_group
from app.cli.modules.settings import settings_group
from app.cli.modules.sync_jobs import sync_jobs_group
from app.cli.modules.tags import tags_group
from app.cli.modules.telegram import telegram_group


def create_cli(
    *,
    transport: httpx.BaseTransport | None = None,
    session_file: Path | None = None,
) -> click.Group:
    """Build the Taranga Click CLI group with optional injectable httpx transport for testing."""

    @click.group(name="taranga", help="Taranga HTTP CLI frontend.")
    @click.option(
        "--base-url",
        default=None,
        help=f"Taranga server URL (default: TARANGA_BASE_URL or {DEFAULT_BASE_URL}).",
    )
    @click.option("--json", "as_json", is_flag=True, default=False, help="Output raw JSON.")
    @click.pass_context
    def cli(ctx: click.Context, base_url: str | None, as_json: bool) -> None:
        client = TarangaApiClient(
            base_url=base_url,
            session_file=session_file,
            transport=transport,
        )
        ctx.obj = {"client": client, "as_json": as_json}
        ctx.call_on_close(client.close)

    @cli.command("health")
    @click.pass_obj
    def health_cmd(obj: dict[str, Any]) -> None:
        """Check GET /api/health on the running Taranga server."""
        try:
            data = obj["client"].get("/api/health")
        except CliApiError as exc:
            raise click.ClickException(str(exc)) from exc
        if obj["as_json"]:
            click.echo(json.dumps(data, ensure_ascii=False, indent=2))
            return
        click.echo(
            f"status={data.get('status')} | web_dir={data.get('web_dir')} | "
            f"archive_dir={data.get('archive_dir')} | db_path={data.get('db_path')}"
        )

    @cli.command("serve")
    @click.option("--host", default=None, help="Bind host (default: TARANGA_HOST or config/app.yaml).")
    @click.option("--port", default=None, type=int, help="Bind port (default: TARANGA_PORT or config/app.yaml).")
    @click.option("--web-dir", default=None, type=click.Path(path_type=Path), help="Override web/schedules directory.")
    @click.option("--archive-dir", default=None, type=click.Path(path_type=Path), help="Override audio archive directory.")
    @click.option(
        "--transcripts-dir",
        default=None,
        type=click.Path(path_type=Path),
        help="Override bulletin transcripts directory.",
    )
    @click.option("--reload", "reload_enabled", is_flag=True, default=False, help="Enable auto-reload.")
    def serve_cmd(
        host: str | None,
        port: int | None,
        web_dir: Path | None,
        archive_dir: Path | None,
        transcripts_dir: Path | None,
        reload_enabled: bool,
    ) -> None:
        """Run the Taranga FastAPI server with uvicorn using config/app.yaml defaults."""
        import os
        import uvicorn

        from app.core.config import AppConfig

        if web_dir is not None:
            os.environ["TARANGA_WEB_DIR"] = str(web_dir.expanduser().resolve())
        if archive_dir is not None:
            os.environ["TARANGA_ARCHIVE_DIR"] = str(archive_dir.expanduser().resolve())
        if transcripts_dir is not None:
            os.environ["TARANGA_TRANSCRIPTS_DIR"] = str(transcripts_dir.expanduser().resolve())

        cfg = AppConfig.from_env(
            host=host,
            port=port,
            web_dir=web_dir,
            archive_dir=archive_dir,
            transcripts_dir=transcripts_dir,
        )
        uvicorn.run("app.main:app", host=cfg.host, port=cfg.port, reload=reload_enabled)

    cli.add_command(auth_group)
    cli.add_command(settings_group)
    cli.add_command(schedules_group)
    cli.add_command(player_group)
    cli.add_command(favorites_group)
    cli.add_command(reminders_group)
    cli.add_command(regular_programs_group)
    cli.add_command(tags_group)
    cli.add_command(telegram_group)
    cli.add_command(sync_jobs_group)
    return cli


cli = create_cli()
