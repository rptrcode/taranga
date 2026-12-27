"""Application configuration, path resolution, and YAML config loading for Taranga."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import os
from pathlib import Path
from typing import Any

import yaml

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8069
_LOG = logging.getLogger(__name__)
_YAML_EXTENSIONS = {".yaml", ".yml"}


@dataclass(frozen=True)
class AppConfig:
    """Immutable runtime configuration for the Taranga web application."""

    web_dir: Path
    archive_dir: Path
    transcripts_dir: Path
    db_path: Path
    config_path: Path
    station_config_path: Path
    program_headings_path: Path
    ui_settings_path: Path
    carousel_topics_path: Path = Path("config/carousel_topics.yaml")
    tag_translations_path: Path = Path("config/tag_translations.yaml")
    ui_strings_path: Path = Path("config/ui_strings.yaml")
    telegram_config_path: Path = Path("config/telegram.yaml")
    sync_jobs_config_path: Path = Path("config/sync_jobs.yaml")
    pipeline_config_path: Path = Path("config/pipeline.yaml")
    oci_config_path: Path = Path("config/oci.yaml")
    reminders_config_path: Path = Path("config/reminders.yaml")
    transcript_search_config_path: Path = Path("config/transcript_search.yaml")
    regular_programs_config_path: Path = Path("config/regular_programs.yaml")
    regular_programs_dir: Path = Path("config/regular_programs")
    state_dir: Path = Path("web/state")
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT

    @classmethod
    def from_env(
        cls,
        *,
        base_dir: Path | None = None,
        web_dir: Path | None = None,
        archive_dir: Path | None = None,
        transcripts_dir: Path | None = None,
        db_path: Path | None = None,
        state_dir: Path | None = None,
        config_path: Path | None = None,
        station_config_path: Path | None = None,
        program_headings_path: Path | None = None,
        ui_settings_path: Path | None = None,
        carousel_topics_path: Path | None = None,
        tag_translations_path: Path | None = None,
        ui_strings_path: Path | None = None,
        telegram_config_path: Path | None = None,
        sync_jobs_config_path: Path | None = None,
        pipeline_config_path: Path | None = None,
        oci_config_path: Path | None = None,
        reminders_config_path: Path | None = None,
        transcript_search_config_path: Path | None = None,
        regular_programs_config_path: Path | None = None,
        regular_programs_dir: Path | None = None,
        host: str | None = None,
        port: int | None = None,
    ) -> AppConfig:
        """Build configuration from explicit overrides, environment variables, app.yaml, or defaults."""
        root = (base_dir or Path.cwd()).resolve()
        config_dir = root / "config"
        resolved_cfg = _resolve_path(config_path, "TARANGA_CONFIG_PATH", config_dir / "app.yaml")
        app_yaml = load_yaml_mapping(resolved_cfg)
        yaml_server = app_yaml.get("server") if isinstance(app_yaml.get("server"), dict) else {}
        yaml_paths = app_yaml.get("paths") if isinstance(app_yaml.get("paths"), dict) else {}
        yaml_extractor = (
            app_yaml.get("schedule_extractor")
            if isinstance(app_yaml.get("schedule_extractor"), dict)
            else {}
        )

        resolved_web = _resolve_path(
            web_dir,
            "TARANGA_WEB_DIR",
            _resolve_yaml_path(yaml_paths.get("web_dir"), root, root / "web"),
        )
        resolved_archive = _resolve_path(
            archive_dir,
            "TARANGA_ARCHIVE_DIR",
            _resolve_yaml_path(yaml_paths.get("archive_dir"), root, root / "fm_archive"),
        )
        raw_yaml_transcripts = yaml_paths.get("transcripts_dir") or yaml_extractor.get("input_dir")
        resolved_transcripts = _resolve_path(
            transcripts_dir,
            "TARANGA_TRANSCRIPTS_DIR",
            _resolve_yaml_path(raw_yaml_transcripts, root, root / "transcripts"),
        )
        resolved_db = _resolve_path(
            db_path,
            "TARANGA_DB_PATH",
            _resolve_yaml_path(yaml_paths.get("db_path"), root, resolved_web / "tags.db"),
        )
        resolved_state_dir = _resolve_path(
            state_dir,
            "TARANGA_STATE_DIR",
            _resolve_yaml_path(yaml_paths.get("state_dir"), root, resolved_web / "state"),
        )
        resolved_station_cfg = _resolve_path(
            station_config_path,
            "TARANGA_STATION_CONFIG_PATH",
            config_dir / "stations.yaml",
        )
        resolved_headings_cfg = _resolve_path(
            program_headings_path,
            "TARANGA_PROGRAM_HEADINGS_PATH",
            config_dir / "program_headings.yaml",
        )
        resolved_ui_settings = _resolve_path(
            ui_settings_path,
            "TARANGA_UI_SETTINGS_PATH",
            config_dir / "ui_settings.yaml",
        )
        resolved_carousel_topics = _resolve_path(
            carousel_topics_path,
            "TARANGA_CAROUSEL_TOPICS_PATH",
            config_dir / "carousel_topics.yaml",
        )
        resolved_tag_translations = _resolve_path(
            tag_translations_path,
            "TARANGA_TAG_TRANSLATIONS_PATH",
            config_dir / "tag_translations.yaml",
        )
        resolved_ui_strings = _resolve_path(
            ui_strings_path,
            "TARANGA_UI_STRINGS_PATH",
            config_dir / "ui_strings.yaml",
        )
        resolved_telegram_cfg = _resolve_path(
            telegram_config_path,
            "TARANGA_TELEGRAM_CONFIG_PATH",
            config_dir / "telegram.yaml",
        )
        resolved_sync_jobs_cfg = _resolve_path(
            sync_jobs_config_path,
            "TARANGA_SYNC_JOBS_CONFIG_PATH",
            config_dir / "sync_jobs.yaml",
        )
        resolved_pipeline_cfg = _resolve_path(
            pipeline_config_path,
            "TARANGA_PIPELINE_CONFIG_PATH",
            config_dir / "pipeline.yaml",
        )
        resolved_oci_cfg = _resolve_path(
            oci_config_path,
            "TARANGA_OCI_CONFIG_PATH",
            config_dir / "oci.yaml",
        )
        resolved_reminders_cfg = _resolve_path(
            reminders_config_path,
            "TARANGA_REMINDERS_CONFIG_PATH",
            config_dir / "reminders.yaml",
        )
        resolved_transcript_search_cfg = _resolve_path(
            transcript_search_config_path,
            "TARANGA_TRANSCRIPT_SEARCH_CONFIG_PATH",
            config_dir / "transcript_search.yaml",
        )
        resolved_regular_programs_cfg = _resolve_path(
            regular_programs_config_path,
            "TARANGA_REGULAR_PROGRAMS_CONFIG_PATH",
            config_dir / "regular_programs.yaml",
        )
        resolved_regular_programs_dir = _resolve_path(
            regular_programs_dir,
            "TARANGA_REGULAR_PROGRAMS_DIR",
            config_dir / "regular_programs",
        )
        yaml_host = str(yaml_server.get("host") or "").strip() or DEFAULT_HOST
        yaml_port = _parse_port(yaml_server.get("port"), DEFAULT_PORT)
        resolved_host = host or os.environ.get("TARANGA_HOST") or yaml_host
        resolved_port = (
            port
            if port is not None
            else _parse_port(os.environ.get("TARANGA_PORT"), yaml_port)
        )

        return cls(
            web_dir=resolved_web,
            archive_dir=resolved_archive,
            transcripts_dir=resolved_transcripts,
            db_path=resolved_db,
            config_path=resolved_cfg,
            station_config_path=resolved_station_cfg,
            program_headings_path=resolved_headings_cfg,
            ui_settings_path=resolved_ui_settings,
            carousel_topics_path=resolved_carousel_topics,
            tag_translations_path=resolved_tag_translations,
            ui_strings_path=resolved_ui_strings,
            telegram_config_path=resolved_telegram_cfg,
            sync_jobs_config_path=resolved_sync_jobs_cfg,
            pipeline_config_path=resolved_pipeline_cfg,
            oci_config_path=resolved_oci_cfg,
            reminders_config_path=resolved_reminders_cfg,
            transcript_search_config_path=resolved_transcript_search_cfg,
            regular_programs_config_path=resolved_regular_programs_cfg,
            regular_programs_dir=resolved_regular_programs_dir,
            state_dir=resolved_state_dir,
            host=resolved_host,
            port=resolved_port,
        )


def load_yaml_mapping(path: Path) -> dict[str, Any]:
    """Load a user-configurable YAML mapping (.yaml/.yml); return empty dict if absent or invalid."""
    resolved = Path(path)
    if not resolved.is_file():
        return {}
    if resolved.suffix.lower() not in _YAML_EXTENSIONS:
        _LOG.warning("Ignoring non-YAML config path %s (user configs must be .yaml/.yml)", resolved)
        return {}
    try:
        loaded = yaml.safe_load(resolved.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        _LOG.warning("Failed to parse YAML config at %s: %s", resolved, exc)
        return {}
    return loaded if isinstance(loaded, dict) else {}


def _resolve_yaml_path(raw: Any, base_dir: Path, default: Path) -> Path:
    if not raw or not isinstance(raw, str):
        return default
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = base_dir / candidate
    return candidate.resolve()


def _parse_port(raw: Any, fallback: int) -> int:
    if raw is None or raw == "":
        return fallback
    try:
        parsed = int(raw)
        return parsed if 1 <= parsed <= 65535 else fallback
    except (TypeError, ValueError):
        return fallback


def _resolve_path(explicit: Path | None, env_var: str, default: Path) -> Path:
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    env_val = os.environ.get(env_var)
    if env_val:
        return Path(env_val).expanduser().resolve()
    return default.expanduser().resolve()
