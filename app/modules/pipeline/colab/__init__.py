"""Colab GPU transcription & OCI automation subpackage (`app/modules/pipeline/colab/`)."""

from .batcher import (
    build_colab_batches,
    discover_pending_wavs,
    extract_ddmmyy,
    pack_batch_bundle,
    unpack_batch_results,
)
from .lease import (
    ColabSessionLease,
    ColabStatusSession,
    clear_session_lease,
    parse_colab_status_sessions,
    read_session_lease,
    write_session_lease,
)
from .models import (
    ColabBatch,
    ColabRunSummary,
    OciColabConfig,
    YamlOciConfigProvider,
    parse_gpu_preferences,
)
from .remote_script import build_remote_batch_exec_code, resolve_allowed_wav_dates
from .progress import ColabProgressTracker
from .runner import ColabCliStageRunner, resolve_colab_binary, resolve_hf_token

__all__ = [
    "ColabBatch",
    "ColabCliStageRunner",
    "ColabProgressTracker",
    "ColabRunSummary",
    "OciColabConfig",
    "YamlOciConfigProvider",
    "build_colab_batches",
    "build_remote_batch_exec_code",
    "discover_pending_wavs",
    "extract_ddmmyy",
    "pack_batch_bundle",
    "parse_gpu_preferences",
    "resolve_colab_binary",
    "resolve_hf_token",
    "unpack_batch_results",
]
