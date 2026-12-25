"""Unit tests for RSS 2.0 podcast feed generation (#42)."""
from __future__ import annotations

import xml.etree.ElementTree as ET

from app.modules.schedules.rss_feed import build_station_rss_xml


def _sample_payload() -> dict:
    return {
        "station": {"id": "AIR_Mysuru", "name": "Mysuru", "name_kn": "ಮೈಸೂರು"},
        "days": [
            {
                "date": "2026-12-24",
                "slots": [
                    {
                        "time": "06:30",
                        "program": {"kn": "ಚಿಂತನ", "en": "Chintana"},
                        "configured_program_tag": "ಚಿಂತನ",
                        "archive_files": ["Week52/241226/AIR_Mysuru/0630.mp3"],
                    },
                    {
                        "time": "19:45",
                        "program": {"kn": "ಚಿತ್ರಗೀತೆಗಳು", "en": "Film Songs"},
                        "configured_program_tag": "ಚಿತ್ರಗೀತೆಗಳು",
                        "archive_files": [],
                    },
                ],
            },
            {
                "date": "2026-12-25",
                "slots": [
                    {
                        "time": "13:00",
                        "program": {"kn": "ಪ್ರಗತಿ ಪಥ", "en": "Pragathi Patha"},
                        "configured_program_tag": "ಪ್ರಗತಿ ಪಥ",
                        "archive_files": ["Week52/251226/AIR_Mysuru/1300.mp3"],
                    },
                ],
            },
        ],
    }


def test_build_station_rss_xml_orders_newest_first_and_skips_unrecorded() -> None:
    xml_str = build_station_rss_xml(_sample_payload(), "https://taranga.example", lang="kn")
    root = ET.fromstring(xml_str)
    channel = root.find("channel")
    assert channel is not None
    items = channel.findall("item")
    assert len(items) == 2  # unrecorded 19:45 skipped
    assert "ಪ್ರಗತಿ ಪಥ" in (items[0].findtext("title") or "")
    assert "ಚಿಂತನ" in (items[1].findtext("title") or "")
    enclosure = items[0].find("enclosure")
    assert enclosure is not None
    assert enclosure.attrib["url"] == "https://taranga.example/archive/Week52/251226/AIR_Mysuru/1300.mp3"
    assert enclosure.attrib["type"] == "audio/mpeg"


def test_build_station_rss_xml_supports_lang_en_and_tag_filter() -> None:
    xml_str = build_station_rss_xml(
        _sample_payload(), "https://taranga.example", lang="en", tag="Chintana"
    )
    root = ET.fromstring(xml_str)
    items = root.findall("./channel/item")
    assert len(items) == 1
    assert "Chintana" in (items[0].findtext("title") or "")
