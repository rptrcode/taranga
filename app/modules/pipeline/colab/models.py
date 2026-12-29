"""Domain models and live YAML config provider for Colab GPU & OCI automation (Step 13)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import load_yaml_mapping

_VALID_GPUS = ("A100", "L4", "T4", "V100")


@dataclass(frozen=True)
class OciColabConfig:
    """Resolved live YAML configuration from `config/oci.yaml` (never contains secrets)."""

    cli_binary: str = "colab"
    default_gpu: str = "T4"
    allow_t4_fallback: bool = False
    provision_retries: int = 5
    provision_retry_wait_sec: int = 120
    batch_days: int = 5
    max_batch_wavs: int = 3
    upload_retries: int = 3
    upload_retry_wait_sec: int = 10
    heartbeat_interval_sec: float = 60.0
    exec_silence_timeout_sec: float = 900.0
    cmd_timeout_sec: float = 600.0
    stop_timeout_sec: float = 60.0
    stop_retries: int = 3
    idle_reaper_grace_sec: float = 300.0
    max_session_runtime_sec: float = 10800.0
    keep_wav: bool = False
    session_prefix: str = "taranga"
    pipeline_script: Path = Path("colab/daily_merged_pipeline.py")
    install_packages: tuple[str, ...] = (
        "transformers",
        "librosa",
        "soundfile",
        "accelerate",
        "bitsandbytes",
        "pyyaml",
        "vllm",
    )
    oci_ssh_host: str = "colorcode-vm"
    oci_remote_dir: str = "/data/hdd/code/scraper/taranga"
    window_start_hour: int = 0
    window_end_hour: int = 5
    lock_file: str = "/tmp/taranga-oci-overnight.lock"


@dataclass(frozen=True)
class ColabBatch:
    """A single upload/transcribe/download batch of pending 16kHz WAV files."""

    index: int
    day_keys: tuple[tuple[str, str], ...]
    wav_items: tuple[tuple[str, Path], ...]

    @property
    def dates(self) -> list[str]:
        return sorted({ddmm for _st, ddmm in self.day_keys if ddmm and ddmm != "undated"})

    @property
    def stations(self) -> list[str]:
        return sorted({st for st, _ddmm in self.day_keys})


@dataclass
class ColabRunSummary:
    """Execution summary returned by `ColabCliStageRunner.run_colab()`."""

    status: str
    apply: bool
    gpu_candidates: list[str]
    selected_gpu: str | None = None
    pending_wavs: int = 0
    batches_planned: int = 0
    batches_completed: int = 0
    transcripts_written: int = 0
    wavs_cleaned: int = 0
    transcripts_dir: str = ""
    batch_details: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "apply": self.apply,
            "gpu_candidates": list(self.gpu_candidates),
            "selected_gpu": self.selected_gpu,
            "pending_wavs": self.pending_wavs,
            "batches_planned": self.batches_planned,
            "batches_completed": self.batches_completed,
            "transcripts_written": self.transcripts_written,
            "wavs_cleaned": self.wavs_cleaned,
            "transcripts_dir": self.transcripts_dir,
            "batch_details": list(self.batch_details),
        }


def parse_gpu_preferences(gpu_spec: str | None, *, allow_t4_fallback: bool = False) -> list[str]:
    """Parse a comma-separated GPU preference string (e.g. `'L4'` or `'L4,T4'`)."""
    raw = (gpu_spec or "T4").strip()
    candidates: list[str] = []
    for part in raw.split(","):
        token = part.strip().upper()
        if not token:
            continue
        if token == "AUTO":
            for g in ("L4", "T4"):
                if g not in candidates:
                    candidates.append(g)
            continue
        if token in _VALID_GPUS and token not in candidates:
            candidates.append(token)
    if not candidates:
        candidates = ["T4"]
    if allow_t4_fallback and "T4" not in candidates:
        candidates.append("T4")
    return candidates


class YamlOciConfigProvider:
    """Live `mtime`-cached loader for `config/oci.yaml`."""

    def __init__(self, config_path: Path, *, project_root: Path | None = None) -> None:
        self._path = Path(config_path)
        self._root = (project_root or self._path.resolve().parent.parent).resolve()
        self._cached_mtime: float | None = None
        self._cached: OciColabConfig | None = None

    def get_config(self) -> OciColabConfig:
        mtime = self._path.stat().st_mtime if self._path.is_file() else -1.0
        if self._cached is not None and self._cached_mtime == mtime:
            return self._cached

        raw = load_yaml_mapping(self._path)
        colab = raw.get("colab") if isinstance(raw.get("colab"), dict) else {}
        oci = raw.get("oci") if isinstance(raw.get("oci"), dict) else {}

        script_raw = str(colab.get("pipeline_script") or "colab/daily_merged_pipeline.py").strip()
        script_path = Path(script_raw).expanduser()
        if not script_path.is_absolute():
            script_path = (self._root / script_path).resolve()

        pkgs_raw = colab.get("install_packages")
        pkgs = (
            tuple(str(p).strip() for p in pkgs_raw if str(p).strip())
            if isinstance(pkgs_raw, list)
            else OciColabConfig.install_packages
        )

        hb_raw = colab.get("heartbeat_interval_sec")
        hb_sec = max(0.0, float(hb_raw)) if hb_raw is not None else 60.0
        exec_silence_raw = colab.get("exec_silence_timeout_sec")
        exec_silence_sec = max(0.0, float(exec_silence_raw)) if exec_silence_raw is not None else 900.0
        cmd_timeout_raw = colab.get("cmd_timeout_sec")
        cmd_timeout_sec = max(0.0, float(cmd_timeout_raw)) if cmd_timeout_raw is not None else 600.0
        stop_timeout_raw = colab.get("stop_timeout_sec")
        stop_timeout_sec = max(5.0, float(stop_timeout_raw)) if stop_timeout_raw is not None else 60.0
        stop_retries_raw = colab.get("stop_retries")
        stop_retries = max(1, int(stop_retries_raw)) if stop_retries_raw is not None else 3
        idle_grace_raw = colab.get("idle_reaper_grace_sec")
        idle_grace_sec = max(0.0, float(idle_grace_raw)) if idle_grace_raw is not None else 300.0
        max_rt_raw = colab.get("max_session_runtime_sec")
        max_rt_sec = max(0.0, float(max_rt_raw)) if max_rt_raw is not None else 10800.0

        cfg = OciColabConfig(
            cli_binary=str(colab.get("cli_binary") or "colab").strip() or "colab",
            default_gpu=str(colab.get("default_gpu") or "T4").strip() or "T4",
            allow_t4_fallback=bool(colab.get("allow_t4_fallback", False)),
            provision_retries=max(0, int(colab.get("provision_retries") if colab.get("provision_retries") is not None else 5)),
            provision_retry_wait_sec=max(0, int(colab.get("provision_retry_wait_sec") if colab.get("provision_retry_wait_sec") is not None else 120)),
            batch_days=max(1, int(colab.get("batch_days") or 5)),
            max_batch_wavs=max(1, int(colab.get("max_batch_wavs") or 3)),
            upload_retries=max(0, int(colab.get("upload_retries") if colab.get("upload_retries") is not None else 3)),
            upload_retry_wait_sec=max(0, int(colab.get("upload_retry_wait_sec") if colab.get("upload_retry_wait_sec") is not None else 10)),
            heartbeat_interval_sec=hb_sec,
            exec_silence_timeout_sec=exec_silence_sec,
            cmd_timeout_sec=cmd_timeout_sec,
            stop_timeout_sec=stop_timeout_sec,
            stop_retries=stop_retries,
            idle_reaper_grace_sec=idle_grace_sec,
            max_session_runtime_sec=max_rt_sec,
            keep_wav=bool(colab.get("keep_wav", False)),
            session_prefix=str(colab.get("session_prefix") or "taranga").strip() or "taranga",
            pipeline_script=script_path,
            install_packages=pkgs,
            oci_ssh_host=str(oci.get("ssh_host") or "colorcode-vm").strip() or "colorcode-vm",
            oci_remote_dir=str(oci.get("remote_dir") or "/data/hdd/code/scraper/taranga").strip(),
            window_start_hour=max(0, min(23, int(oci.get("window_start_hour") or 0))),
            window_end_hour=max(0, min(23, int(oci.get("window_end_hour") or 5))),
            lock_file=str(oci.get("lock_file") or "/tmp/taranga-oci-overnight.lock").strip(),
        )
        self._cached_mtime = mtime
        self._cached = cfg
        return cfg
