"""Pull completed previous-day FM archive recordings from a remote OCI Ampere host.

Safety design:
- Queries the remote host's current date and compares against the local date, using
  ``cutoff = min(remote_today, local_today)``. Only date folders strictly older than
  ``cutoff`` (``rec_date < cutoff``) are ever eligible, guaranteeing today's active
  recording directory (e.g. ``071226/``) is never touched while ``fmstreamer`` writes.
- Runs in dry-run mode by default (``rsync --dry-run``); pass ``--apply`` to execute.
- Uses ``rsync --partial --remove-source-files`` so each remote file is verified
  by rsync's built-in end-to-end whole-file transfer checksum and deleted only after
  the receiver atomically commits the local copy. Optional ``--checksum`` forces
  pre-transfer content hashing against already-existing destination files (off by
  default so dry-runs and HDD scans stay sub-second).
- Prunes empty remote subdirectories and the empty remote day folder via
  ``find <day_dir> -depth -type d -empty -delete`` only after ``rsync`` exits ``0``.
- Acquires a non-blocking ``flock`` during ``--apply`` so overlapping cron runs fail
  safely instead of racing on the same files.
"""

from __future__ import annotations

import fcntl
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Iterator, Sequence

from .scanner import parse_date_dir

DEFAULT_SSH_CONNECT_TIMEOUT_SEC = 15
PULL_LOCK_FILENAME = "taranga-pull.lock"


@dataclass(frozen=True)
class PullDayPlan:
    """One eligible previous-day archive folder planned for remote-to-local transfer."""

    remote_name: str
    recording_date: date
    local_name: str
    remote_path: str
    local_path: Path


@dataclass
class PullSummary:
    """Execution summary returned by ``pull_remote_archive``."""

    remote_today: date
    cutoff_date: date
    eligible: list[PullDayPlan] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    transferred: int = 0
    failed: int = 0


def require_pull_tools() -> tuple[str, str]:
    """Locate ``ssh`` and ``rsync`` binaries on PATH or raise a helpful RuntimeError."""
    ssh_bin = shutil.which("ssh")
    rsync_bin = shutil.which("rsync")
    missing = [name for name, path in (("ssh", ssh_bin), ("rsync", rsync_bin)) if path is None]
    if missing:
        raise RuntimeError(
            f"Required tool(s) not found on PATH: {', '.join(missing)}. "
            "Install them (e.g. `sudo apt install openssh-client rsync`) and retry."
        )
    assert ssh_bin is not None and rsync_bin is not None
    return ssh_bin, rsync_bin


def _ssh_base_options(connect_timeout: int = DEFAULT_SSH_CONNECT_TIMEOUT_SEC) -> list[str]:
    return [
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={int(connect_timeout)}",
        "-o",
        "LogLevel=ERROR",
    ]


def _format_bytes(num_bytes: int) -> str:
    """Format a byte count into a concise human-readable string (e.g. 1.38 GB)."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            return f"{int(size)} {unit}" if unit == "B" else f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"


def summarize_rsync_dry_run_by_dir(
    stdout: str,
) -> tuple[list[tuple[str, int, int]], int, int]:
    """Aggregate ``rsync --dry-run --out-format=%i\\t%l\\t%n`` output per top-level directory.

    Returns ``(rows, total_files, total_bytes)`` where each row is
    ``(dir_label, file_count, byte_count)`` sorted alphabetically. Only regular
    file entries (rsync itemize code ``?f...``) are counted.
    """
    counts: dict[str, int] = {}
    sizes: dict[str, int] = {}
    total_files = 0
    total_bytes = 0

    for raw_line in stdout.splitlines():
        line = raw_line.strip()
        if "\t" not in line:
            continue
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        item_code, raw_len, rel_path = parts
        # In rsync itemize format, index 1 is file type ('f' = regular file, 'd' = dir).
        if len(item_code) < 2 or item_code[1] != "f":
            continue
        try:
            file_bytes = int(raw_len)
        except ValueError:
            file_bytes = 0
        rel_clean = rel_path.lstrip("./")
        dir_label = f"{rel_clean.split('/', 1)[0]}/" if "/" in rel_clean else "(root)"
        counts[dir_label] = counts.get(dir_label, 0) + 1
        sizes[dir_label] = sizes.get(dir_label, 0) + file_bytes
        total_files += 1
        total_bytes += file_bytes

    rows = [(d, counts[d], sizes[d]) for d in sorted(counts)]
    return rows, total_files, total_bytes


def parse_requested_date(raw: str) -> date:
    """Parse a CLI ``--date`` value in ``DDMMYY``, ``DDMMYY_Weekday``, or ``YYYY-MM-DD``."""
    text = raw.strip()
    parsed = parse_date_dir(text)
    if parsed is not None:
        return parsed
    try:
        return date.fromisoformat(text)
    except ValueError:
        pass
    raise ValueError(
        f"Invalid --date {raw!r}: expected DDMMYY (e.g. 061226), "
        "DDMMYY_Weekday (e.g. 061226_Sunday), or YYYY-MM-DD (e.g. 2026-12-06)."
    )


def resolve_local_day_dir_name(
    remote_name: str,
    rec_date: date,
    local_archive_dir: Path,
    *,
    normalize_weekday_dir: bool = True,
) -> str:
    """Choose the local destination folder name for a remote day folder.

    Remote OCI archives often use compact ``DDMMYY`` (e.g. ``061226``), whereas
    local archives use ``DDMMYY_Weekday`` (e.g. ``061226_Sunday``). When
    ``normalize_weekday_dir`` is True, we map ``061226`` -> ``061226_Sunday``
    unless a compact ``061226`` folder already exists locally (avoiding splitting
    one day across two directories).
    """
    if not normalize_weekday_dir:
        return remote_name

    compact_name = rec_date.strftime("%d%m%y")
    weekday_name = f"{compact_name}_{rec_date.strftime('%A')}"

    if (local_archive_dir / weekday_name).is_dir():
        return weekday_name
    if (local_archive_dir / compact_name).is_dir():
        return compact_name
    return weekday_name


def plan_remote_pull_days(
    remote_dir_names: Sequence[str],
    remote_archive_dir: str,
    local_archive_dir: Path,
    *,
    remote_today: date,
    local_today: date | None = None,
    target_dates: set[date] | None = None,
    normalize_weekday_dir: bool = True,
) -> tuple[date, list[PullDayPlan], list[tuple[str, str]]]:
    """Classify remote subdirectories into eligible previous-day transfers and skips.

    Raises ``ValueError`` if ``target_dates`` explicitly includes today or a future date,
    preventing accidental transfer of an active streaming folder.
    """
    effective_local_today = local_today if local_today is not None else date.today()
    cutoff_date = min(remote_today, effective_local_today)

    if target_dates:
        blocked = sorted(d for d in target_dates if d >= cutoff_date)
        if blocked:
            blocked_str = ", ".join(d.isoformat() for d in blocked)
            raise ValueError(
                f"Refusing to pull active/future date(s) ({blocked_str}); "
                f"only dates strictly before {cutoff_date.isoformat()} are allowed "
                "so active streaming recordings are never disrupted."
            )

    remote_root = remote_archive_dir.rstrip("/")
    eligible: list[PullDayPlan] = []
    skipped: list[tuple[str, str]] = []

    for name in sorted(set(remote_dir_names)):
        clean_name = name.strip().strip("/")
        if not clean_name:
            continue
        if clean_name.startswith(".") or clean_name.startswith("_") or clean_name == "organized":
            skipped.append((clean_name, "non-date / internal directory"))
            continue

        rec_date = parse_date_dir(clean_name)
        if rec_date is None:
            skipped.append((clean_name, "not a DDMMYY date folder"))
            continue

        if rec_date == cutoff_date:
            skipped.append((clean_name, "today (active streaming — never moved)"))
            continue
        if rec_date > cutoff_date:
            skipped.append((clean_name, "future/active date — never moved"))
            continue

        if target_dates is not None and rec_date not in target_dates:
            skipped.append((clean_name, "not in --date filter"))
            continue

        local_name = resolve_local_day_dir_name(
            clean_name,
            rec_date,
            local_archive_dir,
            normalize_weekday_dir=normalize_weekday_dir,
        )
        eligible.append(
            PullDayPlan(
                remote_name=clean_name,
                recording_date=rec_date,
                local_name=local_name,
                remote_path=f"{remote_root}/{clean_name}",
                local_path=local_archive_dir / local_name,
            )
        )

    eligible.sort(key=lambda item: (item.recording_date, item.remote_name))
    return cutoff_date, eligible, skipped


def inspect_remote_archive(
    ssh_host: str,
    remote_archive_dir: str,
    *,
    ssh_bin: str = "ssh",
    connect_timeout: int = DEFAULT_SSH_CONNECT_TIMEOUT_SEC,
) -> tuple[date, list[str]]:
    """Query the remote host for its current date, rsync availability, and archive day folders.

    Runs one lightweight read-only SSH command so connection overhead happens once.
    """
    quoted_dir = shlex.quote(remote_archive_dir)
    # Emit a structured 3-part response so we detect missing dir / missing rsync cleanly.
    remote_script = (
        "date +%Y-%m-%d; "
        "if command -v rsync >/dev/null 2>&1; then echo RSYNC_OK; else echo RSYNC_MISSING; fi; "
        f"if [ ! -d {quoted_dir} ]; then echo DIR_MISSING; exit 0; fi; "
        "echo DIR_OK; "
        f"for d in {quoted_dir}/*/; do "
        '[ -d "$d" ] && basename "$d"; '
        "done"
    )
    cmd = [ssh_bin, *_ssh_base_options(connect_timeout), ssh_host, remote_script]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout).strip()
        raise RuntimeError(
            f"SSH connection to {ssh_host!r} failed (exit {proc.returncode}): {err}"
        )

    lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
    if len(lines) < 3:
        raise RuntimeError(
            f"Unexpected response while inspecting {ssh_host}:{remote_archive_dir}: {proc.stdout!r}"
        )

    try:
        remote_today = datetime.strptime(lines[0], "%Y-%m-%d").date()
    except ValueError as exc:
        raise RuntimeError(f"Could not parse remote date {lines[0]!r} from {ssh_host}") from exc

    if lines[1] != "RSYNC_OK":
        raise RuntimeError(
            f"`rsync` is not installed on remote host {ssh_host!r}. "
            "Install it on OCI Ampere (e.g. `sudo dnf install -y rsync` or `sudo apt install -y rsync`)."
        )

    if lines[2] != "DIR_OK":
        raise FileNotFoundError(
            f"Remote archive directory does not exist on {ssh_host!r}: {remote_archive_dir}"
        )

    return remote_today, lines[3:]


def build_rsync_command(
    ssh_host: str,
    remote_day_path: str,
    local_day_path: Path,
    *,
    rsync_bin: str = "rsync",
    apply: bool = False,
    delete_remote: bool = True,
    verify_checksum: bool = False,
    bwlimit_kbps: int | None = None,
    stations: Sequence[str] = (),
    verbose: bool = False,
    connect_timeout: int = DEFAULT_SSH_CONNECT_TIMEOUT_SEC,
) -> list[str]:
    """Build the ``rsync`` command for one previous-day folder transfer.

    - Non-verbose dry-run emits machine-readable ``%i\\t%l\\t%n`` lines so
      ``pull_remote_archive`` can print a concise per-directory summary instead
      of dumping hundreds of individual file paths.
    - Non-verbose ``--apply`` uses ``--info=progress2,stats1`` (clean overall
      progress bar + summary stats without per-file spam).
    - ``verbose=True`` enables full per-file listing (``-v --itemize-changes --stats``).
    """
    ssh_cmd = " ".join(["ssh", *_ssh_base_options(connect_timeout)])
    cmd = [
        rsync_bin,
        "-a",
        "--partial",
        "-e",
        ssh_cmd,
    ]
    if verify_checksum:
        cmd.append("--checksum")
    if delete_remote:
        cmd.append("--remove-source-files")
    if bwlimit_kbps is not None and bwlimit_kbps > 0:
        cmd.append(f"--bwlimit={int(bwlimit_kbps)}")

    if verbose:
        cmd.extend(["-v", "--itemize-changes", "--stats"])
        if apply:
            cmd.append("--info=progress2")
        else:
            cmd.append("--dry-run")
    else:
        if apply:
            cmd.append("--info=progress2,stats1")
        else:
            cmd.extend(["--dry-run", "--out-format=%i\t%l\t%n"])

    if stations:
        for st in stations:
            clean_st = st.strip().strip("/")
            if clean_st:
                cmd.extend(["--include", f"{clean_st}/", "--include", f"{clean_st}/***"])
        cmd.extend(["--exclude", "*"])

    src = f"{ssh_host}:{remote_day_path.rstrip('/')}/"
    dst = f"{str(local_day_path).rstrip('/')}/"
    cmd.extend([src, dst])
    return cmd


def build_remote_prune_command(
    ssh_host: str,
    remote_day_path: str,
    *,
    ssh_bin: str = "ssh",
    connect_timeout: int = DEFAULT_SSH_CONNECT_TIMEOUT_SEC,
) -> list[str]:
    """Build the SSH command to delete only completely empty directories under ``remote_day_path``."""
    quoted_day = shlex.quote(remote_day_path.rstrip("/"))
    remote_cmd = f"if [ -d {quoted_day} ]; then find {quoted_day} -depth -type d -empty -delete; fi"
    return [ssh_bin, *_ssh_base_options(connect_timeout), ssh_host, remote_cmd]


@contextmanager
def _acquire_pull_lock() -> Iterator[None]:
    """Prevent overlapping ``taranga pull --apply`` runs (e.g. from cron)."""
    lock_path = Path(tempfile.gettempdir()) / PULL_LOCK_FILENAME
    lock_fd = lock_path.open("w", encoding="utf-8")
    try:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError(
                f"Another `taranga pull --apply` process is already running (lock: {lock_path})."
            ) from exc
        yield
    finally:
        try:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
        finally:
            lock_fd.close()


def pull_remote_archive(
    ssh_host: str,
    remote_archive_dir: str,
    local_archive_dir: Path,
    *,
    apply: bool = False,
    delete_remote: bool = True,
    verify_checksum: bool = False,
    normalize_weekday_dir: bool = True,
    bwlimit_kbps: int | None = None,
    target_dates: set[date] | None = None,
    stations: Sequence[str] = (),
    verbose: bool = False,
    connect_timeout: int = DEFAULT_SSH_CONNECT_TIMEOUT_SEC,
) -> PullSummary:
    """Move completed previous-day FM archive folders from OCI Ampere to local Ubuntu."""
    ssh_bin, rsync_bin = require_pull_tools()

    t0 = time.monotonic()
    remote_today, remote_dirs = inspect_remote_archive(
        ssh_host,
        remote_archive_dir,
        ssh_bin=ssh_bin,
        connect_timeout=connect_timeout,
    )
    cutoff_date, eligible, skipped = plan_remote_pull_days(
        remote_dirs,
        remote_archive_dir,
        local_archive_dir,
        remote_today=remote_today,
        target_dates=target_dates,
        normalize_weekday_dir=normalize_weekday_dir,
    )

    mode_label = "APPLY" if apply else "DRY RUN"
    delete_label = "delete verified remote files + empty dirs" if delete_remote else "keep remote files (copy-only)"
    print(f"=== FM Archive Remote Pull [{mode_label}] ===", flush=True)
    print(f"Remote host    : {ssh_host}", flush=True)
    print(f"Remote archive : {remote_archive_dir}", flush=True)
    print(f"Local archive  : {local_archive_dir}", flush=True)
    print(f"Remote today   : {remote_today.isoformat()} (pulling dates strictly before {cutoff_date.isoformat()})", flush=True)
    print(
        f"Transfer mode  : {delete_label} | "
        f"pre_checksum={'on' if verify_checksum else 'off'} (transfer checksum always on)",
        flush=True,
    )
    if stations:
        print(f"Station filter : {', '.join(stations)}", flush=True)

    if skipped:
        print("\n--- Skipped Remote Folders ---", flush=True)
        for folder, reason in skipped:
            print(f"  [skip] {folder} ({reason})", flush=True)

    summary = PullSummary(
        remote_today=remote_today,
        cutoff_date=cutoff_date,
        eligible=eligible,
        skipped=skipped,
    )

    if not eligible:
        print("\nNo completed previous-day folders to pull.", flush=True)
        return summary

    print(f"\n--- Eligible Previous-Day Folders ({len(eligible)}) ---", flush=True)
    for item in eligible:
        print(f"  - {item.remote_name} -> {item.local_path}", flush=True)

    def _run_transfers() -> None:
        for idx, item in enumerate(eligible, start=1):
            t_day = time.monotonic()
            print(
                f"\n[{idx}/{len(eligible)}] {'Moving' if (apply and delete_remote) else 'Previewing' if not apply else 'Copying'} "
                f"{ssh_host}:{item.remote_path}/ -> {item.local_path}/ ...",
                flush=True,
            )
            if apply:
                item.local_path.mkdir(parents=True, exist_ok=True)

            rsync_cmd = build_rsync_command(
                ssh_host,
                item.remote_path,
                item.local_path,
                rsync_bin=rsync_bin,
                apply=apply,
                delete_remote=delete_remote,
                verify_checksum=verify_checksum,
                bwlimit_kbps=bwlimit_kbps,
                stations=stations,
                verbose=verbose,
                connect_timeout=connect_timeout,
            )
            if verbose:
                print(f"  [cmd] {' '.join(shlex.quote(arg) for arg in rsync_cmd)}", flush=True)

            # In non-verbose dry-run mode, capture rsync's itemized output and display
            # a compact per-directory breakdown instead of listing every MP3 file.
            capture_dir_summary = (not apply) and (not verbose)
            if capture_dir_summary:
                proc = subprocess.run(rsync_cmd, capture_output=True, text=True)
            else:
                proc = subprocess.run(rsync_cmd)

            if proc.returncode != 0:
                if capture_dir_summary and proc.stderr:
                    print(proc.stderr.strip(), file=sys.stderr, flush=True)
                print(
                    f"ERROR: rsync failed for {item.remote_name} (exit {proc.returncode}); "
                    "skipping remote directory cleanup for safety.",
                    file=sys.stderr,
                    flush=True,
                )
                summary.failed += 1
                continue

            summary.transferred += 1
            if capture_dir_summary:
                rows, total_files, total_bytes = summarize_rsync_dry_run_by_dir(proc.stdout or "")
                if rows:
                    max_dir_len = max(len(d) for d, _, _ in rows)
                    for dir_label, f_cnt, b_cnt in rows:
                        print(
                            f"  - {dir_label.ljust(max_dir_len)} : {f_cnt:>4d} file(s), {_format_bytes(b_cnt)}",
                            flush=True,
                        )
                    print(
                        f"  Total: {total_files} file(s), {_format_bytes(total_bytes)} "
                        f"across {len(rows)} folder(s) "
                        f"(pass -v to list individual files)",
                        flush=True,
                    )
                else:
                    print(
                        f"  No pending files to transfer in {item.remote_name} "
                        "(already synced locally; empty remote dirs would be pruned).",
                        flush=True,
                    )

            if apply and delete_remote:
                prune_cmd = build_remote_prune_command(
                    ssh_host,
                    item.remote_path,
                    ssh_bin=ssh_bin,
                    connect_timeout=connect_timeout,
                )
                prune_proc = subprocess.run(prune_cmd, capture_output=True, text=True)
                if prune_proc.returncode != 0:
                    err = (prune_proc.stderr or prune_proc.stdout).strip()
                    print(
                        f"WARNING: Could not prune empty remote dirs under {item.remote_path}: {err}",
                        file=sys.stderr,
                        flush=True,
                    )
                else:
                    print(
                        f"  [cleanup] Verified transfer & pruned empty remote dirs under {item.remote_path} "
                        f"in {time.monotonic() - t_day:.1f}s",
                        flush=True,
                    )
            elif not apply:
                print(
                    f"  [dry-run] Would transfer {item.remote_name} -> {item.local_name}"
                    + (" and prune empty remote dirs" if delete_remote else ""),
                    flush=True,
                )
            else:
                print(
                    f"  [ok] Copied {item.remote_name} -> {item.local_path} in {time.monotonic() - t_day:.1f}s",
                    flush=True,
                )

    if apply:
        with _acquire_pull_lock():
            _run_transfers()
    else:
        _run_transfers()

    elapsed = time.monotonic() - t0
    if not apply:
        print(
            f"\n[pull] Dry-run complete ({summary.transferred}/{len(eligible)} folder(s) previewed in {elapsed:.1f}s). "
            "Pass --apply to move files and delete verified remote sources.",
            flush=True,
        )
    else:
        print(
            f"\n[pull] Done: {summary.transferred} folder(s) succeeded, {summary.failed} failed in {elapsed:.1f}s.",
            flush=True,
        )
    return summary
