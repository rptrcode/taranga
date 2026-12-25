# Taranga Rewrite Plan

Feature-by-feature refactoring roadmap for migrating the legacy **ತರಂಗ (Taranga)** web application (`/home/sptr/code/scraper/kannada_translate_schedule/`) into `/home/sptr/code/scraper/taranga-rewrite/` following the architecture and coding standards in `AGENTS.md`.

## Guiding Principles
- **Modular Monolith & Strict Module Contracts:** Prefer well-bounded in-process modules (no microservices/micro-frontends). Backend features live under `app/modules/<feature>/` (`__init__.py`, `schemas.py`, `models.py`, `interfaces.py`, `repository.py`, `service.py`, `router.py`, `dependencies.py`). Frontend features mirror the same names under `static/js/modules/<feature>/` (`<feature>Api.js`, `<feature>View.js`, `<feature>Controller.js`). Modules own their own data and expose only a public contract/API (`__init__.py`)—never bypass a module's boundary to query its tables or mutate its internal state.
- **One-way dependency flow & UI State Sync (Fowler's GUI Principles):** `router -> service -> repository -> database` on the backend; `controller -> api / view` on the frontend. Enforce **Separated Presentation** and **Humble View** (no domain logic, conditionals, or calculations in Views), **Explicit State Sync** (distinguish Record / Session / Screen state; update backend first, then re-render View from returned state), and **Match Pattern to Complexity** (Forms & Controls for simple CRUD; MVP / Presentation Model for stateful screens).
- **Keep existing API contracts intact:** Preserve existing REST routes, status codes, and response shapes so clients, tests, and data remain compatible.
- **No dead or unnecessary code:** Only implement what is actively used; remove unused placeholder scaffolding rather than keeping dead files.
- **Incremental Legacy Displacement & Anti-Pattern Guardrails:** Migrate one slice at a time while preserving working behavior (no unrequested big-bang rewrites). Extract business logic and DB queries out of legacy handlers into pure `service.py` and `repository.py` layers, and flag/refactor away **Smart Views**, **Fat Controllers**, **God Objects**, and **circular imports** when encountered.
- **File Granularity (Cohesion over Class-per-File):** Group small, cohesive classes inside their module's layer file; split into separate files or a subfolder only when a file exceeds ~250–300 lines, mixes unrelated responsibilities, or holds multiple interchangeable implementations of the same `Protocol`.
- **Maintainability, Debuggability & Comments:** Use clear, self-documenting names, concise docstrings on public classes/services/endpoints, *why*-focused inline comments, and Python's `logging` module (never bare `print()`), without swallowing exceptions silently.
- **Agent Workflow & Lightweight ADRs:** State target modules/files before editing, enforce and explicitly note combined `AGENTS.md` compliance on every feature, bug fix, refactor, and modification, record significant architectural decisions in `docs/adr/NNN-short-title.md` (context, decision, trade-offs), include **Pros / Cons / Caveats / Recommendation** when proposing options, and keep `rewrite.md` synced after every feature, architectural, or tooling change.
- **Workspace & Runtime Constraints:** Treat `/home/sptr/code/scraper/kannada_translate_schedule/` as strictly read-only, implement all changes inside `/home/sptr/code/scraper/taranga-rewrite/`, use default port `8069` (live hosted), and use **YAML (`.yaml`) exclusively** under `config/` (`config/app.yaml`, `config/stations.yaml`, `config/ui_settings.yaml`, `config/program_headings.yaml`, `config/sync_jobs.yaml`, etc.) created incrementally per feature with no legacy `.json` config compatibility and **no hardcoded user-configurable parameters** in Python or JS source files.
- **Mobile-First & PWA Standard:** Keep the Web UI responsive and installable across phone (`≤ 640px`), tablet (`≤ 820px`), and desktop viewports: modular mobile CSS (`static/css/mobile.css`), `env(safe-area-inset-*)` support, `≥ 44px` touch targets, `16px` form inputs (preventing iOS auto-zoom), stacked cards instead of wide tables on narrow screens, bottom-sheet modals/player, no hover-only actions, and a thin `static/js/app.js` bootstrap (per-feature DOM wiring delegated into module controllers).
- **Automation-First (No Manual Schedule/Title Editing):** Long-term automation is the goal—avoid building ad-hoc manual title override editors, manual schedule entry forms, or manual recording metadata/segment editors. Fix recurring shows, heading aliases, and extraction rules declaratively via `config/*.yaml` (`config/regular_programs/*.yaml`, `config/program_headings.yaml`) and the automated sync/extraction pipeline instead.

---

## 0. Core Foundation (`app/core/` & `static/js/core/`) — `[x] Done`
- **Backend:**
  - `app/core/config.py` — `AppConfig` path & server resolution (`explicit > TARANGA_* env > config/app.yaml > defaults` for `host`, `port`, `web_dir`, `archive_dir`, `transcripts_dir`, `db_path`, plus `config/stations.yaml`, `config/program_headings.yaml`, `config/ui_settings.yaml`, `config/carousel_topics.yaml`, `config/tag_translations.yaml`, `config/ui_strings.yaml`, `config/telegram.yaml`, `config/sync_jobs.yaml`, `config/pipeline.yaml`) with default port `8069` and strict `load_yaml_mapping()` loader.
  - `config/` — Compact single-responsibility YAML files (`app.yaml`, `ui_settings.yaml`, `stations.yaml`, `program_headings.yaml`, `carousel_topics.yaml`, `tag_translations.yaml`, `ui_strings.yaml`, `telegram.yaml`, `sync_jobs.yaml`, `pipeline.yaml`), each under ~150 lines, driving all non-secret user-configurable data directly inside `taranga-rewrite`.
  - `app/core/database.py` — `SQLiteDatabase` WAL connection manager with foreign keys and serialized write transactions.
  - `app/core/exceptions.py` — Domain exceptions (`TarangaError`, `ValidationError`, `UnauthorizedError`, `ForbiddenError`, `NotFoundError`, `ConflictError`, `TooManyRequestsError`, `ServiceUnavailableError`).
  - `app/core/middleware.py` — `SelectiveGZipMiddleware` bypassing `/archive/` and SSE `/stream` routes.
  - `app/main.py` — FastAPI app factory (`create_app`), domain exception handler, `GET /api/health`, `GET / HEAD /archive/{rel_path}` HTTP Range streaming, `/api/{rest:path}` 404 catch-all, and `/static` mounting.
- **Frontend (Web UI & HTTP-Only CLI):**
  - `static/js/core/apiClient.js`, `static/js/core/carouselTopics.js`, `static/js/core/dateFormat.js`, `static/js/core/langFilter.js`, `static/js/core/uiStrings.js`, `static/js/core/inlineCardPlayer.js`, `static/js/core/touchGestures.js`, `static/js/core/uiMotion.js` — Centralized ES module `fetch()` wrapper, shared multilingual carousel topic matching & card styling, localized short-date formatting, strict Kannada/English script & tag filtering, YAML-backed UI strings, shared inline carousel player + unified SVG icons, touch/pinch-zoom gestures, and visibility-aware brand morph + smooth dialog/drawer motion helpers.
  - `templates/base.html`, `static/css/base.css`, `static/js/app.js` — Live Web UI shell served at `GET /` wiring `auth`, `settings`, `schedules`, `player`, `favorites`, `tags`, and `regular_programs`.
  - `app/cli/core/api_client.py`, `app/cli/main.py`, `app/cli/__main__.py` — Centralized `httpx` HTTP-only CLI frontend (`python -m app.cli ...`) with `0600` admin cookie persistence, `health`, `serve` (port `8069`), and per-feature `app/cli/modules/<feature>/` (`__init__.py`, `api.py`, `view.py`, `commands.py`).
- **Cleanup, Tooling & Tests:**
  - Removed unused placeholder scaffold (`app/modules/taranga/`, `static/js/modules/taranga/`, `static/css/modules/taranga.css`, `templates/taranga.html`, `tests/modules/taranga/`, `app/core/interfaces.py`).
  - Added `.venv`, `requirements.txt` (`fastapi`, `uvicorn[standard]`, `pyyaml`, `httpx`, `pytest`), `pyproject.toml` (`pytest` `importlib` mode + `pythonpath`), end-to-end FastAPI `TestClient` suite (`tests/test_api_routes.py`), and HTTP CLI suite (`tests/cli/test_cli.py`).
  - Verified with `tests/core/test_core.py` (7/7), `tests/test_api_routes.py` (9/9), `tests/modules/telegram/test_service.py` (2/2), `tests/modules/sync_jobs/test_service.py` (5/5), `tests/modules/pipeline/` (15/15), `tests/modules/regular_programs/test_service.py` (5/5), and `tests/cli/test_cli.py` (2/2) — **65/65 total tests passing**.

---

## Feature-by-Feature Modules

### 1. `auth` — `[x] Done`
- **Scope:** Admin session authentication, anonymous presence heartbeats, Now Playing, and listener display names.
- **API Contracts:**
  - `GET / POST / DELETE /api/admin/session`
  - `POST /api/presence`
  - `GET /api/admin/now-playing` *(admin-only)*
  - `PUT /api/admin/listener-name` *(admin-only)*
- **Implemented Files:**
  - Backend (`app/modules/auth/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`ListenerNameRepository`, `FileSystemArchivePathValidator`, `YamlStationIdsProvider`), `service.py` (`AuthService`, `PresenceService`), `dependencies.py` (`require_admin`, `require_same_origin`), `router.py`, `__init__.py` (direct `router` export).
  - Frontend (`static/js/modules/auth/`): `authApi.js`, `authView.js`, `authController.js`.
  - CLI (`app/cli/modules/auth/`): `__init__.py`, `api.py`, `view.py`, `commands.py`.
  - Wired into `app/main.py`, `static/js/app.js`, and `app/cli/main.py`; verified with `tests/modules/auth/test_service.py` (4/4 unit tests passing).

### 2. `settings` — `[x] Done`
- **Scope:** Persisted UI settings merged with built-in defaults and live `ui_settings.yaml` overrides (`defaults < ui_settings.yaml < SQLite`), guest redaction of `hidden_tags` / `tag_display_order`, and local browser overrides for theme, text color, zoom, font, and layout controls.
- **API Contracts:**
  - `GET /api/settings`
  - `PUT / POST /api/settings` *(admin-only)*
  - `POST /api/settings/reset` *(admin-only, preserves `hidden_tags`)*
- **Implemented Files:**
  - Backend (`app/modules/settings/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`SettingsRepository`, `YamlSettingsProvider`), `service.py` (`SettingsService`, `parse_tag_preference`), `dependencies.py`, `router.py`, `__init__.py` (direct `router` export).
  - Frontend (`static/js/modules/settings/`): `settingsApi.js`, `settingsView.js`, `settingsController.js`.
  - CLI (`app/cli/modules/settings/`): `__init__.py`, `api.py`, `view.py`, `commands.py`.
  - Wired into `app/main.py`, `static/js/app.js`, and `app/cli/main.py`; verified with `tests/modules/settings/test_service.py` (4/4 unit tests passing).

### 3. `schedules` — `[x] Done`
- **Scope:** Station manifest, Date / Time / Time-Range / Search views (List & Carousel layouts), non-destructive heading/subheading splitting, and admin Transcripts browser.
- **API Contracts:**
  - `GET /api/program-catalog`
  - `GET /data/{filename}` (`web/data/stations.json`, `web/data/<station_id>.json`)
  - `GET /api/schedule-transcripts` *(admin-only)*
  - `GET /api/schedule-transcript` & hidden alias `GET /api/clean-kannada-schedule` *(admin-only)*
- **Implemented Files:**
  - Backend (`app/modules/schedules/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`StationConfigCatalogRepository`, `FileSystemTranscriptRepository`, `FileSystemScheduleDataRepository`), `service.py` (`SchedulesService`), `dependencies.py`, `router.py`, `__init__.py` (direct `router` export).
  - Frontend (`static/js/modules/schedules/`): `schedulesApi.js`, `headingSplitter.js`, `schedulesView.js`, `schedulesController.js`.
  - CLI (`app/cli/modules/schedules/`): `__init__.py`, `api.py`, `view.py`, `commands.py`.
  - Wired into `app/main.py`, `static/js/app.js`, and `app/cli/main.py`; verified with `tests/modules/schedules/test_service.py` (4/4 unit tests passing).

### 4. `player` — `[x] Done`
- **Scope:** Archive `.mp3`/`.m4a` queue player, Live HLS radio view with live-configurable Web Audio station-switch chime (default: `akashvani` PA motif, `1.3s`, configurable via `config/ui_settings.yaml` / `/api/settings`), sleep timer, dock/float/pop-out state sync (`BroadcastChannel`), and PWA Media Session API / `sw.js`.
- **API Contracts:**
  - `GET / HEAD /archive/{rel_path}` (served via core streaming with HTTP `206 Partial Content` Range seeking)
  - `GET /sw.js` (pass-through PWA service worker served from root scope with `Cache-Control: no-cache`)
- **Implemented Files:**
  - Frontend (`static/js/modules/player/` & `static/sw.js`): `playerApi.js` (archive URL builder & live HLS registry populated from `/data/stations.json`), `playerTone.js` (configurable Web Audio API station-switch chime supporting presets, custom notes/Hz, `pa`/`bell` timbres, and `off`), `playerSync.js` (`localStorage` state, `BroadcastChannel("taranga_player_sync")`, wall-clock sleep timer with background `check()`, `MediaSessionSync` with PNG artwork & dynamic mode/queue handlers, SW registration), `playerResilience.js` (Android-tuned `hls.js` buffering & fatal error recovery, archive stall/error backoff, `visibilitychange`/`pagehide`/`online` hooks), `playerView.js`, `playerController.js` (DOM-attached `<audio>` elements, lock-screen Live pause/resume, seamless archive auto-advance, throttled position persistence), `static/sw.js` (`taranga-shell-v7`, explicit `Range` bypass & artwork precache).
  - CLI (`app/cli/modules/player/`): `__init__.py`, `api.py`, `view.py`, `commands.py`.
  - Backend: `GET /sw.js` route in `app/main.py` (no redundant backend module per KISS/YAGNI).
  - Verified with `tests/test_api_routes.py` and `tests/cli/test_cli.py` (`GET /sw.js`, `HEAD /archive/...`, and HTTP `Range` `206 Partial Content` checks).

### 5. `favorites` — `[x] Done`
- **Scope:** Personal browser `localStorage` favorites synced across tabs/pop-outs (`BroadcastChannel("taranga_favorites_sync")`), plus legacy shared favorites persistence & import.
- **API Contracts:**
  - `GET / POST / DELETE /api/favorites`
  - `POST /api/favorites/toggle`
- **Implemented Files:**
  - Backend (`app/modules/favorites/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`FavoritesRepository`, `FileSystemScheduleLookup`), `service.py` (`FavoritesService`), `dependencies.py`, `router.py`, `__init__.py`.
  - Frontend (`static/js/modules/favorites/`): `favoritesApi.js`, `favoritesView.js`, `favoritesController.js`.
  - CLI (`app/cli/modules/favorites/`): `__init__.py`, `api.py`, `view.py`, `commands.py`.
  - Wired into `app/main.py`, `templates/base.html`, `static/js/app.js`, and `app/cli/main.py`; verified with `tests/modules/favorites/test_service.py` (3/3), `tests/test_api_routes.py`, and `tests/cli/test_cli.py`.

### 6. `tags` — `[x] Done`
- **Scope:** Manual topic tags, live `mtime`-cached auto-tag rules, dry-run rule previews, smart suggestions, single-date exclusions & stale cleanup, guest `hidden_tags` redaction, and atomic tag rename.
- **API Contracts:**
  - `GET / POST / DELETE /api/tags`
  - `GET /api/tags/programs`
  - `POST /api/tags/rename`
  - `GET / POST /api/tag-rules`, `PUT / DELETE /api/tag-rules/{id}`
  - `POST /api/tag-rules/preview`, `GET /api/tag-rules/suggestions`
  - `GET / POST /api/tag-exclusions`, `DELETE /api/tag-exclusions/{id}`, `POST /api/tag-exclusions/cleanup`
- **Implemented Files:**
  - Backend (`app/modules/tags/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`TagsRepository`, `FileSystemScheduleCorpusProvider`, `SettingsTagVisibilityProvider`), `rule_engine.py` (`TagRuleEngine`), `service.py` (`TagsService`), `dependencies.py`, `router.py`, `__init__.py`.
  - Frontend (`static/js/modules/tags/`): `tagsApi.js`, `tagsView.js`, `tagsController.js`.
  - CLI (`app/cli/modules/tags/`): `__init__.py`, `api.py`, `view.py`, `commands.py`.
  - Wired into `app/main.py`, `templates/base.html`, `static/js/app.js`, and `app/cli/main.py`; verified with `tests/modules/tags/test_service.py` (4/4), `tests/test_api_routes.py`, and `tests/cli/test_cli.py`.

### 6b. `mobile_pwa` — `[x] Done`
- **Scope:** Responsive mobile + installable PWA foundation and modules `0`–`6` mobile/architecture remediations:
  - **PWA Installability (`app/main.py`, `templates/base.html`, `static/`):** Fullscreen PWA `GET /manifest.webmanifest` (`display: "fullscreen"`, `display_override: ["fullscreen", "standalone"]`), versioned service worker (`taranga-shell-v6`), Clean Wave Akashvani Gold + Kannada `ತರಂಗ` installer/app icons (`static/icons/taranga-icon.svg`, `taranga-180.png`, `taranga-192.png`, `taranga-512.png` with `?v=4` cache-busting and explicit `any`/`maskable` entries), `<meta name="theme-color" content="#0f3d3e">`, `mobile-web-app-capable`, `apple-mobile-web-app-status-bar-style: black-translucent`, `viewport-fit=cover`, `100dvh` fullscreen viewport rules, and `env(safe-area-inset-*)` padding.
  - **Brand Morph & Panel Motion (`static/js/core/uiMotion.js`, `static/css/base.css`, `static/css/mobile.css`):** Visibility-aware 2× Taranga wordmark (`ತರಂಗ` / `Taranga`) ↔ gold & teal intertwined waveform animation triggered once every 2 minutes while visible (no boxed icon, respecting `prefers-reduced-motion`), smooth open/close and outside-click dismissal for `#city-picker-dialog`, `#date-picker-dialog`, and `#app-toolbar` quick controls, and YAML-configured `default_station: mysuru` (`config/ui_settings.yaml`) for new installations.
  - **Modular Mobile CSS (`static/css/mobile.css`):** `≤ 820px` and `≤ 640px` breakpoints for collapsible sticky header/toolbar (`#mobile-toolbar-toggle`), horizontally scrollable station strip, stacked `.schedule-table` mobile cards, `≥ 44px` tap targets, `16px` mobile inputs (preventing iOS auto-zoom), zoom clamping, collapsible mobile player queue (`#player-queue-toggle`), bottom-sheet player (hiding desktop `left`/`right`/`float` dock modes), and full-width scrollable `<dialog>` sheets.
  - **Module `0`–`6` Fixes:**
    - `core`: Added `static/js/core/touchGestures.js` (`bindHorizontalSwipe` for date swiping) and delegated `auth`/`settings`/`favorites`/`tags`/`schedules`/`player` DOM bindings into their controllers (shrinking `static/js/app.js` from 550 to 367 lines, with zero DOM scraping or silent catches).
    - `auth`: Added `.now-playing-list` & `.now-playing-profile-row` responsive wrapping classes in `authView.js`.
    - `player`: Added lazy `loadHlsConstructor()` (`hls.js@1.6.13` ESM) in `playerApi.js` wired into `PlayerController` for non-Safari live `.m3u8` playback.
  - **City Icons, Sticky 3-Zone Bar & 5 Carousel Themes (`config/stations.yaml`, `config/carousel_topics.yaml`, `static/css/carousel.css`, `static/icons/cities/`, `static/icons/topics/`):** 11 theme-blending city landmark SVGs (`mask-image` + `currentColor`) in a sticky 3-column header (active city popup trigger left opening `#city-picker-dialog` grid, `ತರಂಗ` branding center, Live toggle & Controls right with Admin inside Controls and auto-close on scroll), Carousel as default layout, 13 YAML-driven topic watermark SVGs & accents exposed via `GET /api/program-catalog` and shared across Schedule, Regular Programs, Favorites, and Tags cards, 5 distinct carousel styles (`classic`, `vibrant`, `editorial`, `minimal`, `retro`), and a quick `#carousel-theme-toggle` button in Controls.
- **Verified:** `tests/test_api_routes.py` (`GET /manifest.webmanifest`, `/static/css/mobile.css`, `/static/css/carousel.css`, `/static/js/core/touchGestures.js`, `/static/icons/taranga-180.png`, `/static/icons/cities/mysuru.svg`, `/static/icons/topics/bhakti.svg`, `icon_svg`, `carousel_topics`) — **33/33 total tests passing**.

### 7. `regular_programs` — `[x] Done (Pure YAML-Only — ADR 001)`
- **Scope:** Read-only recurring shows view grouped by start time (`HH:MM`), driven declaratively by live `mtime`-cached per-station YAML configs (`config/regular_programs/<station_id>.yaml` + optional `config/stations.yaml`). Automatically unifies spelling variants under canonical YAML headings (preserving per-airing subheadings) and propagates YAML tags (`tags:` list/CSV, defaulting to Kannada `title.kn` when omitted, or `tags: []` to opt out) into `tags` (`GET /api/tags`, guest `hidden_tags` redaction, single-date `tag_exclusions`). No SQLite tables, no browser editing, no schedule promotion, and no manual Scan & Clean Up (see [docs/adr/001-yaml-only-regular-programs.md](./docs/adr/001-yaml-only-regular-programs.md)).
- **API Contracts:**
  - `GET /api/regular-programs` *(read-only, optional `station_id`, guest `hidden_tags` redaction)*
- **Implemented Files:**
  - Config: `config/regular_programs/` (`AIR_Mysuru.yaml`, `AIR_Mangaluru.yaml`, `AIR_Dharwad.yaml`, `FM_Chitradurga.yaml`, `FM_Hassan.yaml`, `VB_Kannada.yaml`) migrated from legacy `regular_programs.yaml`.
  - Backend (`app/modules/regular_programs/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`FileSystemRegularScheduleProvider`, `YamlRegularCatalogProvider`), `service.py` (`RegularProgramsService`), `dependencies.py`, `router.py`, `__init__.py`; plus `RegularProgramsProviderProtocol` hook in `app/modules/tags/` and `regular_programs_dir` in `app/core/config.py`.
  - Frontend (`static/js/modules/regular_programs/`): `regularProgramsApi.js`, `regularProgramsView.js` (read-only stacked responsive cards with in-page expandable episode accordion & inline card player), `regularProgramsController.js`; wired into `templates/base.html`, `static/js/app.js`, `static/js/modules/schedules/` (`↻` Regular show badge & `splitterHooks.getRegularProgram`), `static/css/base.css`, and `static/css/mobile.css`.
  - CLI (`app/cli/modules/regular_programs/`): `__init__.py`, `api.py`, `view.py`, `commands.py` (`list`).
  - Wired into `app/main.py` and `app/cli/main.py`; verified with `tests/modules/regular_programs/test_service.py` (4/4), `tests/test_api_routes.py`, and `tests/cli/test_cli.py` — **48/48 total tests passing**.

### 8. `overrides` — `[~] Skipped (Automation-First)`
- **Decision:** Intentionally skipped. We do **not** want manual editing of program titles or manual schedule entries—long-term automation is the goal.
- **Replacement:** Recurring slots and ASR/LLM spelling normalizations belong declaratively in `config/regular_programs/*.yaml` and `config/program_headings.yaml`, applied automatically by the extraction/transcription pipeline (`cli_pipeline` & `oci_colab`).

### 9. `archive_files` — `[~] Skipped (Automation-First)`
- **Decision:** Intentionally skipped. Manual recording metadata, playback segment offsets, and manual file-to-schedule linking editors are out of scope because long-term automation (zero manual editing) is the goal.
- **Replacement:** Archive matching is handled automatically by the extraction pipeline, and automated storage cleanup is queued under **Group G — Cross-Station Audio Deduplication** in [ROADMAP.md](./ROADMAP.md).

### 10. `sync_jobs` — `[x] Done`
- **Scope:** System status cards, Colab quota/usage (TTL-cached + `?refresh=true`), detached background `app.pipeline sync` jobs with SSE log streaming, console run tailing (`cli_*.log`), theme-reactive dashboard across all 8 styles, and recurring `daily` / `weekly` / `interval` schedules (including `date_mode: "today"` smart 1-hour all-station batch across `07:00–23:00` enforcing `≥ 60m` file age, missing-files-only copy, `keep_remote: true`, and bulletin-only Colab gating via `config/sync_jobs.yaml`).
- **API Contracts:**
  - `GET /api/system/status`
  - `GET /api/colab/usage`
  - `GET /api/jobs`, `POST /api/jobs/sync`, `GET /api/jobs/{id}`, `GET /api/jobs/{id}/stream`, `POST /api/jobs/{id}/cancel`, `POST /api/jobs/{id}/rerun`
  - `GET /api/jobs/console/latest`, `GET /api/jobs/console/{log_name}/stream`
  - `GET / POST /api/schedules`, `PUT / DELETE /api/schedules/{id}`, `POST /api/schedules/{id}/run`
- **Implemented Files:**
  - Config: `config/sync_jobs.yaml` (live `mtime`-cached GPU defaults, Colab usage CLI/TTL, runner command wired to `python -m app.pipeline sync`, local `./web/logs`, scheduler poll interval, and `today_live_sync` 1-hour smart batch preset).
  - Backend (`app/modules/sync_jobs/`): `models.py`, `schemas.py`, `interfaces.py`, `repository.py` (`SyncJobsRepository`, `YamlSyncConfigProvider`), `providers.py` (`SubprocessSyncCommandRunner`, `ColabCliUsageProvider`, `FileSystemSystemStatusProvider`, `FileSystemConsoleLogProvider`), `service.py` (`SyncJobsService`, `compute_next_run_at`), `dependencies.py`, `router.py`, `__init__.py`.
  - Frontend (`static/js/modules/sync_jobs/`): `syncJobsApi.js`, `syncJobsView.js`, `syncJobsController.js` wired into `templates/base.html`, `static/js/app.js`, `static/css/base.css`, `static/css/carousel.css`, and `static/css/mobile.css`.
  - CLI (`app/cli/modules/sync_jobs/`): `__init__.py`, `api.py`, `view.py`, `commands.py` (`status`, `colab-usage`, `list`, `show`, `start`, `cancel`, `rerun`, `console-logs`, `schedules-list`, `schedules-create`, `schedules-delete`, `schedules-run`).
  - Wired into `app/main.py` (including lifespan recurring scheduler tick) and `app/cli/main.py`; verified with `tests/modules/sync_jobs/test_service.py` (5/5), `tests/test_api_routes.py`, and `tests/cli/test_cli.py`.
- **Cutover Reminder:** Before triggering `extract` / sync jobs against `taranga-rewrite`, switch `paths.web_dir` in `config/app.yaml` back to local `./web` so new `web/data/*.json` schedule files are built from `transcripts_dir` inside `taranga-rewrite/web` (never writing into read-only `kannada_translate_schedule/web`).

### 11. `cli_pipeline` — `[x] Done`
- **Scope:** Standalone data pipeline CLI (`python -m app.pipeline ...`) with `sync`, `pull`, `prep`, `extract`, `build-glossary`, `learn-slots`, and shell `completion` (`bash`/`zsh`/`fish`), wired directly into `sync_jobs` (`config/sync_jobs.yaml` → `python -m app.pipeline sync`). Enforces `≥ 60m` file age floor, `--ignore-existing` missing-only copy, and `--keep-remote` on `date_mode="today"`, skips `prep` + `colab` automatically when no newly pulled files overlap configured `bulletin_windows` in `config/pipeline.yaml`, and refuses writes into read-only `/home/sptr/code/scraper/kannada_translate_schedule/`.
- **Implemented Files:**
  - Config: `config/pipeline.yaml` (live `mtime`-cached OCI SSH pull settings, per-station `bulletin_windows`, `prep` WAV settings, and read-only legacy guard).
  - Backend (`app/modules/pipeline/`): `models.py`, `interfaces.py`, `repository.py` (`YamlPipelineConfigProvider`, `RsyncSshTransfer`, `FfmpegAudioTranscoder`, `NoOpColabStageRunner`), `extract_stage.py`, `extractor/` (`time_parser.py`, `transcript_parser.py`, `archive_matcher.py`, `regular_slots.py`), `glossary_stage.py`, `service.py` (`PipelineService`), `__init__.py`.
  - Standalone CLI (`app/pipeline/`): `__init__.py`, `__main__.py`, `cli.py`.
  - Verified with `tests/modules/pipeline/test_pipeline.py` + `test_extract_stage.py` (9/9) — **59/59 total tests passing**.
- **Cutover Reminder:** Point `paths.web_dir` in `config/app.yaml` back to local `./web` and run `extract` to build fresh `web/data/*.json` schedules from `transcripts_dir` inside `taranga-rewrite/web` (keeping `kannada_translate_schedule/web` strictly read-only).

### 12. `local_cutover`
- **Scope:** End-to-end Web UI + HTTP CLI + pipeline parity verification, mobile viewport (`375px`/`412px`), touch-target, HLS playback, and Android/iOS PWA install verification, confirming `paths.web_dir` is local `./web` with freshly extracted `web/data/*.json` data (zero runtime dependency on legacy `kannada_translate_schedule/web`), local service cutover on port `8069`, and final documentation / `TROUBLESHOOTING.md` wrap-up before touching OCI automation.
- **Layers:** Local deployment/service verification and full regression test pass.

### 13. `oci_colab` *(Implemented)*
- **Scope:** YAML-driven Colab GPU transcription script & runner (`colab` stage / merged Whisper + LLM pipeline), OCI deployment & overnight automation (`deploy_oci.sh`, `run_oci_overnight.sh`, `systemd` timer), and `config/*.yaml` (`stations.yaml`, `regular_programs`, `pipeline.yaml`, `oci.yaml`) batch bundling.
- **Implemented Files:**
  - Config: `config/oci.yaml` (live `mtime`-cached Colab GPU defaults, retry/fallback, batch size, worker script path, and OCI overnight window — zero secrets in repo).
  - Backend (`app/modules/pipeline/colab/`): `models.py` (`OciColabConfig`, `ColabBatch`, `ColabRunSummary`, `YamlOciConfigProvider`, `parse_gpu_preferences`), `batcher.py` (WAV discovery, chronological `batch_days` partitioning, YAML-to-tar.gz bundle packing, path-traversal-safe transcript extraction), `runner.py` (`ColabCliStageRunner`), `__init__.py`; wired into `app/pipeline/cli.py` and `app/core/config.py`.
  - Worker & OCI scripts: `colab/daily_merged_pipeline.py`, `scripts/deploy_oci.sh`, `scripts/run_oci_overnight.sh`, `scripts/systemd/taranga-overnight.service`, `scripts/systemd/taranga-overnight.timer`, and `docs/adr/003-oci-colab-pipeline.md`.
  - Verified with `tests/modules/pipeline/test_colab_runner.py` (4/4) — **63/63 total tests passing**.
- **Storage Refinement (ADR 004 — `docs/adr/004-json-runtime-state-store.md`):**
  - Added `app/core/json_store.py` (`JsonFileStore` — thread-safe, in-memory-cached atomic JSON store) and `paths.state_dir: ./web/state` in `config/app.yaml` (`AppConfig.state_dir`, `TARANGA_STATE_DIR`).
  - Moved `SyncJobsRepository` (`sync_state.json`), `SettingsRepository` (`user_settings.json`), and `ListenerNameRepository` (`listener_names.json`) from SQLite to `web/state/*.json`, keeping `web/tags.db` strictly for relational broadcast metadata (`program_tags`, `tag_rules`, `tag_exclusions`, `favorites`) and eliminating 15s SQLite WAL churn during idle scheduler ticks.
  - Verified with `tests/core/test_json_store.py` (5/5) + `tests/modules/sync_jobs/test_service.py` (6/6) + `tests/modules/regular_programs/test_service.py` (7/7) — **76/76 total tests passing**.

---

## Future Roadmap
- See [ROADMAP.md](./ROADMAP.md) for post-parity enhancements grouped by difficulty with `Completed` / `In Progress` / `Planned` statuses (all enforcing [AGENTS.md](./AGENTS.md)): **Group A** *(Completed)* Schedule & Live UX, **Group B** *(Completed)* Localization & Date Presentation, **Group C** *(Completed)* Unified Main-Canvas Views & App-Bar Controls, **Group D** *(Completed — Easy)* Quick UI & PWA Refinements (block pinch zoom, app-bar play→pause state, animated Live icon next to Tags, remove List view, 3-step carousel height presets), **Group E** *(Completed — Medium)* Carousel-First UX, Full i18n, Themes & Alerts (date picker switches to Schedule without pausing Live audio, full YAML-backed settings localization, carousel-only integrated player with unified animated SVG icons & top-right favorite star removing bottom bar, `vivid`/`aurora`/`pastel` themes + theme-colored Live icon, interactive Regular Program episodes view, PWA app-shell caching/offline/install UX, and 5-minute Telegram active-user reporter), **Group F** *(In Progress — Difficult)* Background PWA Audio — Android Chrome *(Completed)*, iOS Safari *(Planned)* & Standalone Telegram Bot *(Planned)*, **Group G** *(Planned — Hardest)* Cross-Station Archive Deduplication, **Group H** *(Planned — Easy–Medium)* Event-Driven Sleep & Zero-Polling Loops (Sync Scheduler, Telegram Reporter, SSE Log Streaming & Live Slot Rollover), **Group I** *(Planned — Easy–Medium)* Schedule Text Normalization & Cleanup (Neutral Titles & Long-Title Fallback), and **Group J** *(Planned — Medium)* Automated Daily Live Stream Discovery (Daily Playwright Live Stream URL Capture & Sync).
