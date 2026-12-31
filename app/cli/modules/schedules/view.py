"""Terminal presentation helpers for the schedules CLI module."""

from __future__ import annotations

import json
from typing import Any

import click


def render_json(payload: Any) -> None:
    click.echo(json.dumps(payload, ensure_ascii=False, indent=2))


def render_stations(payload: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(payload)
        return
    stations = payload.get("stations") or []
    for st in stations:
        click.echo(f"{st.get('id')} | {st.get('name') or ''} | {st.get('name_kn') or ''}")


def render_schedule(
    payload: dict[str, Any],
    *,
    date_filter: str | None = None,
    as_json: bool = False,
) -> None:
    if as_json:
        render_json(payload)
        return
    days = payload.get("days") or payload.get("schedule") or {}
    dates = [date_filter] if date_filter else sorted(days.keys(), reverse=True)[:1]
    for day in dates:
        entry = days.get(day)
        slots = entry.get("slots", []) if isinstance(entry, dict) else (entry or [])
        click.echo(f"=== {day} ({len(slots)} slots) ===")
        for slot in slots:
            prog = slot.get("program")
            heading = slot.get("heading") if isinstance(slot.get("heading"), dict) else {}
            subheading = slot.get("subheading") if isinstance(slot.get("subheading"), dict) else {}
            if heading:
                title = heading.get("kn") or heading.get("en") or ""
                detail = subheading.get("kn") or subheading.get("en") or ""
            else:
                raw = prog.get("kn") or prog.get("en") or "" if isinstance(prog, dict) else str(prog or "")
                title, _, inline_detail = raw.partition("\n")
                title = title.strip()
                detail = (subheading.get("kn") or subheading.get("en") or inline_detail).strip()
            display = f"{title} — {detail}" if detail and detail != title else title
            t_start = str(slot.get("time") or "")
            t_end = str(slot.get("end_time") or "")
            t_label = f"{t_start}-{t_end}" if t_end else t_start
            unsched_tag = " [unscheduled]" if slot.get("unscheduled") else ""
            fallback_st = str(slot.get("fallback_station") or "").strip()
            fallback_tag = f" [via {fallback_st}]" if fallback_st else ""
            click.echo(f"  {t_label}  {display}{unsched_tag}{fallback_tag}")


def render_catalog(payload: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(payload)
        return
    stations = payload.get("stations") or {}
    headings = payload.get("headings") or []
    common = payload.get("common_program_headings") or {}
    click.echo(
        f"Stations: {len(stations)} | Headings: {len(headings)} | Common headings: {len(common)}"
    )


def render_transcripts(payload: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(payload)
        return
    items = payload.get("transcripts") or []
    for item in items:
        variants = ", ".join(sorted((item.get("variants") or {}).keys()))
        click.echo(f"{item.get('date') or 'unknown'} | {item.get('station_id')} | {item.get('name')} [{variants}]")


def render_transcript_text(payload: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(payload)
        return
    click.echo(payload.get("text", ""))


def render_search_results(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    results = data.get("results") or []
    click.echo(f"Search {data.get('query', '')!r}: {len(results)} match(es)")
    for hit in results:
        title = hit.get("kn") or hit.get("en") or ""
        en_part = f" | {hit['en']}" if hit.get("en") and hit.get("en") != title else ""
        rec = f" [{len(hit.get('archive_files') or [])} audio]" if hit.get("archive_files") else ""
        syn_sts = hit.get("syndicated_stations") or []
        syn_part = f" [{len(syn_sts)} stations]" if len(syn_sts) > 1 else ""
        click.echo(f"  {hit['date']} {hit['time']}  {hit['station_id']:<14}  {title}{en_part}{rec}{syn_part}")


def render_deep_link(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(data)
        return
    click.echo(data.get("url", ""))
    meta_parts = [data.get("station_id"), data.get("date"), data.get("time"), data.get("title")]
    summary = " · ".join(str(p) for p in meta_parts if p)
    if summary:
        click.echo(summary)


def _on_now_program_text(slot: dict[str, Any], fallback: str = "") -> str:
    details = slot.get("subheading") or {}
    for language in ("kn", "en", "rom"):
        if title := slot.get(language):
            return " — ".join(filter(None, (title, details.get(language))))
    return fallback


def render_on_now(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(data)
        return
    click.echo(f"=== What's On Now ({data.get('date', '')} {data.get('time', '')} IST) ===")
    for st in data.get("stations") or []:
        cur = st.get("current") or {}
        nxt = st.get("next") or {}
        live_tag = " [LIVE]" if st.get("has_live_stream") else ""
        cur_title = _on_now_program_text(cur, "(no schedule)")
        cur_time = cur.get("time") or "--:--"
        nxt_part = ""
        if nxt:
            nxt_title = _on_now_program_text(nxt)
            nxt_part = f"  | Next {nxt.get('time', '')}: {nxt_title}"
        click.echo(f"  {st.get('station_id', ''):<16}{live_tag:<7}  {cur_time}  {cur_title}{nxt_part}")


def render_archive_maintenance(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        render_json(data)
        return
    mode = "[dry-run]" if data.get("dry_run") else "[applied]"
    click.echo(f"Archive Maintenance {mode}")
    cleanup = data.get("cleanup")
    if isinstance(cleanup, dict):
        click.echo(
            f"  Cleanup ({cleanup.get('action')}): {cleanup.get('bad_count', 0)} bad / "
            f"{cleanup.get('scanned', 0)} scanned ({cleanup.get('freed_bytes', 0)} bytes)"
        )
    combine = data.get("combine")
    if isinstance(combine, dict):
        click.echo(
            f"  Combine (1h): {combine.get('combined_count', 0)} group(s), "
            f"{combine.get('sources_removed', 0)} chunk(s) merged"
        )
    tagging = data.get("tagging")
    if isinstance(tagging, dict):
        click.echo(
            f"  Tagging (ID3/MP4): {tagging.get('tagged_count', 0)} tagged, "
            f"{tagging.get('skipped_count', 0)} skipped"
        )


def render_transcript_search_results(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    results = data.get("results") or []
    click.echo(
        f"Transcript matches for {data.get('query')!r}: {data.get('count', 0)} "
        f"(indexed {data.get('total_indexed_files', 0)} files / {data.get('total_indexed_segments', 0)} lines)"
    )
    if not results:
        click.echo("No matching spoken transcript lines found.")
        return
    for item in results:
        rec = " [REC]" if item.get("has_recording") else ""
        station = item.get("station_name") or item.get("station_id") or ""
        title = item.get("program_en") or item.get("program_kn") or ""
        header = f"  [{item.get('date')} {item.get('time') or '--:--'}] {station} ({item.get('lang')}){rec}"
        if title:
            header += f" — {title}"
        click.echo(header)
        click.echo(f"    {item.get('snippet', '')}")


def render_transcript_reindex(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    click.echo(
        f"Reindexed transcripts in {data.get('duration_ms', 0)}ms: "
        f"indexed={data.get('files_indexed', 0)}, skipped={data.get('files_skipped', 0)}, "
        f"pruned={data.get('files_pruned', 0)}, total_files={data.get('total_files', 0)}, "
        f"total_segments={data.get('total_segments', 0)}"
    )


def render_resolve_slot(data: dict[str, Any], *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
        return
    status = data.get("status", "pending")
    source = data.get("source", "none")
    title = data.get("program_en") or data.get("program_kn") or "(unlisted live slot)"
    click.echo(
        f"[{status.upper()} via {source}] {data.get('station_id')} {data.get('date')} "
        f"{data.get('time')} — {title}"
    )
    files = data.get("archive_files") or []
    if files:
        seek = int(data.get("seek_seconds") or 0)
        click.echo(f"  Files ({len(files)}): {', '.join(files)} (seek: {seek}s)")
    else:
        click.echo("  Recording not synced yet (pending).")
