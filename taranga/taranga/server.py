"""Uvicorn server runner and background lifecycle manager for the FM schedule web UI.

This module intentionally stays thin:
- HTTP routing & MP3 Range streaming live in ``web_app.py`` (FastAPI).
- SQLite tag persistence lives in ``tag_store.py`` (TagStore).
- This module manages ``start``, ``stop``, ``status``, PID/log state, and
  invoking Uvicorn.
"""

from __future__ import annotations

import argparse
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import uvicorn

from .web_app import create_app

DEFAULT_SERVER_PORT = 8069


def _state_dir() -> Path:
    return Path(tempfile.gettempdir())


def pid_file_path() -> Path:
    return _state_dir() / "taranga-server.json"


def log_file_path() -> Path:
    return _state_dir() / "taranga-server.log"


def resolve_web_dir(explicit: Path | None = None, output_web_dir: str | None = None) -> Path:
    """Find the directory containing the web UI (``index.html``)."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(explicit)
    if output_web_dir:
        candidates.append(Path(output_web_dir).parent)
    candidates.extend(
        [
            Path.cwd() / "web",
            Path(__file__).resolve().parent.parent.parent / "web",
            Path(__file__).resolve().parent.parent / "web",
        ]
    )
    for cand in candidates:
        if (cand / "index.html").is_file():
            return cand.resolve()
    raise FileNotFoundError(
        "Could not locate web/index.html. Pass --web-dir <path> pointing to the web/ directory."
    )


def _is_pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _read_server_state() -> dict | None:
    p = pid_file_path()
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        p.unlink(missing_ok=True)
        return None
    pid = data.get("pid")
    if not isinstance(pid, int) or not _is_pid_running(pid):
        p.unlink(missing_ok=True)
        return None
    return data


def serve_forever(
    web_dir: Path,
    archive_dir: Path,
    port: int,
    db_path: Path | None = None,
    host: str = "0.0.0.0",
) -> None:
    """Run the FastAPI web application under Uvicorn in the current process."""
    resolved_db = db_path if db_path is not None else (web_dir / "tags.db")
    app = create_app(web_dir=web_dir, archive_dir=archive_dir, db_path=resolved_db)

    systemd_unit = os.environ.get("FM_ORGANIZER_SYSTEMD_UNIT", "").strip()
    my_pid = os.getpid()
    state: dict[str, object] = {
        "pid": my_pid,
        "port": port,
        "web_dir": str(web_dir),
        "archive_dir": str(archive_dir),
        "db_path": str(resolved_db),
        "log": f"journalctl --user -u {systemd_unit}" if systemd_unit else str(log_file_path()),
    }
    if systemd_unit:
        state["systemd_unit"] = systemd_unit
    try:
        pid_file_path().write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass

    print(
        f"Serving FastAPI web UI at http://localhost:{port} "
        f"(web: {web_dir}, archive: {archive_dir}, tags db: {resolved_db})",
        flush=True,
    )
    try:
        uvicorn.run(app, host=host, port=port, log_level="info")
    finally:
        # Clean up our state file on graceful shutdown only if it still points to us.
        try:
            p = pid_file_path()
            if p.is_file():
                current = json.loads(p.read_text(encoding="utf-8"))
                if current.get("pid") == my_pid:
                    p.unlink(missing_ok=True)
        except (OSError, json.JSONDecodeError):
            pass


def start_server(
    web_dir: Path,
    archive_dir: Path,
    port: int = DEFAULT_SERVER_PORT,
    *,
    db_path: Path | None = None,
    foreground: bool = False,
) -> int:
    """Start the FastAPI web server (background daemon by default)."""
    existing = _read_server_state()
    if existing is not None:
        print(
            f"Server is already running (PID {existing['pid']}) at http://localhost:{existing['port']}"
        )
        return 0

    if foreground:
        serve_forever(web_dir, archive_dir, port, db_path=db_path)
        return 0

    log_path = log_file_path()
    cmd = [
        sys.executable,
        "-m",
        "taranga.server",
        "--port",
        str(port),
        "--web-dir",
        str(web_dir),
        "--archive-dir",
        str(archive_dir),
    ]
    if db_path is not None:
        cmd.extend(["--db-path", str(db_path)])

    with log_path.open("ab") as log_f:
        proc = subprocess.Popen(
            cmd,
            stdout=log_f,
            stderr=log_f,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )

    # Poll briefly until Uvicorn is listening on the port (or exits early on error).
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            break
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.15):
                break
        except OSError:
            time.sleep(0.1)
    if proc.poll() is not None:
        reason = ""
        try:
            lines = [
                ln.strip()
                for ln in log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                if ln.strip()
            ]
            if lines:
                reason = f": {lines[-1]}"
        except OSError:
            pass
        print(
            f"ERROR: Server failed to start on port {port}{reason} (log: {log_path})",
            file=sys.stderr,
        )
        return 1

    state = {
        "pid": proc.pid,
        "port": port,
        "web_dir": str(web_dir),
        "archive_dir": str(archive_dir),
        "db_path": str(db_path if db_path is not None else (web_dir / "tags.db")),
        "log": str(log_path),
    }
    pid_file_path().write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    print(
        f"Server started at http://localhost:{port} (PID {proc.pid}, archive: {archive_dir})\n"
        f"API docs: http://localhost:{port}/docs\n"
        f"Log file: {log_path}"
    )
    return 0


def stop_server() -> int:
    """Stop the background or systemd-managed web server if running."""
    state = _read_server_state()
    if state is None:
        print("Server is not running.")
        return 0

    systemd_unit = str(state.get("systemd_unit") or "").strip()
    if systemd_unit:
        proc = subprocess.run(
            ["systemctl", "--user", "stop", systemd_unit],
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            print(f"ERROR: Could not stop systemd unit {systemd_unit}: {err}", file=sys.stderr)
            return 1
        pid_file_path().unlink(missing_ok=True)
        print(f"Stopped systemd service {systemd_unit} (PID {state['pid']}).")
        return 0

    pid = int(state["pid"])
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError as exc:
        pid_file_path().unlink(missing_ok=True)
        print(f"ERROR: Could not stop PID {pid}: {exc}", file=sys.stderr)
        return 1

    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and _is_pid_running(pid):
        time.sleep(0.1)

    if _is_pid_running(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass

    pid_file_path().unlink(missing_ok=True)
    print(f"Server stopped (PID {pid}).")
    return 0


def server_status() -> int:
    """Print current server status."""
    state = _read_server_state()
    if state is None:
        print("Server is not running.")
        return 0
    systemd_unit = str(state.get("systemd_unit") or "").strip()
    extra = f", systemd: {systemd_unit}" if systemd_unit else ""
    print(
        f"Server is running (PID {state['pid']}) at http://localhost:{state['port']} "
        f"(archive: {state['archive_dir']}{extra})"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Internal entrypoint for taranga FastAPI server.")
    parser.add_argument("--port", type=int, default=DEFAULT_SERVER_PORT)
    parser.add_argument("--web-dir", type=Path, required=True)
    parser.add_argument("--archive-dir", type=Path, required=True)
    parser.add_argument("--db-path", type=Path, default=None)
    args = parser.parse_args(argv)
    serve_forever(args.web_dir, args.archive_dir, args.port, db_path=args.db_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
