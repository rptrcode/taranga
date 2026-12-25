"""Pure RSS 2.0 + iTunes podcast XML builder for Taranga recorded station & program feeds."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from typing import Any
from urllib.parse import quote
import xml.etree.ElementTree as ET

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

    # Collect recorded episodes newest-first
    days = payload.get("days") if isinstance(payload.get("days"), list) else []
    collected: list[tuple[str, str, dict[str, Any]]] = []
    for day in days:
        if not isinstance(day, dict):
            continue
        date_str = str(day.get("date") or "").strip()
        if not date_str:
            continue
        slots = day.get("slots") if isinstance(day.get("slots"), list) else []
        for slot in slots:
            if not isinstance(slot, dict):
                continue
            files = slot.get("archive_files")
            if not isinstance(files, list) or not files:
                continue
            if tag and not _slot_matches_tag(slot, tag):
                continue
            time_str = str(slot.get("time") or "00:00").strip()
            collected.append((date_str, time_str, slot))

    collected.sort(key=lambda row: (row[0], row[1]), reverse=True)
    max_items = max(1, min(200, int(limit)))

    for date_str, time_str, slot in collected[:max_items]:
        files = slot["archive_files"]
        first_rel = str(files[0]).lstrip("/")
        audio_url = f"{base}/archive/{quote(first_rel, safe='/')}"
        primary, secondary = _extract_slot_title(slot, lang)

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
            f"taranga:{station_id}:{date_str}:{time_str}:{first_rel}"
        )
        ET.SubElement(
            item,
            "enclosure",
            {"url": audio_url, "type": "audio/mpeg", "length": "0"},
        )

    xml_bytes = ET.tostring(rss, encoding="utf-8", xml_declaration=True)
    return xml_bytes.decode("utf-8")
