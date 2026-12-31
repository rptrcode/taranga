"""Pure RSS 2.0 + iTunes podcast XML builder for Taranga recorded station & program feeds."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any
from urllib.parse import quote
import xml.etree.ElementTree as ET

from app.core.syndication import load_syndicated_catalog

from .models import iter_schedule_days

IST = timezone(timedelta(hours=5, minutes=30))
ITUNES_NS = "http://www.itunes.com/dtds/podcast-1.0.dtd"
ET.register_namespace("itunes", ITUNES_NS)


def _parse_slot_pubdate(date_str: str, time_str: str) -> str:
    try:
        dt = datetime.strptime(f"{date_str} {time_str[:5]}", "%Y-%m-%d %H:%M").replace(tzinfo=IST)
    except ValueError:
        dt = datetime.now(IST)
    return format_datetime(dt)


def _extract_slot_title(slot: dict[str, Any], lang: str) -> tuple[str, str]:
    prog = slot.get("program") if isinstance(slot.get("program"), dict) else {}
    kn = str(prog.get("kn") or slot.get("kn") or slot.get("program_kn") or "").strip()
    en = str(prog.get("en") or slot.get("en") or slot.get("program_en") or "").strip()
    if lang == "en":
        primary = en or kn or "Program"
        secondary = kn if kn and kn != primary else ""
    else:
        primary = kn or en or "ಕಾರ್ಯಕ್ರಮ"
        secondary = en if en and en != primary else ""
    return primary, secondary


def _slot_matches_tag(slot: dict[str, Any], tag: str) -> bool:
    needle = tag.strip().lower()
    if not needle:
        return True
    configured = str(slot.get("configured_program_tag") or "").strip().lower()
    if configured and needle in configured:
        return True
    prog = slot.get("program") if isinstance(slot.get("program"), dict) else {}
    for field in (prog.get("kn"), prog.get("en"), slot.get("kn"), slot.get("en")):
        if field and needle in str(field).lower():
            return True
    return False


def build_station_rss_xml(
    payload: dict[str, Any],
    base_url: str,
    *,
    lang: str = "kn",
    limit: int = 50,
    tag: str | None = None,
) -> str:
    """Build an RSS 2.0 podcast feed XML string for recorded episodes of a station."""
    base = base_url.rstrip("/")
    station = payload.get("station") if isinstance(payload.get("station"), dict) else {}
    station_id = str(station.get("id") or payload.get("station_id") or "station")
    station_name = (
        str(station.get("name_kn") or station.get("name") or station_id)
        if lang == "kn"
        else str(station.get("name") or station.get("name_kn") or station_id)
    )

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")

    feed_title = f"ತರಂಗ — {station_name}" if lang == "kn" else f"Taranga — {station_name}"
    if tag and tag.strip():
        feed_title = f"{feed_title} ({tag.strip()})"

    ET.SubElement(channel, "title").text = feed_title
    ET.SubElement(channel, "link").text = f"{base}/"
    ET.SubElement(channel, "description").text = (
        f"Recorded Akashvani radio programs from {station_name} via Taranga."
    )
    ET.SubElement(channel, "language").text = "kn-IN" if lang == "kn" else "en-IN"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}author").text = "Taranga"
    ET.SubElement(
        channel,
        f"{{{ITUNES_NS}}}image",
        {"href": f"{base}/static/icons/taranga-artwork.png?v=1"},
    )

    # Collect recorded episodes newest-first (handles both dict-keyed and list-shaped `days`).
    collected: list[tuple[str, str, dict[str, Any]]] = []
    for date_str, slots in iter_schedule_days(payload):
        for slot in slots:
            files = slot.get("archive_files")
            if not isinstance(files, list) or not files:
                continue
            if tag and not _slot_matches_tag(slot, tag):
                continue
            time_str = str(slot.get("time") or "00:00").strip()
            collected.append((date_str, time_str, slot))

    collected.sort(key=lambda row: (row[0], row[1]), reverse=True)
    max_items = max(1, min(500, int(limit)))

    for date_str, time_str, slot in collected[:max_items]:
        files = slot["archive_files"]
        first_rel = str(files[0]).lstrip("/")
        audio_url = f"{base}/archive/{quote(first_rel, safe='/')}"
        primary, secondary = _extract_slot_title(slot, lang)
        lower_rel = first_rel.lower()
        mime_type = (
            "audio/mp4"
            if lower_rel.endswith((".m4a", ".mp4", ".aac"))
            else ("audio/ogg" if lower_rel.endswith((".ogg", ".opus")) else "audio/mpeg")
        )

        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = f"{primary} ({date_str} {time_str})"
        desc_parts = [f"{station_name} · {date_str} {time_str}"]
        if secondary:
            desc_parts.append(secondary)
        if len(files) > 1:
            desc_parts.append(f"({len(files)} audio segments)")
        ET.SubElement(item, "description").text = " — ".join(desc_parts)
        ET.SubElement(item, "pubDate").text = _parse_slot_pubdate(date_str, time_str)
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = (
            f"taranga:{station_id}:{date_str}:{time_str}"
        )
        ET.SubElement(
            item,
            "enclosure",
            {"url": audio_url, "type": mime_type, "length": "0"},
        )

    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")


def build_all_stations_rss_xml(
    station_payloads: list[tuple[dict[str, Any], dict[str, Any]]],
    *,
    base_url: str,
    lang: str = "kn",
    limit: int = 100,
    tag: str | None = None,
) -> str:
    """Build a combined RSS 2.0 feed across all stations, deduplicating syndicated broadcasts."""
    base = base_url.rstrip("/")
    catalog = load_syndicated_catalog()

    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    feed_title = "ತರಂಗ — ಎಲ್ಲಾ ನಿಲ್ದಾಣಗಳು" if lang == "kn" else "Taranga — All Stations"
    if tag and tag.strip():
        feed_title = f"{feed_title} ({tag.strip()})"

    ET.SubElement(channel, "title").text = feed_title
    ET.SubElement(channel, "link").text = f"{base}/"
    ET.SubElement(channel, "description").text = (
        "Recorded Akashvani radio programs across all Kannada stations via Taranga."
    )
    ET.SubElement(channel, "language").text = "kn-IN" if lang == "kn" else "en-IN"
    ET.SubElement(channel, f"{{{ITUNES_NS}}}author").text = "Taranga"
    ET.SubElement(
        channel,
        f"{{{ITUNES_NS}}}image",
        {"href": f"{base}/static/icons/taranga-artwork.png?v=1"},
    )

    raw_rows: list[tuple[str, str, str, str, dict[str, Any]]] = []
    for st_meta, payload in station_payloads:
        station_id = str(st_meta.get("id") or "station")
        station_name = (
            str(st_meta.get("name_kn") or st_meta.get("name") or station_id)
            if lang == "kn"
            else str(st_meta.get("name") or st_meta.get("name_kn") or station_id)
        )
        for date_str, slots in iter_schedule_days(payload):
            for slot in slots:
                files = slot.get("archive_files")
                if not isinstance(files, list) or not files:
                    continue
                if tag and not _slot_matches_tag(slot, tag):
                    continue
                time_str = str(slot.get("time") or "00:00").strip()
                raw_rows.append((date_str, time_str, station_id, station_name, slot))

    # Deduplicate syndicated episodes by (syndicated_id, date, time).
    deduped: list[tuple[str, str, str, str, dict[str, Any], int]] = []
    syn_groups: dict[tuple[str, str, str], list[tuple[str, str, str, str, dict[str, Any]]]] = {}
    for row in raw_rows:
        date_str, time_str, st_id, _st_name, slot = row
        heading = slot.get("heading") if isinstance(slot.get("heading"), dict) else {}
        prog = slot.get("program") if isinstance(slot.get("program"), dict) else {}
        syn_id = str(slot.get("syndicated_id") or "").strip() or catalog.resolve_id(
            title_kn=str(heading.get("kn") or prog.get("kn") or ""),
            title_en=str(heading.get("en") or prog.get("en") or ""),
            configured_tag=str(slot.get("configured_program_tag") or ""),
        )
        if syn_id:
            syn_groups.setdefault((syn_id, date_str, time_str), []).append(row)
        else:
            deduped.append((*row, 1))

    for (syn_id, _d, _t), group in syn_groups.items():
        group.sort(
            key=lambda r: (
                0 if not r[4].get("fallback_station") else 1,
                catalog.station_rank(syn_id, r[2]),
            )
        )
        best = group[0]
        unique_stations = len({r[2] for r in group})
        deduped.append((*best, unique_stations))

    deduped.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    max_items = max(1, min(500, int(limit)))

    for date_str, time_str, station_id, station_name, slot, st_count in deduped[:max_items]:
        files = slot["archive_files"]
        first_rel = str(files[0]).lstrip("/")
        audio_url = f"{base}/archive/{quote(first_rel, safe='/')}"
        primary, secondary = _extract_slot_title(slot, lang)
        lower_rel = first_rel.lower()
        mime_type = (
            "audio/mp4"
            if lower_rel.endswith((".m4a", ".mp4", ".aac"))
            else ("audio/ogg" if lower_rel.endswith((".ogg", ".opus")) else "audio/mpeg")
        )

        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = f"{primary} · {station_name} ({date_str} {time_str})"
        desc_parts = [f"{station_name} · {date_str} {time_str}"]
        if st_count > 1:
            desc_parts.append(f"{st_count} stations")
        if secondary:
            desc_parts.append(secondary)
        if len(files) > 1:
            desc_parts.append(f"({len(files)} audio segments)")
        ET.SubElement(item, "description").text = " — ".join(desc_parts)
        ET.SubElement(item, "pubDate").text = _parse_slot_pubdate(date_str, time_str)
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = (
            f"taranga:all:{station_id}:{date_str}:{time_str}"
        )
        ET.SubElement(
            item,
            "enclosure",
            {"url": audio_url, "type": mime_type, "length": "0"},
        )

    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")


def build_stations_opml(
    stations: list[dict[str, Any]],
    *,
    base_url: str,
    lang: str = "kn",
) -> str:
    """Build an OPML 2.0 subscription file listing all station RSS feeds for one-tap podcast import."""
    base = base_url.rstrip("/")
    opml = ET.Element("opml", {"version": "2.0"})
    head = ET.SubElement(opml, "head")
    ET.SubElement(head, "title").text = "ತರಂಗ — ಎಲ್ಲಾ ನಿಲ್ದಾಣಗಳು" if lang == "kn" else "Taranga — All Stations"
    body = ET.SubElement(opml, "body")
    folder = ET.SubElement(body, "outline", {"text": "Taranga", "title": "Taranga"})
    for st in stations:
        st_id = str(st.get("id") or "").strip()
        if not st_id:
            continue
        name = (
            str(st.get("name_kn") or st.get("name") or st_id)
            if lang == "kn"
            else str(st.get("name") or st.get("name_kn") or st_id)
        )
        title = f"ತರಂಗ — {name}" if lang == "kn" else f"Taranga — {name}"
        ET.SubElement(
            folder,
            "outline",
            {
                "type": "rss",
                "text": title,
                "title": title,
                "xmlUrl": f"{base}/feeds/{st_id}.xml?lang={lang}",
                "htmlUrl": f"{base}/?station={st_id}",
            },
        )
    xml_bytes = ET.tostring(opml, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")
