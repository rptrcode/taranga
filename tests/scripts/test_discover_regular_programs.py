"""Unit tests for scripts/discover_regular_programs.py."""
from __future__ import annotations

from pathlib import Path
import yaml

from scripts.discover_regular_programs import (
    apply_discoveries_to_yaml,
    discover_for_station,
    main,
)


def _write_day(
    station_dir: Path,
    ddmmyy: str,
    kn_lines: list[str],
    en_lines: list[str],
) -> None:
    (station_dir / f"{ddmmyy}_combined_clean_kannada.txt").write_text(
        "\n".join(kn_lines) + "\n", encoding="utf-8"
    )
    (station_dir / f"{ddmmyy}_combined_english.txt").write_text(
        "\n".join(en_lines) + "\n", encoding="utf-8"
    )


def test_discover_daily_and_skip_existing_and_noise(tmp_path: Path) -> None:
    transcripts_dir = tmp_path / "transcripts"
    station_dir = transcripts_dir / "AIR_Test"
    station_dir.mkdir(parents=True)
    regular_dir = tmp_path / "regular_programs"
    regular_dir.mkdir()

    # Pre-existing 06:30 slot should be skipped
    (regular_dir / "AIR_Test.yaml").write_text(
        yaml.safe_dump(
            {
                "station_id": "AIR_Test",
                "programs": [
                    {"time": "06:30", "title": {"kn": "ಚಿಂತನ", "en": "Chintana"}}
                ],
            },
            allow_unicode=True,
        ),
        encoding="utf-8",
    )

    # 5 distinct days (Mon-Fri: 01..05 Dec 2026)
    days = ["011226", "021226", "031226", "041226", "051226"]
    noise_titles = [
        "ವಿಶೇಷ ಸಂದರ್ಶನ ಎ",
        "ನಾಟಕ ಕಾರ್ಯಕ್ರಮ ಬಿ",
        "ಕೃಷಿ ಮಾಹಿತಿ ಸಿ",
        "ವಿಜ್ಞಾನ ಲೋಕ ಡಿ",
        "ಕ್ರೀಡಾ ವಾರ್ತೆ ಇ",
    ]
    for idx, d in enumerate(days):
        _write_day(
            station_dir,
            d,
            kn_lines=[
                "0630 ಚಿಂತನ ಕಾರ್ಯಕ್ರಮ.",
                "2030 ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು ಪ್ರಸಾರ.",
                f"1500 {noise_titles[idx]}.",
            ],
            en_lines=[
                "0630 Chintana program.",
                "2030 Hindi Film Songs.",
                f"1500 Special Show {idx}.",
            ],
        )

    found = discover_for_station(station_dir, regular_dir, min_days=3)
    assert len(found) == 1
    assert found[0].time == "20:30"
    assert found[0].kn_title == "ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು ಪ್ರಸಾರ"
    assert found[0].en_title == "Hindi Film Songs"
    assert found[0].days_filter is None  # appeared on 5 distinct weekdays


def test_apply_is_idempotent_and_dry_run_does_not_write(tmp_path: Path) -> None:
    transcripts_dir = tmp_path / "transcripts"
    station_dir = transcripts_dir / "AIR_New"
    station_dir.mkdir(parents=True)
    regular_dir = tmp_path / "regular_programs"
    regular_dir.mkdir()

    for d in ["011226", "021226", "031226"]:
        _write_day(
            station_dir,
            d,
            kn_lines=["2000 ಸಂಸತ್ ಸಮೀಕ್ಷೆ ಪ್ರಸಾರ."],
            en_lines=["2000 Parliament Review."],
        )

    # Dry-run should not create YAML
    rc = main(
        [
            "--transcripts-dir",
            str(transcripts_dir),
            "--regular-dir",
            str(regular_dir),
            "--min-days",
            "3",
        ]
    )
    assert rc == 0
    yaml_path = regular_dir / "AIR_New.yaml"
    assert not yaml_path.exists()

    # Apply should create YAML
    rc = main(
        [
            "--transcripts-dir",
            str(transcripts_dir),
            "--regular-dir",
            str(regular_dir),
            "--min-days",
            "3",
            "--apply",
        ]
    )
    assert rc == 0
    assert yaml_path.exists()
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert data["station_id"] == "AIR_New"
    assert len(data["programs"]) == 1
    assert data["programs"][0]["time"] == "20:00"

    # Re-running discover should find 0 new programs
    found_again = discover_for_station(station_dir, regular_dir, min_days=3)
    assert found_again == []
    apply_discoveries_to_yaml("AIR_New", found_again, regular_dir)
    data2 = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    assert len(data2["programs"]) == 1
