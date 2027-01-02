"""Remote Colab batch script builder and pending-WAV date filter helpers."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import textwrap

from ..models import parse_date_dir
from .batcher import extract_ddmmyy


def resolve_allowed_wav_dates(
    wav_items: list[tuple[str, Path]],
    *,
    date_mode: str,
    dates: list[str],
    last_days: int,
    today: date,
) -> set[str] | None:
    """Resolve allowed `DDMMYY` date tokens for Colab WAV filtering (`None` means all)."""
    if date_mode == "today":
        return {today.strftime("%d%m%y")}
    if date_mode == "custom":
        return {d.strip() for d in dates if d.strip()}
    if date_mode == "last_days":
        completed: list[tuple[date, str]] = []
        seen: set[str] = set()
        for _st, wp in wav_items:
            ddmm = extract_ddmmyy(wp.name)
            if ddmm in seen:
                continue
            parsed = parse_date_dir(ddmm)
            if parsed is not None and parsed < today:
                seen.add(ddmm)
                completed.append((parsed, ddmm))
        completed.sort(key=lambda item: item[0])
        return {ddmm for _d, ddmm in completed[-max(1, last_days) :]}
    return None


def build_remote_batch_exec_code(
    batch_idx: int,
    only_dates: list[str],
    wav_bundle_count: int = 0,
    *,
    file_group_size: int = 1,
) -> str:
    """Build remote Python code that checkpoints one completed transcript at a time."""
    dates_arg = f'            "--only-dates",\n            "{",".join(only_dates)}",\n' if only_dates else ""
    bundle_list = [f'"/content/batch_{batch_idx}_meta.tar.gz"'] + [
        f'"/content/batch_{batch_idx}_wav_{k}.tar.gz"' for k in range(1, max(0, wav_bundle_count) + 1)
    ]
    bundles_literal = ", ".join(bundle_list)
    return textwrap.dedent(
        f"""\
        import os
        from pathlib import Path
        import shutil
        import subprocess
        import sys
        import tarfile

        work_dir = Path("/content/work")
        bundle_tars = [Path(p) for p in [{bundles_literal}]]
        results_tar = Path("/content/results_{batch_idx}.tar.gz")

        if work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(parents=True, exist_ok=True)

        for bundle_tar in bundle_tars:
            with tarfile.open(bundle_tar, "r:gz") as tar:
                try:
                    tar.extractall(work_dir, filter="data")
                except TypeError:
                    tar.extractall(work_dir)
            bundle_tar.unlink(missing_ok=True)

        env = os.environ.copy()
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["HF_XET_HIGH_PERFORMANCE"] = "1"
        env["TQDM_DISABLE"] = "1"
        env["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
        env["VLLM_USE_FLASHINFER_SAMPLER"] = "0"

        cmd = [
            sys.executable,
            "-u",
            "/content/daily_merged_pipeline.py",
            "--audio-dir",
            str(work_dir),
            "--no-drive",
            "--file-group-size",
            "{max(1, int(file_group_size))}",
{dates_arg}        ]
        proc = subprocess.Popen(
            cmd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        rc = 1
        try:
            assert proc.stdout is not None
            for line in proc.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
            rc = proc.wait()
        finally:
            if proc.stdout is not None:
                proc.stdout.close()
            # A later file can fail after earlier daily transcripts are complete.
            # Always return those durable outputs so OCI can keep their WAVs cleared.
            with tarfile.open(results_tar, "w:gz") as out:
                for p in sorted(work_dir.rglob("*")):
                    if p.is_file() and (p.suffix == ".txt" or p.name == ".combined_manifest.json"):
                        out.add(p, arcname=p.relative_to(work_dir).as_posix())
        if rc != 0:
            raise SystemExit(rc)
        print("BATCH_DONE", results_tar, flush=True)
        """
    )
