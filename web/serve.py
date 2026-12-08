"""Standalone CLI launcher for the Taranga FM schedule FastAPI web server.

Delegates directly to ``taranga.server.serve_forever`` so there is a single
source of truth for the FastAPI application, MP3 archive streaming, and SQLite
tag database.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent
REPO_ROOT = WEB_DIR.parent
DEFAULT_ARCHIVE_DIR = Path("/home/sptr/code/scraper/fm_archive")
DEFAULT_DB_PATH = WEB_DIR / "tags.db"

# Allow running `python3 web/serve.py` even without editable-installing taranga.
_PKG_DIR = REPO_ROOT / "taranga"
if _PKG_DIR.is_dir() and str(_PKG_DIR) not in sys.path:
    sys.path.insert(0, str(_PKG_DIR))

from taranga.server import serve_forever  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve FM schedule web UI (FastAPI + Uvicorn).")
    parser.add_argument("--port", type=int, default=8000, help="HTTP port (default: 8000).")
    parser.add_argument(
        "--archive-dir",
        type=Path,
        default=DEFAULT_ARCHIVE_DIR,
        help=f"Archive root directory (default: {DEFAULT_ARCHIVE_DIR}).",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=DEFAULT_DB_PATH,
        help=f"SQLite database path for program tags (default: {DEFAULT_DB_PATH}).",
    )
    args = parser.parse_args()
    serve_forever(web_dir=WEB_DIR, archive_dir=args.archive_dir, port=args.port, db_path=args.db_path)


if __name__ == "__main__":
    main()
