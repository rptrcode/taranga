# ತರಂಗ (Taranga) — FM Schedule Web UI & FastAPI Server

This document describes the architecture, design decisions, file layout, REST API endpoints, local usage, and production deployment workflow for the **ತರಂಗ (Taranga)** FM Radio Program Schedule Web UI and its FastAPI backend.

---

## UI Preview

| Light Mode (Schedule & Archive Coverage) | Dark Mode (Station Schedule) |
| :---: | :---: |
| ![Light Mode](../docs/screenshots/schedule-light.png) | ![Dark Mode](../docs/screenshots/schedule-dark.png) |

**Tags View & Inline Tag Picker:**

![Tags View](../docs/screenshots/tags-view.png)

---

## 1. Architecture Overview

The web application is split into **four clean layers** so each concern can be maintained, tested, or replaced independently:

```text
Browser (web/index.html)
  ├── GET /                     ──► Static Web UI (HTML/CSS/JS + web/data/*.json)
  ├── GET /archive/<rel_path>   ──► Starlette FileResponse (HTTP Range / 206 MP3 seeking)
  └── /api/tags* & /api/settings──► FastAPI REST API (taranga/web_app.py)
                                        └── TagStore (taranga/tag_store.py)
                                              └── SQLite (web/tags.db, WAL mode)
```

---

## 2. Key Design Decisions

| Decision | Choice | Rationale |
|---|---|---|
| **Web framework** | **FastAPI + Uvicorn** | Replaces Python's stdlib `http.server` with a production-ready ASGI server suitable for OCI Ampere. Gives automatic Pydantic request validation, interactive API docs at `/docs`, and native HTTP `Range` support via Starlette's `FileResponse`. |
| **Module split** | `tag_store.py` + `web_app.py` + `server.py` | Keeps SQLite persistence, HTTP routing, and process lifecycle (`start`/`stop`/`status`) decoupled. `web/serve.py` is reduced to a thin wrapper so there is zero duplicated server code. |
| **Application factory** | `create_app(web_dir, archive_dir, db_path)` | Avoids module-level globals so tests, CLI commands, and different deployments can pass custom directories cleanly. |
| **Tag persistence** | **SQLite (`web/tags.db`) in WAL mode** | Zero external DB service to manage, survives browser/server restarts, safe for concurrent reads/writes with `threading.Lock` + WAL. |
| **Denormalized tag rows** | Store `program_kn`, `program_en`, `station_name`, `archive_files_json` alongside `(station_id, schedule_date, slot_time, tag)` | Lets the **Tags** view browse and play tagged audio across *all* stations in a single SQLite query without loading every station's JSON file. |
| **Tag uniqueness & rename** | `COLLATE NOCASE` + merge-on-rename | Prevents `"Music"` vs `"music"` duplicates. Renaming `"Music"` → `"Folk"` on a program that already has `"Folk"` merges cleanly instead of failing on the `UNIQUE` constraint. |
| **Frontend** | Single static `web/index.html` (no build step) | Keeps UI simple, fast, and zero-dependency; works seamlessly behind Nginx/Caddy or directly from FastAPI. |
| **Authentication** | **Deferred for now** | Kept open during active development. When exposing publicly on OCI, add a FastAPI dependency (`Depends(require_auth)`) on write routes (`POST`/`DELETE` under `/api/tags`) so visitors can browse/listen read-only while only admins edit tags. |

---

## 3. File Reference

### Backend (`taranga/taranga/`)
- **`tag_store.py`** — Pure-Python SQLite repository (`TagStore` class).
  - Creates `program_tags` table and indexes on startup (`init_db()`).
  - Methods: `list_tags()`, `list_tagged_programs(tag_filter)`, `add_tags(...)`, `remove_tag(...)`, `rename_tag(old_tag, new_tag)`.
- **`web_app.py`** — FastAPI application factory (`create_app()`).
  - Pydantic request models: `AddTagRequest`, `DeleteTagRequest`, `RenameTagRequest`.
  - Selective GZip middleware (`_SelectiveGZipMiddleware`) compressing JSON/HTML/API responses (`>= 1 KiB`) by ~85% while bypassing `/archive/` so MP3 HTTP `Range` seeking is unaffected.
  - Routes: `/api/health`, `/api/tags`, `/api/tags/programs`, `/api/tags/rename`, `/api/settings`, `/archive/{rel_path:path}` (with `is_relative_to()` path-traversal guard), and `/` (`StaticFiles(..., html=True)` mounted last).
- **`server.py`** — Uvicorn runner & daemon lifecycle manager.
  - Exposes `serve_forever()`, `start_server()`, `stop_server()`, `server_status()`, and `resolve_web_dir()` used by `taranga server`.
  - Stores daemon PID/state in `/tmp/taranga-server.json` and logs in `/tmp/taranga-server.log`.

### Web Directory (`web/`)
- **`web/index.html`** — Complete single-page frontend:
  - Station switcher (retains selected date when switching stations).
  - Compact display language toggle in the schedule header (`KN + EN` default | `All` | `KN` | `EN` | `Rom`, persisted in `localStorage`) with automatic fallback when a language is missing on a slot.
  - Calendar date picker, time-slot filter (`1000 (10:00)` across days), **Regular Programs** view (with expandable per-day `N days ▾` descriptions), and **Tags** view.
  - Fast pre-indexed search (`_searchText` built once on JSON load + 150ms input debounce + 200-row paginated batch rendering with **Show 200 more / Show all**) matching Kannada (`program.kn`), English (`program.en`), and Romanized Kannada/Kanglish (`program.rom`, e.g. `chitrageethe`, `vanitha`, `krishiranga`) with `<mark>` highlighting and **All dates**, **All stations**, and **Archived only** filters.
  - Inline per-program tagging under the **Time** column and in the **Player bar** (with clickable existing-tag picker, `×` remove, and `✎` rename in Tags view).
  - Archive coverage badges (`Archived (N) ▾`, `Partial (N) ▾`, `Missing`) with clickable per-file MP3 playback.
  - Integrated MP3 player with queue support, **auto-seek to scheduled program time** (e.g., `06:10` program inside a `0606_*.mp3` file automatically seeks to `04:00`), and **detachable/movable layouts** (dock Bottom `⬓`, Left `◧`, Right `◨`, draggable Float `❐` with saved position, and standalone Pop-out window `↗`).
- **`web/serve.py`** — Standalone launcher (`python3 web/serve.py`) that delegates directly to `taranga.server.serve_forever`.
- **`web/data/stations.json`** — Station manifest generated by `taranga extract-schedule`.
- **`web/data/<station_id>.json`** — Per-station schedule JSON files (`days`, `regular_programs`, `archive_files`).
- **`web/tags.db`** — SQLite database storing user-created topic tags and UI settings (created automatically on first server start).

---

## 4. REST API Reference

Interactive Swagger documentation is available at **`http://localhost:8069/docs`** whenever the server is running.

| Method & Path | Purpose |
|---|---|
| `GET /api/health` | Liveness check returning resolved `web_dir`, `archive_dir`, and `db_path`. |
| `GET /api/tags` | Returns `{"tags": [{"tag", "count"}], "by_program": {"station|date|time": [...]}}`. |
| `GET /api/tags/programs?tag=<name>` | Returns tagged programs (filtered by `tag`, or all tagged programs if omitted) including `archive_files`. |
| `POST /api/tags` | Attaches one or more tags (comma-separated `tag` or `tags` list) to a program. Returns `201 Created`. |
| `DELETE /api/tags` | Removes a tag from a program (accepts JSON body or query params `station_id`, `schedule_date`, `slot_time`, `tag`). |
| `POST /api/tags/rename` | Renames `old_tag` → `new_tag` across all attached programs, merging duplicates cleanly. |
| `GET /api/settings` | Returns persisted UI settings (`theme`, `font_size`, `default_player_mode`, `auto_seek_enabled`, etc.) merged with defaults. |
| `PUT / POST /api/settings` | Saves one or more user settings to the SQLite `user_settings` table. |
| `POST /api/settings/reset` | Resets all saved user settings back to defaults. |
| `GET / HEAD /archive/{rel_path}` | Streams an archived MP3 with HTTP `Range` (`206 Partial Content`) seeking. |

---

## 5. Refreshing Data & Running Locally

### Refresh station schedule JSONs (with archive MP3 presence)
```bash
PYTHONPATH=taranga .venv/bin/python -m taranga extract-schedule \
  --config config.json \
  --input fm_schedules \
  --output-web-dir web/data \
  --archive-dir /path/to/fm_archive
```

### Start via `taranga` CLI (recommended)
```bash
# Start in background (default port 8069)
taranga server start

# Check status / stop
taranga server status
taranga server stop

# Or run in foreground with custom port/archive
taranga server start --port 8069 --archive-dir /path/to/fm_archive --foreground
```

### Auto-start on Ubuntu boot (`systemd --user` with `Linger=yes`)
With `loginctl enable-linger $USER` enabled, `~/.config/systemd/user/taranga.service` starts `taranga server start --foreground --port 8069` automatically at boot:
```bash
systemctl --user status taranga.service
systemctl --user restart taranga.service
journalctl --user -u taranga.service -f
```

### Start via `web/serve.py`
```bash
.venv/bin/python web/serve.py --port 8000 --archive-dir /path/to/fm_archive --db-path web/tags.db
```

---

## 6. Deploying on OCI Ampere (Production)

1. **Install dependencies** in the server's `.venv`:
   ```bash
   pip install -e ./taranga
   ```
2. **Run under `systemd`** (bound to `127.0.0.1:8069` behind Nginx or Caddy):
   ```ini
   [Unit]
   Description=ತರಂಗ (Taranga) FM Schedule FastAPI Web UI
   After=network.target

   [Service]
   User=ubuntu
   WorkingDirectory=/path/to/kannada_translate_schedule
   ExecStart=/path/to/kannada_translate_schedule/.venv/bin/python -m taranga.server \
     --port 8069 \
     --web-dir /path/to/kannada_translate_schedule/web \
     --archive-dir /path/to/fm_archive \
     --db-path /path/to/kannada_translate_schedule/web/tags.db
   Restart=always

   [Install]
   WantedBy=multi-user.target
   ```
3. **Reverse proxy (Caddy example)** for automatic HTTPS:
   ```caddyfile
   fm.yourdomain.com {
       reverse_proxy 127.0.0.1:8069
   }
   ```
4. **Adding Auth later**: Add a FastAPI dependency (e.g., HTTP Basic Auth or `X-API-Key` checked against an environment variable) on `POST /api/tags`, `DELETE /api/tags`, and `POST /api/tags/rename` in `taranga/web_app.py`.
