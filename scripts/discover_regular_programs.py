#!/usr/bin/env python3
"""Discover recurring radio programs from transcripts and update config/regular_programs/*.yaml.

Usage:
  .venv/bin/python scripts/discover_regular_programs.py                 # dry-run (default)
  .venv/bin/python scripts/discover_regular_programs.py --apply         # update YAML files
  .venv/bin/python scripts/discover_regular_programs.py --station AIR_Mysuru --json
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_APP_CONFIG = PROJECT_ROOT / "config" / "app.yaml"
DEFAULT_REGULAR_DIR = PROJECT_ROOT / "config" / "regular_programs"

DATE_PREFIX_RE = re.compile(r"^(\d{2})(\d{2})(\d{2})_combined_")
TIME_PREFIX_RE = re.compile(
    r"^(?:(?:ಈ\s+ಸಂಜೆ|ಈ\s+ಬೆಳಗ್ಗೆ|ಇಂದು|ಮುಂದೆ|At|at|This\s+evening\s+at)\s+)?"
    r"(\d{4})(?:\s*(?:ಕ್ಕೆ|ನೇ\s*ನಿಮಿಷಕ್ಕೆ|ನೇ\s*ಮಿಷಕ್ಕೆ|ಗಂಟೆಗೆ|:|[-–—,.]))?\s*"
)
TIME_ANYWHERE_RE = re.compile(r"\b(\d{4})\b")
PUNCT_TRIM_RE = re.compile(r"^[\s,.:;\-–—\"'“”‘’()]+|[\s,.:;\-–—\"'“”‘’()]+$")
WS_RE = re.compile(r"\s+")

# Common filler/announcement prefixes to strip when extracting a Kannada title stem
KN_LEAD_STRIP_RE = re.compile(
    r"^(?:ರಾಜ್ಯ\s*ವ್ಯಾಪಿ\s*ಪ್ರಸಾರದಲ್ಲಿ|ದೆಹಲಿ\s*ಕೇಂದ್ರದಿಂದ|ಬೆಂಗಳೂರು\s*ಕೇಂದ್ರದಿಂದ|"
    r"ಆಕಾಶವಾಣಿ\s*[\w\u0C80-\u0CFF]+\s*ಕೇಂದ್ರದಿಂದ|ಸಂದೇಶ\s*ಆಧಾರಿತ|"
    r"ರಾಷ್ಟ್ರೀಯ\s*ಶೈಕ್ಷಣಿಕ\s*ಕಾರ್ಯಕ್ರಮ\s*ಸರಣಿ)\s+"
)
EN_LEAD_STRIP_RE = re.compile(
    r"^(?:you\s+can\s+listen\s+to\s+|listen\s+to\s+|the\s+program\s+|"
    r"a\s+program\s+on\s+|delhi\s+kendra\s+will\s+broadcast\s+)",
    re.IGNORECASE,
)
EN_TRAIL_STRIP_RE = re.compile(
    r"\s*(?:will\s+be\s+broadcast|was\s+broadcast|program|programme)\.?\s*$",
    re.IGNORECASE,
)

WEEKDAY_ORDER = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]


@dataclass
class DaySlotEntry:
    date_str: str
    weekday: str
    kn_text: str
    en_text: str


@dataclass
class DiscoveredProgram:
    station_id: str
    time: str  # "HH:MM"
    kn_title: str
    en_title: str
    occurrences: int
    total_station_days: int
    weekdays: list[str] = field(default_factory=list)
    days_filter: list[str] | None = None
    sample_kn: list[str] = field(default_factory=list)


def resolve_transcripts_dir(cli_override: str | None = None) -> Path:
    """Resolve transcripts directory: CLI flag > TARANGA_TRANSCRIPTS_DIR > config/app.yaml."""
    if cli_override:
        return Path(cli_override).expanduser().resolve()
    env_val = os.environ.get("TARANGA_TRANSCRIPTS_DIR", "").strip()
    if env_val:
        return Path(env_val).expanduser().resolve()
    if DEFAULT_APP_CONFIG.exists():
        data = yaml.safe_load(DEFAULT_APP_CONFIG.read_text(encoding="utf-8")) or {}
        raw = (data.get("paths") or {}).get("transcripts_dir")
        if raw:
            p = Path(str(raw)).expanduser()
            return p if p.is_absolute() else (PROJECT_ROOT / p).resolve()
    return (PROJECT_ROOT.parent / "transcripts").resolve()


def parse_date_from_filename(fname: str) -> datetime | None:
    m = DATE_PREFIX_RE.match(fname)
    if not m:
        return None
    dd, mm, yy = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return datetime(2000 + yy, mm, dd)
    except ValueError:
        return None


def extract_time_and_body(line: str) -> tuple[str, str] | None:
    """Extract valid HHMM (0500-2359) and remaining text from a transcript line."""
    text = line.strip()
    if not text:
        return None
    m = TIME_PREFIX_RE.match(text)
    if m:
        hhmm = m.group(1)
        body = text[m.end() :].strip()
    else:
        m2 = TIME_ANYWHERE_RE.search(text[:25])
        if not m2:
            return None
        hhmm = m2.group(1)
        body = text[m2.end() :].strip()

    hh, mm = int(hhmm[:2]), int(hhmm[2:])
    if not (5 <= hh <= 23 and 0 <= mm <= 59):
        return None
    body = PUNCT_TRIM_RE.sub("", WS_RE.sub(" ", body))
    if not body:
        return None
    return hhmm, body


def normalize_kn_stem(text: str) -> str:
    """Return a normalized 2-word Kannada stem for clustering recurring titles."""
    cleaned = KN_LEAD_STRIP_RE.sub("", text).strip()
    cleaned = PUNCT_TRIM_RE.sub("", cleaned)
    tokens = [t for t in re.split(r"[\s,.:;\-–—\"'“”‘’()]+", cleaned) if t]
    if not tokens:
        return ""
    # Use up to 2 leading tokens as the cluster key
    return " ".join(tokens[:2])


def longest_common_word_prefix(texts: list[str], max_words: int = 5) -> str:
    """Find the longest common word prefix shared by a majority of texts."""
    if not texts:
        return ""
    token_lists = [
        [t for t in re.split(r"[\s,.:;\-–—\"'“”‘’()]+", s) if t] for s in texts
    ]
    token_lists = [tl for tl in token_lists if tl]
    if not token_lists:
        return ""

    prefix: list[str] = []
    threshold = max(2, int(len(token_lists) * 0.6))
    for idx in range(max_words):
        counts = Counter(tl[idx] for tl in token_lists if len(tl) > idx)
        if not counts:
            break
        word, cnt = counts.most_common(1)[0]
        if cnt >= threshold:
            prefix.append(word)
        else:
            break

    if not prefix:
        # Fallback to most common 2-word lead
        leads = Counter(" ".join(tl[:2]) for tl in token_lists)
        return leads.most_common(1)[0][0]
    return " ".join(prefix)


def derive_en_title(en_texts: list[str], fallback_kn: str) -> str:
    cleaned = []
    for raw in en_texts:
        s = EN_LEAD_STRIP_RE.sub("", raw).strip()
        s = EN_TRAIL_STRIP_RE.sub("", s).strip()
        s = PUNCT_TRIM_RE.sub("", s)
        if s:
            cleaned.append(s)
    if not cleaned:
        return fallback_kn
    title = longest_common_word_prefix(cleaned, max_words=5)
    title = PUNCT_TRIM_RE.sub("", title)
    return title if len(title) >= 3 else fallback_kn


def load_existing_regular_yaml(yaml_path: Path) -> tuple[dict[str, Any], set[str]]:
    """Load existing regular_programs YAML and return (data, set_of_existing_hhmm)."""
    if not yaml_path.exists():
        return {"station_id": yaml_path.stem, "programs": []}, set()
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    existing_times: set[str] = set()
    for prog in data.get("programs") or []:
        t = prog.get("time")
        if isinstance(t, list):
            for item in t:
                existing_times.add(str(item).replace(":", "").zfill(4))
        elif t:
            existing_times.add(str(t).replace(":", "").zfill(4))
    return data, existing_times


def discover_for_station(
    station_dir: Path,
    regular_dir: Path,
    *,
    min_days: int = 3,
    min_cluster_ratio: float = 0.4,
) -> list[DiscoveredProgram]:
    """Scan a single station's transcripts and return newly discovered regular programs."""
    station_id = station_dir.name
    kn_files = sorted(glob.glob(str(station_dir / "*_combined_clean_kannada.txt")))
    if len(kn_files) < min_days:
        return []

    yaml_path = regular_dir / f"{station_id}.yaml"
    _, existing_times = load_existing_regular_yaml(yaml_path)

    by_time: dict[str, list[DaySlotEntry]] = defaultdict(list)
    station_weekdays: Counter[str] = Counter()

    for kn_path_str in kn_files:
        kn_path = Path(kn_path_str)
        dt = parse_date_from_filename(kn_path.name)
        date_str = dt.strftime("%Y-%m-%d") if dt else kn_path.name[:6]
        weekday = dt.strftime("%A") if dt else "Unknown"
        if weekday != "Unknown":
            station_weekdays[weekday] += 1

        en_path = Path(
            kn_path_str.replace("_combined_clean_kannada.txt", "_combined_english.txt")
        )
        kn_lines = kn_path.read_text(encoding="utf-8", errors="replace").splitlines()
        en_lines = (
            en_path.read_text(encoding="utf-8", errors="replace").splitlines()
            if en_path.exists()
            else []
        )

        kn_day: dict[str, str] = {}
        for line in kn_lines:
            parsed = extract_time_and_body(line)
            if parsed:
                kn_day.setdefault(parsed[0], parsed[1])

        en_day: dict[str, str] = {}
        for line in en_lines:
            parsed = extract_time_and_body(line)
            if parsed:
                en_day.setdefault(parsed[0], parsed[1])

        for hhmm, kn_body in kn_day.items():
            by_time[hhmm].append(
                DaySlotEntry(
                    date_str=date_str,
                    weekday=weekday,
                    kn_text=kn_body,
                    en_text=en_day.get(hhmm, ""),
                )
            )

    discovered: list[DiscoveredProgram] = []
    for hhmm in sorted(by_time.keys()):
        if hhmm in existing_times:
            continue
        entries = by_time[hhmm]
        if len(entries) < min_days:
            continue

        # Cluster by normalized 2-word Kannada stem
        clusters: dict[str, list[DaySlotEntry]] = defaultdict(list)
        for entry in entries:
            stem = normalize_kn_stem(entry.kn_text)
            if stem:
                clusters[stem].append(entry)

        if not clusters:
            continue

        # Pick the dominant recurring cluster at this time slot
        best_stem, best_entries = max(clusters.items(), key=lambda kv: len(kv[1]))
        cluster_count = len(best_entries)
        cluster_ratio = cluster_count / len(entries)

        if cluster_count < min_days:
            continue
        if cluster_ratio < min_cluster_ratio:
            continue

        kn_texts = [KN_LEAD_STRIP_RE.sub("", e.kn_text).strip() for e in best_entries]
        en_texts = [e.en_text for e in best_entries if e.en_text]
        kn_title = longest_common_word_prefix(kn_texts, max_words=5) or best_stem
        en_title = derive_en_title(en_texts, kn_title)

        wd_counts = Counter(e.weekday for e in best_entries if e.weekday != "Unknown")
        active_weekdays = [w for w in WEEKDAY_ORDER if wd_counts.get(w, 0) > 0]
        # Only set `days:` filter if the show is clearly weekday-specific (1-3 weekdays)
        # and the station has data for at least 5 distinct weekdays.
        days_filter: list[str] | None = None
        if len(station_weekdays) >= 5 and 1 <= len(active_weekdays) <= 3:
            days_filter = active_weekdays

        discovered.append(
            DiscoveredProgram(
                station_id=station_id,
                time=f"{hhmm[:2]}:{hhmm[2:]}",
                kn_title=kn_title,
                en_title=en_title,
                occurrences=cluster_count,
                total_station_days=len(kn_files),
                weekdays=active_weekdays,
                days_filter=days_filter,
                sample_kn=[e.kn_text[:100] for e in best_entries[:3]],
            )
        )

    return discovered


def _sort_key_program(prog: dict[str, Any]) -> str:
    t = prog.get("time")
    if isinstance(t, list) and t:
        return str(t[0])
    return str(t or "99:99")


def apply_discoveries_to_yaml(
    station_id: str,
    programs_to_add: list[DiscoveredProgram],
    regular_dir: Path,
) -> Path:
    """Atomically append discovered programs to config/regular_programs/<station_id>.yaml."""
    regular_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = regular_dir / f"{station_id}.yaml"
    data, existing_times = load_existing_regular_yaml(yaml_path)

    existing_list: list[dict[str, Any]] = list(data.get("programs") or [])
    added = 0
    for item in programs_to_add:
        hhmm = item.time.replace(":", "").zfill(4)
        if hhmm in existing_times:
            continue
        entry: dict[str, Any] = {"time": item.time}
        if item.days_filter:
            entry["days"] = item.days_filter
        entry["title"] = {"kn": item.kn_title, "en": item.en_title}
        existing_list.append(entry)
        existing_times.add(hhmm)
        added += 1

    if added == 0 and yaml_path.exists():
        return yaml_path

    existing_list.sort(key=_sort_key_program)
    out_doc = {"station_id": station_id, "programs": existing_list}

    header = (
        f"# Regular Programs for {station_id}\n"
        f"# Read live by YamlRegularCatalogProvider (mtime-cached, no server restart required).\n"
        f"# Updated by scripts/discover_regular_programs.py\n\n"
    )
    rendered = header + yaml.safe_dump(
        out_doc,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )

    fd, tmp_name = tempfile.mkstemp(prefix=f".{station_id}_", suffix=".yaml", dir=regular_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as tmp_f:
            tmp_f.write(rendered)
        os.replace(tmp_name, yaml_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    return yaml_path


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Discover recurring programs from transcripts and update config/regular_programs/*.yaml."
    )
    parser.add_argument(
        "--transcripts-dir",
        default=None,
        help="Override transcripts directory (default: TARANGA_TRANSCRIPTS_DIR or config/app.yaml).",
    )
    parser.add_argument(
        "--regular-dir",
        default=str(DEFAULT_REGULAR_DIR),
        help="Directory containing per-station regular_programs YAML files.",
    )
    parser.add_argument(
        "--station",
        default=None,
        help="Limit scan to a single station_id (e.g. AIR_Mysuru).",
    )
    parser.add_argument(
        "--min-days",
        type=int,
        default=3,
        help="Minimum recurring days for a title cluster to qualify (default: 3).",
    )
    parser.add_argument(
        "--min-ratio",
        type=float,
        default=0.4,
        help="Minimum fraction of a time slot's entries sharing the title stem (default: 0.4).",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write newly discovered programs to config/regular_programs/<station>.yaml (default is dry-run).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Output results as JSON.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    transcripts_dir = resolve_transcripts_dir(args.transcripts_dir)
    regular_dir = Path(args.regular_dir).resolve()

    if not transcripts_dir.exists():
        print(f"Error: transcripts directory not found: {transcripts_dir}", file=sys.stderr)
        return 1

    if args.station:
        station_dirs = [transcripts_dir / args.station]
    else:
        station_dirs = sorted(p for p in transcripts_dir.iterdir() if p.is_dir())

    all_results: dict[str, list[DiscoveredProgram]] = {}
    for sdir in station_dirs:
        if not sdir.is_dir():
            continue
        found = discover_for_station(
            sdir,
            regular_dir,
            min_days=args.min_days,
            min_cluster_ratio=args.min_ratio,
        )
        if found:
            all_results[sdir.name] = found
            if args.apply:
                apply_discoveries_to_yaml(sdir.name, found, regular_dir)

    if args.json:
        payload = {
            "mode": "apply" if args.apply else "dry-run",
            "transcripts_dir": str(transcripts_dir),
            "regular_dir": str(regular_dir),
            "discovered": {
                st: [asdict(item) for item in items] for st, items in all_results.items()
            },
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    mode_label = "APPLIED" if args.apply else "DRY-RUN"
    total = sum(len(v) for v in all_results.values())
    print(f"[{mode_label}] Scanned {len(station_dirs)} station(s) in {transcripts_dir}")
    if total == 0:
        print("No new recurring regular programs found.")
        return 0

    for st, items in all_results.items():
        print(f"\n=== {st} (+{len(items)} candidate(s)) ===")
        for item in items:
            days_str = f" days={item.days_filter}" if item.days_filter else " (daily/multi-day)"
            print(
                f"  - {item.time} [{item.occurrences}/{item.total_station_days}d]{days_str}: "
                f"kn={item.kn_title!r} | en={item.en_title!r}"
            )
    if not args.apply:
        print("\nRe-run with --apply to write these entries into config/regular_programs/*.yaml.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
