"""Unit tests for app/modules/schedules/title_normalizer.py."""
from __future__ import annotations

from app.modules.schedules.title_normalizer import (
    normalize_program_title,
    normalize_schedule_payload,
)


def test_normalize_kannada_broadcast_tense_phrases() -> None:
    assert (
        normalize_program_title("ಎವಿಪ್ರಕಾಶ್ ಅವರ ವೇಣುವಾದನಾ ಪ್ರಸಾರವಾಗಲಿದೆ.", "kn")
        == "ಎವಿಪ್ರಕಾಶ್ ಅವರ ವೇಣುವಾದನಾ"
    )
    assert (
        normalize_program_title("ಚಿತ್ರಗೀತೆಗಳು ಪ್ರಸಾರವಾಯಿತು.", "kn")
        == "ಚಿತ್ರಗೀತೆಗಳು"
    )
    assert (
        normalize_program_title("ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ ಆಲಿಸಬಹುದು.", "kn")
        == "ಕರ್ನಾಟಕ ಶಾಸ್ತ್ರೀಯ ಸಂಗೀತ"
    )


def test_normalize_english_broadcast_tense_phrases() -> None:
    assert (
        normalize_program_title("Film Songs will be broadcast.", "en")
        == "Film Songs"
    )
    assert (
        normalize_program_title("Carnatic Classical Music was broadcast.", "en")
        == "Carnatic Classical Music"
    )
    assert (
        normalize_program_title("You can listen to Devotional Songs.", "en")
        == "Devotional Songs"
    )


def test_normalize_never_returns_empty_string() -> None:
    assert normalize_program_title("ಪ್ರಸಾರವಾಗಲಿದೆ.", "kn") == "ಪ್ರಸಾರವಾಗಲಿದೆ."
    assert normalize_program_title("will be broadcast.", "en") == "will be broadcast."


def test_normalize_schedule_payload_updates_slots() -> None:
    payload = {
        "station_id": "AIR_Mysuru",
        "days": [
            {
                "date": "2026-12-25",
                "slots": [
                    {
                        "time": "19:45",
                        "kn": "ಚಿತ್ರಗೀತೆಗಳು ಪ್ರಸಾರವಾಗಲಿದೆ.",
                        "en": "Film Songs will be broadcast.",
                    }
                ],
            }
        ],
    }
    normalized = normalize_schedule_payload(payload)
    slot = normalized["days"][0]["slots"][0]
    assert slot["kn"] == "ಚಿತ್ರಗೀತೆಗಳು"
    assert slot["en"] == "Film Songs"


def test_normalize_schedule_payload_splits_inline_heading_and_subheading() -> None:
    payload = {
        "station_id": "AIR_Dharwad",
        "days": {
            "2026-12-28": {
                "slots": [
                    {
                        "time": "12:05",
                        "program": {
                            "kn": "ವನಿತಾ ವಿಹಾರ\nಲೇಖಕಿ ವಿದ್ಯಾಶಿರಹಟ್ಟಿ ಪ್ರಸಾರವಾಗಲಿದೆ.",
                            "en": "Vanita Vihara\nVidya Shirahatti will be broadcast.",
                        },
                    }
                ]
            }
        },
    }
    normalized = normalize_schedule_payload(payload)
    slot = normalized["days"]["2026-12-28"]["slots"][0]
    assert slot["heading"] == {"kn": "ವನಿತಾ ವಿಹಾರ", "en": "Vanita Vihara"}
    assert slot["subheading"] == {"kn": "ಲೇಖಕಿ ವಿದ್ಯಾಶಿರಹಟ್ಟಿ", "en": "Vidya Shirahatti"}
