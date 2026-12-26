"""Built-in default UI settings and reset policy for the settings module."""

from __future__ import annotations

# Built-in fallback defaults before ui_settings.yaml and SQLite user_settings overrides.
DEFAULT_SETTINGS: dict[str, str] = {
    "theme": "dark",
    "font_size": "125",
    "ui_font_family": "system",
    "font_color": "indigo",
    "heading_weight": "normal",
    "heading_size": "medium",
    "subheading_size": "medium",
    "default_station": "mysuru",
    "controls_position": "right",
    "controls_visibility": "autoshow",
    "station_name_language": "kannada",
    "default_player_mode": "bottom",
    "carousel_theme": "aurora",
    "carousel_height_preset": "compact",
    "carousel_direction": "horizontal",
    "carousel_height_pct": "30",
    "card_title_max_chars": "60",
    "card_subheading_max_chars": "140",
    "card_title_max_lines": "2",
    "card_subheading_max_lines": "3",
    "quick_controls_auto_hide_seconds": "10",
    "quick_controls_toast_seconds": "5",
    "player_seek_step_seconds": "30",
    "auto_seek_enabled": "true",
    "sleep_timer_presets_minutes": "30,60,90",
    "playback_speed_presets": "0.8,0.9,1,1.15,1.25,1.5",
    "default_playback_speed": "1",
    "catchup_autoplay_default": "true",
    "recently_played_max_items": "20",
    "live_switch_tone_tune": "akashvani",
    "live_switch_tone_style": "pa",
    "live_switch_tone_duration": "1.3",
    "live_switch_tone_volume": "0.28",
    "ui_transition_style": "unfold",
    "ui_transition_seconds": "3.0",
    "show_english_text": "false",
    "default_archived_only": "false",
    "default_search_all_stations": "false",
    "hidden_tags": "[]",
    "tag_display_order": "[]",
}

# Guest tag visibility is intentionally preserved when admins reset display preferences.
PRESERVED_ON_RESET_KEYS: frozenset[str] = frozenset({"hidden_tags"})
