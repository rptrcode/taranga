"""Public entry point for the local/OCI data pipeline module."""

from __future__ import annotations

from .colab import (
    ColabBatch,
    ColabCliStageRunner,
    ColabRunSummary,
    OciColabConfig,
    YamlOciConfigProvider,
    parse_gpu_preferences,
)
from .models import (
    BulletinWindow,
    ExtractResult,
    PipelineConfig,
    PrepResult,
    PullResult,
    PulledAudioFile,
    SyncRunResult,
    TranscriptPullResult,
    compute_bulletin_slice_bounds,
    day_dir_name,
    overlaps_bulletin_windows,
    parse_chunk_time_minutes,
    parse_date_dir,
    week_dir_name,
)
from .repository import (
    FfmpegAudioTranscoder,
    NoOpColabStageRunner,
    RsyncSshTransfer,
    YamlPipelineConfigProvider,
)
from .service import PipelineService
from .spelling import (
    KannadaSpellingRules,
    apply_kannada_spelling_fixes,
    audit_kannada_spelling,
    clean_transcripts_spelling,
    load_kannada_spelling_rules,
)
from .watcher import BulletinEventCoordinator, run_inotify_watcher

__all__ = [
    "BulletinEventCoordinator",
    "BulletinWindow",
    "ColabBatch",
    "ColabCliStageRunner",
    "ColabRunSummary",
    "ExtractResult",
    "FfmpegAudioTranscoder",
    "KannadaSpellingRules",
    "NoOpColabStageRunner",
    "OciColabConfig",
    "PipelineConfig",
    "PipelineService",
    "PrepResult",
    "PullResult",
    "PulledAudioFile",
    "RsyncSshTransfer",
    "SyncRunResult",
    "TranscriptPullResult",
    "YamlOciConfigProvider",
    "YamlPipelineConfigProvider",
    "apply_kannada_spelling_fixes",
    "audit_kannada_spelling",
    "clean_transcripts_spelling",
    "compute_bulletin_slice_bounds",
    "day_dir_name",
    "load_kannada_spelling_rules",
    "overlaps_bulletin_windows",
    "parse_chunk_time_minutes",
    "parse_date_dir",
    "parse_gpu_preferences",
    "run_inotify_watcher",
    "week_dir_name",
]
