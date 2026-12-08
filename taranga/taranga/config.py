"""Unified configuration loader for Taranga, WAV Converter, and Schedule Extractor."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_FILENAME = "config.json"
DEFAULT_SCHEDULE_PATH = Path("schedule.json")
DEFAULT_ARCHIVE_DIR = Path("fm_archive")
DEFAULT_WAV_INPUT_DIR = Path(".")
DEFAULT_REMOTE_SSH_HOST = "colorcode-vm"
DEFAULT_REMOTE_ARCHIVE_DIR = "/data/hdd/code/scraper/fm_archive"


@dataclass(frozen=True)
class OrganizerConfig:
    """Resolved runtime configuration for FM archive organization."""

    archive_dir: Path = DEFAULT_ARCHIVE_DIR
    output_dir: Path | None = None
    schedule_path: Path = DEFAULT_SCHEDULE_PATH
    tolerance_sec: float = 2.0
    min_remainder_sec: float = 5.0
    bitrate: str = "192k"
    sample_rate: int = 44100
    channels: int = 2
    allow_warnings: bool = True
    json_report: Path | None = None
    stations: tuple[str, ...] = ()

    @property
    def resolved_output_dir(self) -> Path:
        return self.output_dir if self.output_dir is not None else self.archive_dir / "organized"


@dataclass(frozen=True)
class WavConverterConfig:
    """Resolved runtime configuration for MP3-to-WAV conversion."""

    input_dir: Path = DEFAULT_WAV_INPUT_DIR
    output_dir: Path | None = None
    sample_rate: int = 16000
    channels: int = 1
    recursive: bool = False

    @property
    def resolved_output_dir(self) -> Path:
        return self.output_dir if self.output_dir is not None else self.input_dir / "wav"


@dataclass(frozen=True)
class RemotePullConfig:
    """Resolved runtime configuration for pulling previous-day archives from OCI Ampere."""

    ssh_host: str = DEFAULT_REMOTE_SSH_HOST
    remote_archive_dir: str = DEFAULT_REMOTE_ARCHIVE_DIR
    local_archive_dir: Path | None = None
    delete_remote: bool = True
    normalize_weekday_dir: bool = True
    verify_checksum: bool = False
    bwlimit_kbps: int | None = None


@dataclass(frozen=True)
class AppConfig:
    """Top-level unified configuration for all FM tools."""

    organizer: OrganizerConfig = field(default_factory=OrganizerConfig)
    wav_converter: WavConverterConfig = field(default_factory=WavConverterConfig)
    schedule_extractor: dict[str, Any] = field(default_factory=dict)
    remote_pull: RemotePullConfig = field(default_factory=RemotePullConfig)


def _resolve_path(raw: str | None, base_dir: Path) -> Path | None:
    if raw is None or str(raw).strip() == "":
        return None
    p = Path(str(raw)).expanduser()
    return p if p.is_absolute() else (base_dir / p).resolve()


def _parse_organizer_config(raw: dict[str, Any], base_dir: Path) -> OrganizerConfig:
    archive_dir = _resolve_path(raw.get("archive_dir"), base_dir)
    if archive_dir is None:
        archive_dir = (base_dir / DEFAULT_ARCHIVE_DIR).resolve()

    schedule_path = _resolve_path(raw.get("schedule_path"), base_dir)
    if schedule_path is None:
        schedule_path = (base_dir / DEFAULT_SCHEDULE_PATH).resolve()

    output_dir = _resolve_path(raw.get("output_dir"), base_dir)
    json_report = _resolve_path(raw.get("json_report"), base_dir)
    raw_stations = raw.get("stations") or []
    if isinstance(raw_stations, str):
        stations = tuple(s.strip() for s in raw_stations.split(",") if s.strip())
    else:
        stations = tuple(str(s).strip() for s in raw_stations if str(s).strip())

    return OrganizerConfig(
        archive_dir=archive_dir,
        output_dir=output_dir,
        schedule_path=schedule_path,
        tolerance_sec=float(raw.get("tolerance_sec", 2.0)),
        min_remainder_sec=float(raw.get("min_remainder_sec", 5.0)),
        bitrate=str(raw.get("bitrate", "192k")),
        sample_rate=int(raw.get("sample_rate", 44100)),
        channels=int(raw.get("channels", 2)),
        allow_warnings=bool(raw.get("allow_warnings", True)),
        json_report=json_report,
        stations=stations,
    )


def _parse_wav_converter_config(raw: dict[str, Any], base_dir: Path) -> WavConverterConfig:
    input_dir = _resolve_path(raw.get("input_dir"), base_dir)
    if input_dir is None:
        input_dir = base_dir.resolve()

    output_dir = _resolve_path(raw.get("output_dir"), base_dir)

    return WavConverterConfig(
        input_dir=input_dir,
        output_dir=output_dir,
        sample_rate=int(raw.get("sample_rate", 16000)),
        channels=int(raw.get("channels", 1)),
        recursive=bool(raw.get("recursive", False)),
    )


def _parse_remote_pull_config(raw: dict[str, Any], base_dir: Path) -> RemotePullConfig:
    ssh_host = str(raw.get("ssh_host") or DEFAULT_REMOTE_SSH_HOST).strip()
    remote_dir = str(raw.get("remote_archive_dir") or DEFAULT_REMOTE_ARCHIVE_DIR).strip()
    local_dir = _resolve_path(raw.get("local_archive_dir"), base_dir)
    raw_bw = raw.get("bwlimit_kbps")
    bwlimit_kbps = int(raw_bw) if raw_bw is not None and str(raw_bw).strip() != "" else None
    return RemotePullConfig(
        ssh_host=ssh_host,
        remote_archive_dir=remote_dir,
        local_archive_dir=local_dir,
        delete_remote=bool(raw.get("delete_remote", True)),
        normalize_weekday_dir=bool(raw.get("normalize_weekday_dir", True)),
        verify_checksum=bool(raw.get("verify_checksum", False)),
        bwlimit_kbps=bwlimit_kbps,
    )


def _parse_schedule_extractor_config(raw: dict[str, Any], base_dir: Path) -> dict[str, Any]:
    resolved = dict(raw)
    for key in ("input_dir", "input_file", "output_json", "output_web_dir"):
        val = resolved.get(key)
        if isinstance(val, str) and val.strip():
            resolved_path = _resolve_path(val, base_dir)
            if resolved_path is not None:
                resolved[key] = str(resolved_path)
    return resolved


def find_default_config_path() -> Path | None:
    """Locate config.json in CWD, package root, or repository root."""
    candidates = (
        Path.cwd() / DEFAULT_CONFIG_FILENAME,
        Path(__file__).resolve().parent.parent / DEFAULT_CONFIG_FILENAME,
        Path(__file__).resolve().parent.parent.parent / DEFAULT_CONFIG_FILENAME,
    )
    for cand in candidates:
        if cand.is_file():
            return cand.resolve()
    return None


def load_app_config(config_path: Path | None = None) -> AppConfig:
    """Load unified AppConfig from JSON, or return defaults if no config file is found.

    If `config_path` is explicitly provided and missing, raises FileNotFoundError.
    If `config_path` is None, checks `./config.json`, then package/repo root `config.json`.
    Relative paths inside the config file are resolved relative to its parent directory.
    """
    if config_path is not None:
        if not config_path.is_file():
            raise FileNotFoundError(f"Config file not found: {config_path}")
        resolved_cfg = config_path.resolve()
    else:
        found = find_default_config_path()
        if found is None:
            cwd = Path.cwd().resolve()
            return AppConfig(
                organizer=OrganizerConfig(
                    archive_dir=(cwd / DEFAULT_ARCHIVE_DIR).resolve(),
                    schedule_path=(cwd / DEFAULT_SCHEDULE_PATH).resolve(),
                ),
                wav_converter=WavConverterConfig(input_dir=cwd),
                schedule_extractor={},
            )
        resolved_cfg = found

    raw_data: dict[str, Any] = json.loads(resolved_cfg.read_text(encoding="utf-8"))
    base_dir = resolved_cfg.parent

    org_raw = raw_data.get("organizer", {})
    wav_raw = raw_data.get("wav_converter", {})
    pull_raw = raw_data.get("remote_pull", {})
    if isinstance(raw_data.get("schedule_extractor"), dict):
        sched_raw = raw_data["schedule_extractor"]
    elif "hour_patterns" in raw_data or "hour_tokens" in raw_data:
        sched_raw = raw_data
    else:
        sched_raw = {}

    return AppConfig(
        organizer=_parse_organizer_config(org_raw if isinstance(org_raw, dict) else {}, base_dir),
        wav_converter=_parse_wav_converter_config(
            wav_raw if isinstance(wav_raw, dict) else {}, base_dir
        ),
        schedule_extractor=_parse_schedule_extractor_config(
            sched_raw if isinstance(sched_raw, dict) else {}, base_dir
        ),
        remote_pull=_parse_remote_pull_config(
            pull_raw if isinstance(pull_raw, dict) else {}, base_dir
        ),
    )


def load_config(config_path: Path | None = None) -> OrganizerConfig:
    """Return the organizer section of the unified configuration."""
    return load_app_config(config_path).organizer
