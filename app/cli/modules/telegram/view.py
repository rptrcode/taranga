"""Pure terminal/JSON rendering for the Telegram CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_status(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    click.echo(
        f"enabled={data.get('enabled')} | configured={data.get('configured')} | "
        f"interval={data.get('interval_seconds')}s | chats={data.get('chat_count')} | "
        f"last_reason={data.get('last_reason')}"
    )


def render_send_result(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    click.echo(
        f"sent={data.get('sent')} | reason={data.get('reason')} | "
        f"active_listeners={data.get('active_listeners')} | recipients={data.get('recipients')}"
    )


def render_ops_check(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    findings = data.get("findings") or []
    alert = data.get("alert") or {}
    click.echo(
        f"findings={len(findings)} | alert_sent={alert.get('sent')} ({alert.get('reason')})"
    )
    for item in findings:
        click.echo(f"  - [{item.get('severity')}] {item.get('summary')}")


def render_daily_digest(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    click.echo(f"sent={data.get('sent')} | reason={data.get('reason')} | recipients={data.get('recipients')}")
    if data.get("message"):
        click.echo(data["message"])
