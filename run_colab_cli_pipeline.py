"""Local CLI orchestrator for end-to-end Kannada radio schedule transcription via google-colab-cli.

Pipeline steps:
1. Upload local .wav files to Google Drive using `rclone`.
2. Provision a Colab T4 session via `google-colab-cli`, mount Drive, run
   `colab/kannada_to_text_separate_lines.py`, and release the session.
3. Pull generated `*_kannada.txt` transcripts (and timing log) from Google Drive.
4. Run `extract_kannada_radio_schedule.py` locally to build the integrated schedule.
"""

import argparse
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

DEFAULT_LOCAL_WAV_DIR = Path("wav_1800")
DEFAULT_LOCAL_TXT_DIR = Path("wav_1800/transcripts")
DEFAULT_DRIVE_REMOTE = "gdrive"
DEFAULT_DRIVE_DIR = "kannada_audio/fm_schedules"
DEFAULT_COLAB_SCRIPT = Path("colab/kannada_to_text_separate_lines.py")
DEFAULT_SESSION_NAME = "kannada_t4_asr"


def run_cmd(cmd: list[str], dry_run: bool = False) -> None:
    """Print and execute a subprocess command, raising on non-zero exit."""
    print(f"$ {shlex.join(cmd)}")
    if dry_run:
        return
    subprocess.run(cmd, check=True)


def require_binary(name: str, install_hint: str, dry_run: bool) -> None:
    """Verify that an external CLI tool is available on PATH."""
    if dry_run:
        return
    if shutil.which(name) is None:
        print(f"[-] ERROR: '{name}' not found on PATH. {install_hint}")
        sys.exit(1)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Upload WAVs -> Run Colab T4 via google-colab-cli -> Pull TXTs -> Extract schedule."
    )
    parser.add_argument(
        "--local-wav-dir",
        type=Path,
        default=DEFAULT_LOCAL_WAV_DIR,
        help=f"Local directory containing .wav files (default: {DEFAULT_LOCAL_WAV_DIR}).",
    )
    parser.add_argument(
        "--local-txt-dir",
        type=Path,
        default=DEFAULT_LOCAL_TXT_DIR,
        help=f"Local directory to store pulled *_kannada.txt files (default: {DEFAULT_LOCAL_TXT_DIR}).",
    )
    parser.add_argument(
        "--drive-remote",
        default=DEFAULT_DRIVE_REMOTE,
        help=f"Configured rclone remote name for Google Drive (default: {DEFAULT_DRIVE_REMOTE}).",
    )
    parser.add_argument(
        "--drive-dir",
        default=DEFAULT_DRIVE_DIR,
        help=f"Folder path inside Google Drive (default: {DEFAULT_DRIVE_DIR}).",
    )
    parser.add_argument(
        "--colab-script",
        type=Path,
        default=DEFAULT_COLAB_SCRIPT,
        help=f"Colab ASR script to execute remotely (default: {DEFAULT_COLAB_SCRIPT}).",
    )
    parser.add_argument(
        "--session",
        default=DEFAULT_SESSION_NAME,
        help=f"Colab session name (default: {DEFAULT_SESSION_NAME}).",
    )
    parser.add_argument("--skip-upload", action="store_true", help="Skip Step 1 (rclone upload).")
    parser.add_argument("--skip-colab", action="store_true", help="Skip Step 2 (Colab T4 execution).")
    parser.add_argument("--skip-download", action="store_true", help="Skip Step 3 (rclone download).")
    parser.add_argument("--skip-extract", action="store_true", help="Skip Step 4 (local schedule extraction).")
    parser.add_argument("--dry-run", action="store_true", help="Print commands without executing them.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    remote_target = f"{args.drive_remote}:{args.drive_dir}"

    if not args.skip_upload or not args.skip_download:
        require_binary("rclone", "Install rclone and run 'rclone config' for Google Drive.", args.dry_run)
    if not args.skip_colab:
        require_binary("colab", "Install with: uv tool install google-colab-cli && colab login", args.dry_run)
        if not args.colab_script.is_file():
            print(f"[-] ERROR: Colab script not found: {args.colab_script}")
            sys.exit(1)

    # Step 1: Upload local .wav files to Google Drive
    if not args.skip_upload:
        if not args.dry_run and not args.local_wav_dir.is_dir():
            print(f"[-] ERROR: Local WAV directory not found: {args.local_wav_dir}")
            sys.exit(1)
        print("\n[1/4] Uploading .wav files to Google Drive...")
        run_cmd(
            ["rclone", "copy", str(args.local_wav_dir), remote_target, "--include", "*.wav"],
            dry_run=args.dry_run,
        )

    # Step 2: Provision T4 GPU on Colab, mount Drive, execute script, and tear down
    if not args.skip_colab:
        print("\n[2/4] Running ASR script on Google Colab T4 via google-colab-cli...")
        session_started = False
        try:
            run_cmd(["colab", "new", "--gpu", "T4", "-s", args.session], dry_run=args.dry_run)
            session_started = True
            run_cmd(["colab", "drivemount", "-s", args.session], dry_run=args.dry_run)
            run_cmd(["colab", "exec", "-s", args.session, "-f", str(args.colab_script)], dry_run=args.dry_run)
        finally:
            if session_started:
                print("\n[cleanup] Releasing Colab T4 session...")
                try:
                    run_cmd(["colab", "stop", "-s", args.session], dry_run=args.dry_run)
                except subprocess.CalledProcessError as exc:
                    print(f"[!] Warning: failed to stop Colab session '{args.session}': {exc}")

    # Step 3: Pull generated *_kannada.txt transcripts and timing log from Google Drive
    if not args.skip_download:
        print("\n[3/4] Pulling transcripts from Google Drive...")
        if not args.dry_run:
            args.local_txt_dir.mkdir(parents=True, exist_ok=True)
        run_cmd(
            [
                "rclone",
                "copy",
                remote_target,
                str(args.local_txt_dir),
                "--include",
                "*_kannada.txt",
                "--include",
                "transcription_timing_debug.txt",
            ],
            dry_run=args.dry_run,
        )

    # Step 4: Extract integrated schedule locally
    if not args.skip_extract:
        extract_script = Path("extract_kannada_radio_schedule.py")
        if not args.dry_run and not extract_script.is_file():
            print(f"[-] ERROR: Extractor script not found: {extract_script}")
            sys.exit(1)
        print("\n[4/4] Extracting integrated radio schedule locally...")
        run_cmd(
            [sys.executable, str(extract_script), "--input", str(args.local_txt_dir), "--timestamps-only"],
            dry_run=args.dry_run,
        )

    print("\nPipeline complete.")


if __name__ == "__main__":
    main()
