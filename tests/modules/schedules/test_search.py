"""Unit tests for cross-date / cross-station schedule search (#33)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.modules.schedules.service import SchedulesService


class _DummyCatalogProvider:
    def get_catalog(self) -> Any:
        return None

    def get_stations_manifest(self) -> list[dict[str, Any]]:
        return [
            {"id": "AIR_Mysuru", "name": "Mysuru", "name_kn": "ಮೈಸೂರು"},
            {"id": "AIR_Dharwad", "name": "Dharwad", "name_kn": "ಧಾರವಾಡ"},
        ]


class _DummyScheduleRepo:
    def __init__(self, root: Path) -> None:
        self._root = root

    def resolve_data_file(self, filename: str) -> Path | None:
        p = self._root / filename
        return p if p.exists() else None

    def read_station_summary(self, station_id: str) -> tuple[int, int] | None:
        return None


def test_search_schedules_matches_kn_en_rom_across_stations(tmp_path: Path) -> None:
    (tmp_path / "AIR_Mysuru.json").write_text(
        json.dumps(
            {
                "days": [
                    {
                        "date": "2026-12-24",
                        "slots": [
                            {
                                "time": "06:30",
                                "program": {"kn": "ಚಿಂತನ", "en": "Chintana", "rom": "chintana"},
                                "archive_files": ["a.mp3"],
                            },
                            {
                                "time": "19:45",
                                "program": {"kn": "ಚಿತ್ರಗೀತೆಗಳು", "en": "Film Songs", "rom": "chitragite"},
                                "archive_files": [],
                            },
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "AIR_Dharwad.json").write_text(
        json.dumps(
            {
                "days": [
                    {
                        "date": "2026-12-25",
                        "slots": [
                            {
                                "time": "06:30",
                                "program": {"kn": "ಚಿಂತನ ಪ್ರಸಾರವಾಗಲಿದೆ.", "en": "Chintana will be broadcast.", "rom": "chintana"},
                                "archive_files": ["b.mp3"],
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    svc = SchedulesService(
        catalog_provider=_DummyCatalogProvider(),  # type: ignore[arg-type]
        transcript_repository=None,  # type: ignore[arg-type]
        schedule_data_repository=_DummyScheduleRepo(tmp_path),  # type: ignore[arg-type]
    )

    hits = svc.search_schedules("ಚಿಂತನ")
    assert len(hits) == 2
    # Newest first (Dharwad 2026-12-25 before Mysuru 2026-12-24)
    assert hits[0]["station_id"] == "AIR_Dharwad"
    assert hits[0]["kn"] == "ಚಿಂತನ"  # normalized
    assert hits[1]["station_id"] == "AIR_Mysuru"

    # Unrecorded slot excluded by default, included with recorded_only=False
    assert svc.search_schedules("chitragite") == []
    all_hits = svc.search_schedules("chitragite", recorded_only=False)
    assert len(all_hits) == 1
    assert all_hits[0]["time"] == "19:45"

    # Station filter works
    mysuru_only = svc.search_schedules("Chintana", station_id="AIR_Mysuru")
    assert len(mysuru_only) == 1
    assert mysuru_only[0]["station_id"] == "AIR_Mysuru"
