"""Modular native schedule extractor subpackage for `app/modules/pipeline/`."""

from .archive_matcher import (
    attach_archive_coverage,
    build_station_alias_map,
    build_unscheduled_slots,
    index_archive_files,
)
from .regular_slots import (
    apply_configured_regular_programs,
    detect_regular_program_clusters,
    load_station_regular_programs,
)
from .time_parser import extract_timed_segments, hhmm_to_minutes, minutes_to_hhmm, period_from_minutes
from .transcript_parser import (
    TranscriptGroup,
    extract_station_transcript_days,
    group_station_transcripts,
    parse_transcript_date_and_time,
)

__all__ = [
    "TranscriptGroup",
    "apply_configured_regular_programs",
    "attach_archive_coverage",
    "build_station_alias_map",
    "build_unscheduled_slots",
    "detect_regular_program_clusters",
    "extract_station_transcript_days",
    "extract_timed_segments",
    "group_station_transcripts",
    "hhmm_to_minutes",
    "index_archive_files",
    "load_station_regular_programs",
    "minutes_to_hhmm",
    "period_from_minutes",
    "parse_transcript_date_and_time",
]
