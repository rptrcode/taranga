"""Protocol interfaces for the pipeline module (keeping PipelineService pure)."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Protocol

from .models import PipelineConfig


class PipelineConfigProviderProtocol(Protocol):
    """Live YAML configuration provider for `config/pipeline.yaml`."""

    def get_config(self) -> PipelineConfig: ...


class RemoteTransferProtocol(Protocol):
    """Remote OCI archive discovery & rsync transfer abstraction."""

    def get_remote_today(self, config: PipelineConfig) -> date: ...

    def list_remote_date_dirs(self, config: PipelineConfig) -> list[str]: ...

    def list_eligible_remote_files(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        min_age_minutes: int | None,
        stations: list[str],
    ) -> list[str]: ...

    def sync_day(
        self,
        config: PipelineConfig,
        *,
        remote_day_dir: str,
        local_day_dir: Path,
        rel_files: list[str] | None,
        apply: bool,
        keep_remote: bool,
        skip_existing: bool,
    ) -> list[Path]: ...

    def prune_empty_remote_day(self, config: PipelineConfig, *, remote_day_dir: str) -> bool: ...

    def sync_transcripts(
        self,
        config: PipelineConfig,
        *,
        local_transcripts_dir: Path,
        stations: list[str],
        apply: bool,
    ) -> list[Path]: ...

    def sync_pending_wavs(
        self,
        config: PipelineConfig,
        *,
        local_pending_wavs_dir: Path,
        wav_paths: list[Path] | None = None,
        apply: bool,
    ) -> list[Path]: ...


class AudioTranscoderProtocol(Protocol):
    """Audio-to-16kHz-mono-WAV transcoder abstraction for `prep`."""

    def convert_to_wav(
        self,
        src: Path,
        dst: Path,
        *,
        sample_rate: int,
        channels: int,
        start_sec: int | None = None,
        duration_sec: int | None = None,
    ) -> bool: ...


class ColabStageRunnerProtocol(Protocol):
    """Pluggable Colab GPU transcription stage (Step 13 `oci_colab`)."""

    def batch_limit(self) -> int: ...

    def run_colab(
        self,
        *,
        pending_wavs_dir: Path,
        transcripts_dir: Path,
        gpu: str | None,
        apply: bool,
        allow_t4_fallback: bool | None = None,
        batch_days: int | None = None,
        keep_wav: bool | None = None,
        stations: list[str] | None = None,
        date_mode: str = "all",
        dates: list[str] | None = None,
        last_days: int = 2,
        local_today: date | None = None,
        recombine_day_keys: list[tuple[str, str]] | None = None,
    ) -> dict[str, Any]: ...
