"""Unit and FFmpeg integration tests for taranga."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from taranga.audio import probe_duration_sec, require_ffmpeg_tools
from taranga.cli import main as cli_main
from taranga.config import load_config
from taranga.models import ActionKind, ConflictSeverity, SourceChunk, SourceDisposition
from taranga.planner import create_plan
from taranga.scanner import parse_chunk_start, parse_date_dir
from taranga.schedule import load_schedules


def _make_sine_mp3(path: Path, duration_sec: float, freq: int = 440) -> None:
    ffmpeg_bin, _ = require_ffmpeg_tools()
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={duration_sec}",
            "-ac",
            "2",
            "-ar",
            "44100",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(path),
        ],
        check=True,
    )


def test_parse_date_and_filenames() -> None:
    assert parse_date_dir("151126_Sunday") == date(2026, 11, 15)
    assert parse_date_dir("organized") is None

    d = date(2026, 11, 12)
    assert parse_chunk_start("0745_151126.mp3", d) == (date(2026, 11, 15), 7 * 3600 + 45 * 60, "standard")
    assert parse_chunk_start("AIR_Mysuru_1800_12112026.mp3", d) == (
        date(2026, 11, 12),
        18 * 3600,
        "legacy_station_ddmmyyyy",
    )
    assert parse_chunk_start("17-00-44.mp3", d) == (d, 17 * 3600 + 44, "hms_hyphen")
    assert parse_chunk_start("1715.mp3", d) == (d, 17 * 3600 + 15 * 60, "hhmm_only")


def test_load_schedules_skips_unscheduled_and_flags_pause_overlap(tmp_path: Path) -> None:
    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "pause_time": ["0735:0830"],
                        "program_schedule": [
                            {"program_name": "Kannada_Songs", "program_time": "0745:0800"},
                            {"program_name": "Program_Schedule", "program_time": "1800:1805"},
                        ],
                    },
                    {
                        "name": "AIR_Dharwad",
                        "pause_time": ["2315:0550"],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    schedules, skipped, conflicts = load_schedules(sched_file)
    assert list(schedules.keys()) == ["AIR_Mysuru"]
    assert skipped == ["AIR_Dharwad"]
    assert any(c.code == "SCHEDULE_IN_PAUSE_TIME" for c in conflicts)


def test_load_schedules_supports_program_time_array_and_string(tmp_path: Path) -> None:
    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {
                                "program_name": "Schedule",
                                "program_time": ["060410:060700", "1705:1711"],
                            },
                            {
                                "program_name": "News",
                                "program_time": "0900:0915",
                            },
                            {
                                "program_name": "EmptyList",
                                "program_time": [],
                            },
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    schedules, skipped, conflicts = load_schedules(sched_file)
    assert skipped == []
    assert [
        (p.program_name, p.raw_time) for p in schedules["AIR_Mysuru"].programs
    ] == [
        ("Schedule", "060410:060700"),
        ("News", "0900:0915"),
        ("Schedule", "1705:1711"),
    ]
    assert any(
        c.code == "INVALID_PROGRAM_ENTRY" and c.severity == ConflictSeverity.ERROR
        for c in conflicts
    )


def test_plan_covers_whole_split_and_multi(tmp_path: Path) -> None:
    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "Exact", "program_time": "0745:0800"},
                            {"program_name": "Part", "program_time": "1800:1805"},
                            {"program_name": "Multi", "program_time": "1900:1920"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    schedules, skipped, sched_conflicts = load_schedules(sched_file)
    archive = tmp_path / "fm_archive"
    output = archive / "organized"
    station_dir = archive / "151126_Sunday" / "AIR_Mysuru"
    station_dir.mkdir(parents=True)

    rec_date = date(2026, 11, 15)
    chunks = [
        SourceChunk(station_dir / "0745_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 7 * 3600 + 45 * 60, 900.0, "standard"),
        SourceChunk(station_dir / "1800_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 18 * 3600, 900.0, "standard"),
        SourceChunk(station_dir / "1855_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 18 * 3600 + 55 * 60, 900.0, "standard"),
        SourceChunk(station_dir / "1910_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 19 * 3600 + 10 * 60, 900.0, "standard"),
    ]

    plan = create_plan(
        archive,
        output,
        sched_file,
        schedules,
        skipped,
        {("151126_Sunday", "AIR_Mysuru"): chunks},
        sched_conflicts,
    )

    by_prog = {e.program.program_name: e for e in plan.extractions}
    assert by_prog["Exact"].kind == ActionKind.MOVE_WHOLE
    assert by_prog["Part"].kind == ActionKind.SPLIT_EXTRACT
    assert by_prog["Multi"].kind == ActionKind.MERGE_MULTI
    assert len(by_prog["Multi"].slices) == 2

    impacts = {i.source.path.name: i for i in plan.source_impacts}
    assert impacts["0745_151126.mp3"].disposition == SourceDisposition.MOVE_TO_OUTPUT
    assert impacts["1800_151126.mp3"].disposition == SourceDisposition.SPLIT_KEEP_REMAINDER
    assert impacts["1800_151126.mp3"].kept_intervals[0][2].name == "1805_151126.mp3"
    assert impacts["1855_151126.mp3"].kept_intervals[0][2].name == "1855_151126.mp3"
    assert impacts["1910_151126.mp3"].kept_intervals[0][2].name == "1920_151126.mp3"


def test_overlapping_programs_detected_as_error(tmp_path: Path) -> None:
    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "A", "program_time": "1800:1810"},
                            {"program_name": "B", "program_time": "1805:1815"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    _, _, conflicts = load_schedules(sched_file)
    assert any(
        c.code == "OVERLAPPING_PROGRAMS" and c.severity == ConflictSeverity.ERROR
        for c in conflicts
    )


def test_minute_truncated_ffmpeg_segment_continuity(tmp_path: Path) -> None:
    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "Kannada_Songs", "program_time": "0745:0800"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    schedules, skipped, sched_conflicts = load_schedules(sched_file)
    archive = tmp_path / "fm_archive"
    station_dir = archive / "271126_Friday" / "AIR_Mysuru"
    station_dir.mkdir(parents=True)

    rec_date = date(2026, 11, 27)
    chunks = [
        SourceChunk(station_dir / "0730_271126.mp3", "271126_Friday", rec_date, "AIR_Mysuru", 7 * 3600 + 30 * 60, 908.33, "standard"),
        SourceChunk(station_dir / "0745_271126.mp3", "271126_Friday", rec_date, "AIR_Mysuru", 7 * 3600 + 45 * 60, 891.66, "standard"),
    ]
    plan = create_plan(
        archive,
        archive / "organized",
        sched_file,
        schedules,
        skipped,
        {("271126_Friday", "AIR_Mysuru"): chunks},
        sched_conflicts,
    )

    ext = plan.extractions[0]
    assert ext.kind == ActionKind.MERGE_MULTI
    assert ext.coverage_sec == pytest.approx(899.99, abs=0.05)
    assert ext.missing_intervals == ()
    assert ext.slices[0].offset_start_sec == pytest.approx(900.0)
    assert ext.slices[0].offset_end_sec == pytest.approx(908.33)
    assert ext.slices[1].offset_start_sec == pytest.approx(0.0)
    assert ext.slices[1].offset_end_sec == pytest.approx(891.66)

    impacts = {i.source.path.name: i for i in plan.source_impacts}
    assert impacts["0730_271126.mp3"].disposition == SourceDisposition.SPLIT_KEEP_REMAINDER
    assert impacts["0745_271126.mp3"].disposition == SourceDisposition.DELETE_EXHAUSTED
    assert not any(c.code == "SOURCE_OVERLAP" for c in plan.conflicts)
    assert any(c.code == "CLOCK_BOUNDARY_ADJUSTED" for c in plan.conflicts)


def test_end_to_end_dry_run_and_apply_with_ffmpeg(tmp_path: Path) -> None:
    archive = tmp_path / "fm_archive"
    mys_dir = archive / "151126_Sunday" / "AIR_Mysuru"
    dwd_dir = archive / "151126_Sunday" / "AIR_Dharwad"

    # Build tiny synthetic recordings (10s, 12s, etc. matching 0000-0010, 0100-0115, ...)
    # Whole match: 0700 -> 15 min? Let's test 1-minute program slots using real minutes:
    # 07:00-07:01 (60s) whole match
    _make_sine_mp3(mys_dir / "0700_151126.mp3", 60.0, freq=440)
    # 18:00-18:03 (180s), schedule 18:00-18:01 (60s) -> split & keep 1801_151126.mp3 (120s)
    _make_sine_mp3(mys_dir / "1800_151126.mp3", 180.0, freq=520)
    # 19:00-19:02 via two 60s chunks (1859_151126.mp3 + 1901_151126.mp3? Let's use 18:59-19:01 and 19:01-19:03, schedule 19:00-19:02)
    _make_sine_mp3(mys_dir / "1859_151126.mp3", 120.0, freq=600)
    _make_sine_mp3(mys_dir / "1901_151126.mp3", 120.0, freq=700)
    # Unscheduled station untouched
    _make_sine_mp3(dwd_dir / "0700_151126.mp3", 30.0, freq=300)

    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "WholeProg", "program_time": "0700:0701"},
                            {"program_name": "SplitProg", "program_time": "1800:1801"},
                            {"program_name": "MergeProg", "program_time": "1900:1902"},
                        ],
                    },
                    {"name": "AIR_Dharwad"},
                ]
            }
        ),
        encoding="utf-8",
    )

    # Dry run must leave all original files intact and create no organized directory
    rc = cli_main(["organize", "--schedule", str(sched_file), "--archive", str(archive)])
    assert rc == 0
    assert not (archive / "organized").exists()
    assert (mys_dir / "0700_151126.mp3").exists()
    assert (mys_dir / "1800_151126.mp3").exists()

    # Apply run (with --modify-sources to test move/split/delete behavior)
    rc = cli_main(["organize", "--schedule", str(sched_file), "--archive", str(archive), "--apply", "--modify-sources"])
    assert rc == 0

    whole_out = archive / "organized" / "AIR_Mysuru" / "WholeProg" / "WholeProg_151126_0700.mp3"
    split_out = archive / "organized" / "AIR_Mysuru" / "SplitProg" / "SplitProg_151126_1800.mp3"
    merge_out = archive / "organized" / "AIR_Mysuru" / "MergeProg" / "MergeProg_151126_1900.mp3"

    assert whole_out.exists()
    assert not (mys_dir / "0700_151126.mp3").exists()
    assert probe_duration_sec(whole_out) == pytest.approx(60.0, abs=1.0)

    assert split_out.exists()
    assert probe_duration_sec(split_out) == pytest.approx(60.0, abs=1.0)
    assert not (mys_dir / "1800_151126.mp3").exists()
    rem_split = mys_dir / "1801_151126.mp3"
    assert rem_split.exists()
    assert probe_duration_sec(rem_split) == pytest.approx(120.0, abs=1.0)

    assert merge_out.exists()
    assert probe_duration_sec(merge_out) == pytest.approx(120.0, abs=1.0)
    assert probe_duration_sec(mys_dir / "1859_151126.mp3") == pytest.approx(60.0, abs=1.0)
    assert not (mys_dir / "1901_151126.mp3").exists()
    assert probe_duration_sec(mys_dir / "1902_151126.mp3") == pytest.approx(60.0, abs=1.0)

    # Unscheduled station untouched
    assert (dwd_dir / "0700_151126.mp3").exists()


def test_program_time_with_seconds(tmp_path: Path) -> None:
    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "pause_time": ["050015:053045"],
                        "program_schedule": [
                            {"program_name": "SecProg", "program_time": "060030:063430"},
                            {"program_name": "MinProg", "program_time": "0700:0715"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    schedules, skipped, conflicts = load_schedules(sched_file)
    assert skipped == []
    assert not any(c.severity == ConflictSeverity.ERROR for c in conflicts)

    progs = {p.program_name: p for p in schedules["AIR_Mysuru"].programs}
    assert progs["SecProg"].start_sec == 6 * 3600 + 30
    assert progs["SecProg"].end_sec == 6 * 3600 + 34 * 60 + 30
    assert progs["SecProg"].duration_sec == 34 * 60
    assert progs["SecProg"].start_label == "060030"

    assert progs["MinProg"].start_sec == 7 * 3600
    assert progs["MinProg"].end_sec == 7 * 3600 + 15 * 60
    assert progs["MinProg"].start_label == "0700"

    archive = tmp_path / "fm_archive"
    station_dir = archive / "151126_Sunday" / "AIR_Mysuru"
    station_dir.mkdir(parents=True)
    rec_date = date(2026, 11, 15)
    chunks = [
        SourceChunk(station_dir / "0600_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 6 * 3600, 900.0, "standard"),
        SourceChunk(station_dir / "0615_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 6 * 3600 + 15 * 60, 900.0, "standard"),
        SourceChunk(station_dir / "0630_151126.mp3", "151126_Sunday", rec_date, "AIR_Mysuru", 6 * 3600 + 30 * 60, 900.0, "standard"),
    ]
    plan = create_plan(
        archive,
        archive / "organized",
        sched_file,
        schedules,
        skipped,
        {("151126_Sunday", "AIR_Mysuru"): chunks},
        conflicts,
    )
    sec_ext = next(e for e in plan.extractions if e.program.program_name == "SecProg")
    assert sec_ext.kind == ActionKind.MERGE_MULTI
    assert sec_ext.output_path.name == "SecProg_151126_060030.mp3"
    assert sec_ext.slices[0].offset_start_sec == pytest.approx(30.0)
    assert sec_ext.slices[0].offset_end_sec == pytest.approx(900.0)
    assert sec_ext.slices[1].offset_start_sec == pytest.approx(0.0)
    assert sec_ext.slices[1].offset_end_sec == pytest.approx(900.0)
    assert sec_ext.slices[2].offset_start_sec == pytest.approx(0.0)
    assert sec_ext.slices[2].offset_end_sec == pytest.approx(270.0)
    assert sec_ext.coverage_sec == pytest.approx(2040.0)


def test_config_loading_and_cli_override(tmp_path: Path) -> None:
    src_dir = tmp_path / "src_archive"
    dst_dir = tmp_path / "custom_out"
    override_dst = tmp_path / "override_out"
    (src_dir / "151126_Sunday" / "AIR_Mysuru").mkdir(parents=True)
    _make_sine_mp3(src_dir / "151126_Sunday" / "AIR_Mysuru" / "0700_151126.mp3", 60.0)

    sched_file = tmp_path / "my_schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "Morning", "program_time": "0700:0701"},
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    cfg_file = tmp_path / "config.json"
    cfg_file.write_text(
        json.dumps(
            {
                "organizer": {
                    "archive_dir": "src_archive",
                    "output_dir": "custom_out",
                    "schedule_path": "my_schedule.json",
                    "tolerance_sec": 3.0,
                    "min_remainder_sec": 8.0,
                    "bitrate": "128k",
                    "sample_rate": 48000,
                    "channels": 1,
                    "allow_warnings": False,
                }
            }
        ),
        encoding="utf-8",
    )

    cfg = load_config(cfg_file)
    assert cfg.archive_dir == src_dir.resolve()
    assert cfg.output_dir == dst_dir.resolve()
    assert cfg.schedule_path == sched_file.resolve()
    assert cfg.tolerance_sec == 3.0
    assert cfg.min_remainder_sec == 8.0
    assert cfg.bitrate == "128k"
    assert cfg.sample_rate == 48000
    assert cfg.channels == 1
    assert cfg.allow_warnings is False

    # Run via --config and override --output via CLI flag
    rc = cli_main(["organize", "--config", str(cfg_file), "--output", str(override_dst), "--apply"])
    assert rc == 0
    assert (override_dst / "AIR_Mysuru" / "Morning" / "Morning_151126_0700.mp3").exists()
    assert not dst_dir.exists()


def test_organize_station_filter_single_and_multiple(tmp_path: Path) -> None:
    archive = tmp_path / "fm_archive"
    day_dir = archive / "151126_Sunday"
    _make_sine_mp3(day_dir / "AIR_Mysuru" / "0700_151126.mp3", 900.0)
    _make_sine_mp3(day_dir / "AIR_Dharwad" / "0800_151126.mp3", 900.0)
    # Unselected station has a corrupt/unparseable MP3 that must NOT be scanned
    (day_dir / "AIR_Bengaluru").mkdir(parents=True, exist_ok=True)
    (day_dir / "AIR_Bengaluru" / "bad_filename.mp3").write_bytes(b"")

    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "Morning", "program_time": "0700:0715"}
                        ],
                    },
                    {
                        "name": "AIR_Dharwad",
                        "program_schedule": [
                            {"program_name": "News", "program_time": "0800:0815"}
                        ],
                    },
                    {
                        "name": "AIR_Bengaluru",
                        "program_schedule": [
                            {"program_name": "Music", "program_time": "0900:0915"}
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    out_single = tmp_path / "out_single"
    report_single = tmp_path / "report_single.json"
    rc = cli_main(
        [
            "organize",
            "--schedule",
            str(sched_file),
            "--archive",
            str(archive),
            "--output",
            str(out_single),
            "--station",
            "AIR_Mysuru",
            "--json-report",
            str(report_single),
        ]
    )
    assert rc == 0
    data = json.loads(report_single.read_text(encoding="utf-8"))
    assert data["scheduled_stations"] == ["AIR_Mysuru"]
    assert [e["station"] for e in data["extractions"]] == ["AIR_Mysuru"]
    assert not any(c["code"] == "UNPARSEABLE_FILENAME" for c in data["conflicts"])
    assert sorted(data["skipped_stations"]) == ["AIR_Bengaluru", "AIR_Dharwad"]

    # Multiple stations via space-separated and repeated --station flags
    out_multi = tmp_path / "out_multi"
    report_multi = tmp_path / "report_multi.json"
    rc = cli_main(
        [
            "organize",
            "--schedule",
            str(sched_file),
            "--archive",
            str(archive),
            "--output",
            str(out_multi),
            "--station",
            "AIR_Mysuru",
            "AIR_Dharwad",
            "--json-report",
            str(report_multi),
        ]
    )
    assert rc == 0
    data_multi = json.loads(report_multi.read_text(encoding="utf-8"))
    assert sorted(e["station"] for e in data_multi["extractions"]) == [
        "AIR_Dharwad",
        "AIR_Mysuru",
    ]
    assert data_multi["skipped_stations"] == ["AIR_Bengaluru"]


def test_completion_generation_and_station_candidates(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for shell in ("bash", "zsh", "fish"):
        rc = cli_main(["completion", shell])
        assert rc == 0
        out = capsys.readouterr().out
        assert "taranga" in out
        assert "organize" in out
        assert "--station" in out

    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "Morning", "program_time": "0700:0715"}
                        ],
                    },
                    {"name": "AIR_Dharwad"},
                ]
            }
        ),
        encoding="utf-8",
    )
    rc = cli_main(["__complete-stations", "--schedule", str(sched_file)])
    assert rc == 0
    assert capsys.readouterr().out.strip().splitlines() == ["AIR_Mysuru"]


def test_organize_dir_filter_and_validation(tmp_path: Path) -> None:
    archive = tmp_path / "fm_archive"
    other_archive = tmp_path / "other_archive"
    random_dir = tmp_path / "random_folder"
    random_dir.mkdir(parents=True)
    _make_sine_mp3(archive / "151126_Sunday" / "AIR_Dharwad" / "0800_151126.mp3", 900.0)
    (archive / "161126_Monday" / "AIR_Dharwad").mkdir(parents=True, exist_ok=True)
    (archive / "161126_Monday" / "AIR_Dharwad" / "bad_filename.mp3").write_bytes(b"")
    (other_archive / "151126_Sunday" / "AIR_Dharwad").mkdir(parents=True, exist_ok=True)

    sched_file = tmp_path / "schedule.json"
    sched_file.write_text(
        json.dumps(
            {
                "streams": [
                    {
                        "name": "AIR_Dharwad",
                        "program_schedule": [
                            {"program_name": "News", "program_time": "0800:0815"}
                        ],
                    },
                    {
                        "name": "AIR_Mysuru",
                        "program_schedule": [
                            {"program_name": "Morning", "program_time": "0700:0715"}
                        ],
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    report = tmp_path / "report.json"
    rc = cli_main(
        [
            "organize",
            "--schedule",
            str(sched_file),
            "--output",
            str(out_dir),
            "--dir",
            str(archive / "151126_Sunday" / "AIR_Dharwad"),
            "--json-report",
            str(report),
        ]
    )
    assert rc == 0
    data = json.loads(report.read_text(encoding="utf-8"))
    assert data["scheduled_stations"] == ["AIR_Dharwad"]
    assert len(data["extractions"]) == 1
    assert not any(c["code"] == "UNPARSEABLE_FILENAME" for c in data["conflicts"])

    # Reject random / non-existent / mismatched directories
    assert cli_main(["organize", "--schedule", str(sched_file), "--dir", str(random_dir)]) == 1
    assert (
        cli_main(
            [
                "organize",
                "--schedule",
                str(sched_file),
                "--archive",
                str(archive),
                "--dir",
                "201126_Friday",
            ]
        )
        == 1
    )
    assert (
        cli_main(
            [
                "organize",
                "--schedule",
                str(sched_file),
                "--archive",
                str(archive),
                "--dir",
                str(other_archive / "151126_Sunday" / "AIR_Dharwad"),
            ]
        )
        == 1
    )
    assert (
        cli_main(
            [
                "organize",
                "--schedule",
                str(sched_file),
                "--station",
                "AIR_Mysuru",
                "--dir",
                str(archive / "151126_Sunday" / "AIR_Dharwad"),
            ]
        )
        == 1
    )
