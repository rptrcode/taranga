# Taranga (`taranga-rewrite`) — Living Architecture Blueprint

> Authoritative current-state system design and architecture document for **ತರಂಗ (Taranga)**.  
> For delivery phases and exit checks, see [docs/roadmap.md](./roadmap.md). For committed feature status, see [docs/features.md](./features.md). For historical context and trade-offs behind major decisions, see the [Architecture Decision Log](#architecture-decision-log).

---

## 1. System & Deployment Topology

Taranga runs as a **single-process modular FastAPI monolith** (default port `8069`) serving a Carousel-first React + TypeScript + Vite PWA (`frontend/dist/`), a REST/SSE API consumed by both the Web UI and a strict HTTP-only Click CLI, and static/Range-streamed archive audio.

Offline transcription and schedule extraction run via `app.pipeline` locally or on an Oracle Cloud Infrastructure (OCI) host, offloading GPU Whisper + Gemma-2 transcription to ephemeral Google Colab runtimes.

```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'background': '#ffffff', 'lineColor': '#334155', 'fontFamily': 'system-ui, -apple-system, sans-serif', 'fontSize': '13px'}, 'flowchart': {'curve': 'stepAfter', 'nodeSpacing': 32, 'rankSpacing': 48}}}%%
flowchart LR
    classDef client fill:#c9971a,stroke:#9a7212,stroke-width:1.5px,color:#ffffff,font-weight:bold
    classDef gateway fill:#2563eb,stroke:#1d4ed8,stroke-width:1.5px,color:#ffffff,font-weight:bold
    classDef service fill:#f4d03f,stroke:#c9a215,stroke-width:1.5px,color:#1f2937,font-weight:bold
    classDef auth fill:#dc2626,stroke:#b91c1c,stroke-width:1.5px,color:#ffffff,font-weight:bold
    classDef db fill:#2c5282,stroke:#1a365d,stroke-width:1.5px,color:#ffffff,font-weight:bold
    classDef external fill:#0f766e,stroke:#115e59,stroke-width:1.5px,color:#ffffff,font-weight:bold

    Web(["Web / PWA\nReact + TS + Vite"]):::client
    CLI(["HTTP-Only CLI\napp/cli"]):::client
    Cal(["Calendar / RSS\nClients"]):::client

    subgraph HostBoundary["TARANGA HOST (LOCAL OR OCI)"]
        subgraph AppBoundary["FastAPI Monolith — Port 8069"]
            subgraph RouteBox["PUBLIC ROUTE"]
                Router(("FastAPI App\napp/main.py")):::gateway
                SW["Vite PWA Bundle\nfrontend/dist + /static/icons"]:::service
            end

            subgraph AuthBox["COMMON CHANNEL SERVICES"]
                Auth(["Auth & Presence\nSession + CSRF"]):::auth
            end

            subgraph ServiceBox["BACKEND MODULES"]
                Sched(["Schedules & Feeds\nFTS5 + RSS"]):::service
                Meta(["Tags, Favorites\n& Reminders"]):::service
                Reg(["Regular Programs\n& Settings"]):::service
                Ops(["Sync Jobs &\nTelegram Ops"]):::service
            end

            subgraph LoopBox["LIFESPAN LOOPS"]
                Loops(["Event-Driven Loops\nTelegram / Scheduler / Ops"]):::gateway
            end

            subgraph DataBox["PERSISTENCE & CONFIG"]
                SQLite[("SQLite WAL\nweb/tags.db + FTS5")]:::db
                State[("Atomic JSON\nweb/state/*.json")]:::db
                YAML[("Live YAML\nconfig/*.yaml")]:::db
                Media[("Archive & Data\nweb/data, fm_archive")]:::db
            end
        end
    end

    subgraph ExternalBox["EXTERNAL & BATCH SERVICES"]
        Colab(["Google Colab GPU\nWhisper + Gemma-2"]):::external
        TG(["Telegram Bot API"]):::external
        HLS(["Akashvani Live\nHLS Streams"]):::external
    end

    Web --> Router
    Web -.-> HLS
    CLI --> Router
    Cal --> Router

    Router --> SW
    Router --> Auth
    Router --> Sched
    Router --> Meta
    Router --> Reg
    Router --> Ops

    Loops --> Ops
    Auth --> State
    Sched --> SQLite
    Sched --> YAML
    Sched --> Media
    Meta --> SQLite
    Reg --> YAML
    Reg --> State
    Ops --> State
    Ops --> Media

    Ops --> Colab
    Ops --> TG

    style HostBoundary fill:#ffffff,stroke:#1d5fa7,stroke-width:2px,color:#0f4c81
    style AppBoundary fill:#ffffff,stroke:#1d5fa7,stroke-width:1.5px,color:#0f4c81
    style RouteBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style AuthBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style ServiceBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style LoopBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style DataBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style ExternalBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
```

### Runtime & Deployment Environments
- **Host-facing API / Web UI:** The live Taranga service runs on the host from `/home/sptr/code/scraper/taranga-rewrite`, using `/home/sptr/.config/systemd/user/taranga.service` and port `8069`. It owns host-local `web/state/*.json` and coordinates SQLite WAL writes. After host backend changes, restart it with `systemctl --user restart taranga.service` and verify `curl --fail http://127.0.0.1:8069/api/health`.
- **OCI Pipeline Deployment (`scripts/deploy_oci.sh`):** Copies `app/`, `config/`, `colab/`, `scripts/`, dependency manifests, and the frontend bundle to `colorcode-vm:/data/hdd/code/scraper/taranga`, preserving OCI-local `.venv/`, `web/`, and `logs/`. In the current deployment, the OCI host runs the pipeline watcher and does not serve the Taranga API on port `8069`. The deploy script restarts the OCI watcher when enabled. It does not restart the host user service.
- **OCI Event-Driven Watcher & Reconciler:** [`scripts/taranga-oci-watcher.service`](../scripts/taranga-oci-watcher.service) is installed at `/etc/systemd/system/taranga-oci-watcher.service` on OCI and runs `python -m app.pipeline watch --apply`. The watcher owns WAV preparation and Colab transcription. It listens to `fm_archive/` for completed source audio, checks station bulletin timings, and crops matching audio into 16 kHz mono WAVs under `/data/hdd/code/scraper/bulletin_wavs/`. When WAVs are pending, the watcher waits 10 minutes before a run and waits 10 minutes after each completed session before the next batch. Each invocation selects one station and processes at most one Colab batch, capped at 10 WAVs and two dates by `config/oci.yaml` `max_batch_wavs` and `batch_days`. Today-dated WAVs are prioritized before older pending work. Once no today-dated WAVs remain, a durable round-robin cursor rotates through the older station backlog. Recombine-only targets stay queued until WAV work exists, so an empty WAV queue does not query or start Colab. Each Colab session has a hard 2-hour-50-minute ceiling, and a one-minute idle reaper checks overdue or stale leased sessions. Session shutdown is confirmed through `colab status`; unconfirmed leases remain for the reaper. Within the selected batch, the worker keeps its ASR and LLM models loaded and finishes one daily transcript through all stages before moving to the next. It returns completed files in a results archive even if a later file fails. OCI deletes each input WAV only after the combined manifest includes its raw transcript and both cleaned Kannada and romanized outputs are present. Unfinished work stays queued for the next delayed run, so already completed daily files are not retranscribed. The host does not prepare WAVs during routine sync, pull WAV files, or start Colab. The explicit `backfill-wavs --backfill-new-bulletins` command is the historical exception. It scans host source audio, checks raw transcripts and `.combined_manifest.json` to avoid retranscribing completed bulletin times, crops only missing work, and hands those WAVs to the OCI queue. The host may pull non-WAV source recordings for local archive playback and pulls completed transcripts for local extraction. After OCI pipeline code changes, deploy with `scripts/deploy_oci.sh` and verify `ssh colorcode-vm 'systemctl is-active taranga-oci-watcher.service'`. On startup and every `watcher.reconcile_interval_sec`, the watcher also runs `audit_bulletins(yesterday, today)` to slice any missed raw bulletins and retain 0-WAV recombine keys until WAV work is available. Local `pull` never deletes an untranscribed remote bulletin chunk from OCI (`keep_remote=True` for unconfirmed bulletin chunks), and local `pull_transcripts` / `extract` logs `bulletin-audit` completeness for `yesterday + today`.
- **Short Host and OCI Run IDs & Admin Logs:** Host sync jobs use IDs `1–999`. OCI uses the disjoint range `1001–1999`, with an internal counter that wraps from `999` back to `1`. Each side removes or replaces its oldest completed record/log when reusing an ID. This keeps the numeric IDs distinct across independent allocators and within four characters. Each persisted OCI log line carries its own timestamp, and journal activity uses timestamped journal output. The Sync page labels host jobs and OCI runs separately, and keeps monitoring admin-only. OCI persists per-run JSONL events in `logs/oci_runs/oci_run_<id>.jsonl`; the host's existing SSH status probe returns the latest run metadata and log lines to the admin Sync page while preserving each record's start and workload metadata outside the recent log tail. Older timestamp-based OCI IDs are projected into the OCI range in the status response. Host and OCI live banners seed duration estimates from matching successful history and reduce the remaining estimate as the active run ages. OCI live sample-based estimates supersede the historical estimate when available. The UI omits an ETA when no comparable history or live sample exists. Host daily and manual job estimates use separate matching history. Structured host and OCI ETA observations are sampled at most once per minute and final predicted-versus-actual results are written to the host service journal. OCI status telemetry is cached for 15 seconds. OCI run JSONL logs older than seven days are pruned weekly. Host manual and scheduled daily sync logs use the same seven-day age retention, with a weekly age/count sweep that protects active logs.
- **Colab Session Lease, Process-Group Supervisor & Out-of-Band Idle Reaper:** [`app/modules/pipeline/colab/lease.py`](../app/modules/pipeline/colab/lease.py) and [`runner.py`](../app/modules/pipeline/colab/runner.py) decouple Colab billing teardown from any single `colab exec` process. Before provisioning, the runner writes a durable lease (`logs/colab_lease.json`) and launches every `colab` CLI command in its own process group (`start_new_session=True`) with YAML-configurable `exec_silence_timeout_sec`, `cmd_timeout_sec`, `stop_timeout_sec`, `stop_retries`, `idle_reaper_grace_sec`, and `max_session_runtime_sec` ([`config/oci.yaml`](../config/oci.yaml)). Any silence/wall-clock timeout, provision failure, or `SIGTERM` (watcher restart, `deploy_oci.sh`, or Web UI Cancel Job) kills the `colab` process group and runs retried `colab stop -s <session>`, then confirms the session is absent in `colab status`. An unconfirmed stop keeps its lease and fails the run so the reaper can retry. Independently, `BulletinEventCoordinator` runs an out-of-band reaper on startup and every minute (and before provisioning) that checks only when a durable Taranga lease exists, then stops overdue sessions, unprotected idle sessions, or stale leased sessions. Heartbeats refresh active leases, and non-Taranga sessions are never touched.

---

## 2. Backend Architecture & Module Boundaries

The backend follows a strict **layered modular monolith** pattern inside [`app/modules/`](../app/modules/):

- **Dependency Direction:** `router.py` (FastAPI HTTP/SSE wiring + Pydantic v2 `schemas.py`) → `service.py` (pure domain logic) → `interfaces.py` (`typing.Protocol` contracts) ← `repository.py` / providers (SQLite, JSON store, YAML, filesystem, or subprocess adapters).
- **Composition Root:** [`app/main.py`](../app/main.py) (`create_app()`) instantiates `AppConfig`, `SQLiteDatabase`, repositories, and services, attaches them to `app.state`, registers domain exception handlers, mounts static assets, and manages background tasks in the FastAPI `lifespan`.

### Shared Core Infrastructure (`app/core/`)
| File | Responsibility |
| --- | --- |
| [`app/core/config.py`](../app/core/config.py) | `AppConfig` immutable path/server resolution (`CLI flags > TARANGA_* env > config/app.yaml > built-in defaults`) and safe YAML loader (`load_yaml_mapping`). |
| [`app/core/database.py`](../app/core/database.py) | `SQLiteDatabase` helper enforcing WAL mode, `foreign_keys = ON`, `busy_timeout = 30000`, and a `threading.Lock` around `write_transaction()`. |
| [`app/core/json_store.py`](../app/core/json_store.py) | `JsonFileStore` providing lazy in-memory-cached reads, lock-serialized read-modify-write mutations, and atomic temp-file + `os.replace()` writes. |
| [`app/core/middleware.py`](../app/core/middleware.py) | `SelectiveGZipMiddleware` compressing JSON/HTML responses (≥ 1 KiB) while bypassing `/archive/` audio streams and SSE `/stream` endpoints. |
| [`app/core/exceptions.py`](../app/core/exceptions.py) | Typed domain errors (`TarangaError`, `NotFoundError`, `UnauthorizedError`, `ForbiddenError`, `ValidationError`, `TooManyRequestsError`, `ServiceUnavailableError`) mapped to JSON responses in `app/main.py`. |
| [`app/core/process.py`](../app/core/process.py) | Subprocess execution utilities used by sync and pipeline runners. |

### Domain Modules (`app/modules/`)
| Module | Primary Responsibility | Persistence / External Providers |
| --- | --- | --- |
| [`auth`](../app/modules/auth/) | Admin password login/logout, in-memory opaque sessions, same-origin CSRF guard, listener presence heartbeats, and Now Playing snapshots. | `web/state/listener_names.json`, `config/stations.yaml`, `fm_archive/` path validation |
| [`settings`](../app/modules/settings/) | User-facing UI settings (defaults merged with persisted overrides) exposed via `/api/settings`. | `config/ui_settings.yaml`, `web/state/user_settings.json` |
| [`schedules`](../app/modules/schedules/) | Station catalog, recorded/live schedules, "What's On Now", cross-station search, FTS5 transcript search, title cleanup, RSS/Podcast XML feeds, and post-extract lossless audio QC/merging/tagging. | `web/data/*.json`, `transcripts/`, `fm_archive/`, SQLite (`transcript_*`), `config/stations.yaml`, `config/program_headings.yaml`, `config/carousel_topics.yaml`, `config/tag_translations.yaml`, `config/ui_strings.yaml`, `config/title_cleanup.yaml`, `config/transcript_search.yaml`, `config/audio_metadata.yaml` |
| [`favorites`](../app/modules/favorites/) | Saved program slots and live bookmarks with deferred slot/archive resolution. | SQLite (`favorites`), `web/data/*.json` |
| [`reminders`](../app/modules/reminders/) | One-time and recurring program reminders with RFC 5545 `.ics` single-event export and live `webcal://` subscription feeds. | SQLite (`program_reminders`), `config/reminders.yaml` |
| [`regular_programs`](../app/modules/regular_programs/) | Read-only recurring show catalog unifying broadcast spelling variants and supplying auto-tag rules from declarative YAML. | `config/regular_programs/*.yaml`, `config/stations.yaml`, `web/data/*.json` |
| [`tags`](../app/modules/tags/) | Program tagging, rule-based auto-tagging, regular-program tag propagation, single-date tag exclusions, and guest tag visibility filtering. | SQLite (`program_tags`, `tag_rules`, `tag_exclusions`), `web/data/*.json`, `settings`, `regular_programs` |
| [`telegram`](../app/modules/telegram/) | Event-driven active-listener updates, sync-failure alerts, and proactive ops alerts / morning digests over Telegram Bot API. | `config/telegram.yaml`, `httpx`, `presence`, `schedules`, `sync_jobs` |
| [`sync_jobs`](../app/modules/sync_jobs/) | Admin-triggered and scheduled sync job orchestration, subprocess log streaming (SSE), log rotation/secret redaction, Colab quota checks, system status, and safe live OCI watcher/Colab lease, queue-by-station/date, recent-stage, and configuration reporting. The admin OCI view warns above 50 pending WAVs and raises a high alert above 100. | `web/state/sync_state.json`, `web/logs/`, OCI SSH status provider, `config/sync_jobs.yaml`, `app.pipeline` subprocess |
| [`pipeline`](../app/modules/pipeline/) | Pure batch & event-driven orchestrator for `pull`, `pull_transcripts`, `prep` (trimmed bulletin-window WAV slicing), `colab` (bundle packing + GPU runner), `watch` (`inotify` OCI daemon), `extract` (schedule JSON + FTS5 + audio maintenance), and `learn-slots`. | `config/pipeline.yaml`, `config/oci.yaml`, `config/regular_programs/*.yaml`, `web/state/glossary_cache.json`, `colab/daily_merged_pipeline.py` |

### Event-Driven Lifespan Background Loops (`app/main.py`)
1. **`_telegram_loop`:** Sleeps indefinitely on an `asyncio.Event` when 0 listeners are connected; wakes immediately on listener presence activity and reports on the configured interval while active.
2. **`_sync_scheduler_loop`:** Computes `seconds_until_next_due()` from in-memory cached `sync_state.json` and sleeps until the next due schedule (capped at 1 hour for clock-jump resilience) or wakes immediately when schedules are modified.
3. **`_ops_alerts_loop`:** Sends a silent startup notice and periodically runs disk, stale-schedule, pending-WAV, and Colab quota checks.

---

## 3. Data, Persistence & Configuration Model

### Two-Tier Configuration Split
1. **Server & Domain YAML (`config/*.yaml`):**
   - Single-responsibility YAML files (`app.yaml`, `stations.yaml`, `program_headings.yaml`, `carousel_topics.yaml`, `tag_translations.yaml`, `ui_strings.yaml`, `ui_settings.yaml`, `title_cleanup.yaml`, `transcript_search.yaml`, `audio_metadata.yaml`, `reminders.yaml`, `telegram.yaml`, `sync_jobs.yaml`, `pipeline.yaml`, `oci.yaml`, and per-station `config/regular_programs/<station_id>.yaml`).
   - Read live with `mtime` caching so configuration edits take effect without restarting the server.
   - Zero user-configurable presets are hardcoded in Python or JS; zero credentials live in `config/*.yaml`.
2. **UI-Configurable App Settings (`/api/settings`):**
   - User-facing preferences (theme, language, hidden tags, playback/chime preferences, etc.) persist in `web/state/user_settings.json` overlaid on defaults from [`config/ui_settings.yaml`](../config/ui_settings.yaml), syncing across clients without server restarts.

### Persistence Ownership
| Store | Path | Owned Tables / Files | Rationale |
| --- | --- | --- | --- |
| **SQLite WAL** | `web/tags.db` | `program_tags`, `tag_rules`, `tag_exclusions`, `favorites`, `program_reminders`, `transcript_index_files`, `transcript_segments`, `transcript_fts` (FTS5) | Relational queries, transactional integrity, and full-text search over Kannada/English transcripts. |
| **Atomic JSON State** | `web/state/` | `sync_state.json`, `user_settings.json`, `listener_names.json`, `admin_remember_tokens.json`, `glossary_cache.json`, `audio_maintenance_state.json` | Eliminates SQLite WAL churn for small mutable runtime state (see [ADR 004](./adr/004-json-runtime-state-store.md)). |
| **Generated Schedule Data** | `web/data/` | `stations.json`, `<station_id>.json` | Pre-extracted static JSON schedules consumed quickly by API and UI. |
| **Media & Transcripts** | OCI `fm_archive/`, OCI `/data/hdd/code/scraper/bulletin_wavs/`, OCI `transcripts/`, host `fm_archive/`, host `transcripts/`, host `web/logs/` | Source recordings, OCI-owned queued WAVs, `*_combined_clean_kannada.txt`, rotated job logs | Large artifacts remain on filesystem. OCI owns WAV creation and transcription; the host mirrors source recordings for playback and finished transcripts for extraction. |

---

## 4. Security & Authentication Architecture

- **Zero Secrets in Repository:** Credentials (`TARANGA_ADMIN_PASSWORD`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `HF_TOKEN`) are supplied exclusively via environment variables or host-level keyrings (`google-colab-cli`, `~/.cache/huggingface/token`).
- **Admin Authentication (`app/modules/auth/`):**
  - Verifies `TARANGA_ADMIN_PASSWORD` using SHA-256 + constant-time `hmac.compare_digest`.
  - Enforces a shared sliding-window login throttle (10 failed attempts / 60 s, returning `429` with `Retry-After`) so reverse proxies cannot bypass rate limiting.
  - Issues opaque `token_urlsafe` session tokens stored in memory (8-hour monotonic TTL) delivered via the `taranga_admin_session` cookie; admin responses set `Cache-Control: no-store`.
  - Supports a 30-day “Remember this browser” credential in the HttpOnly, SameSite=Strict `taranga_admin_remember` cookie. The opaque credential is stored only as a SHA-256 digest with an absolute expiry in `web/state/admin_remember_tokens.json`, rotates into a fresh 8-hour session on `/api/admin/session`, and is revoked by login without remembering or explicit logout. Remember credentials survive API process restarts, while active session tokens remain in memory.
  - Browser admin API requests recover a remembered session once after a 401 and retry the original request. The sync job-log `EventSource` reconnects once after checking `/api/admin/session`, resuming from the last received byte offset. CLI login remembers for 30 days by default with `--no-remember` available, and the CLI client resumes sessions after 401 while persisting rotated cookies in `~/.config/taranga-rewrite/session.json` with mode `0600`.
- **CSRF / Same-Origin Guard (`require_same_origin`):** All state-mutating admin and presence endpoints validate `Origin` against the request `Host` and reject `Sec-Fetch-Site: cross-site | same-site`.
- **Filesystem & Log Safety:**
  - `resolve_archive_file()` canonicalizes paths with `.resolve().is_relative_to(archive_dir)` and rejects leading `/`, null bytes, and missing files before streaming `/archive/{rel_path}` or `/archive/download/{rel_path}`.
  - Colab archive extraction enforces path-traversal checks (`batcher.py`).
  - `log_hygiene.py` rotates sync/console logs and redacts tokens/secrets before persisting or streaming.

---

## 5. Client Architecture

### Web / PWA Frontend (`frontend/`, `static/icons/`)
- **React + TypeScript + Vite PWA:** [`frontend/src/App.tsx`](../frontend/src/App.tsx) wires feature modules under [`frontend/src/modules/`](../frontend/src/modules/) (`auth`, `favorites`, `history`, `library`, `on_now`, `player`, `regular_programs`, `reminders`, `schedules`, `search`, `settings`, `sync_jobs`, `tags`) backed by domain-scoped **Zustand** stores and strict TypeScript DTOs ([`frontend/src/core/types.ts`](../frontend/src/core/types.ts)).
- **Shared Frontend Core (`frontend/src/core/`):** Centralized `apiClient.ts`, deep links (`deepLinks.ts`), Kannada/English strict i18n (`langFilter.ts`, `dateFormat.ts`, `uiHelpers.ts`), and toast state (`toastStore.ts`).
- **Singleton Audio Engine & Carousel-First Playback:** [`frontend/src/modules/player/playerStore.ts`](../frontend/src/modules/player/playerStore.ts) owns `<audio>` and `hls.js` outside React component lifecycles so view switches never interrupt audio and 250 ms progress ticks only re-render `InlineCardPlayer.tsx`. All 8 themes and mobile safe-area styles are preserved in `frontend/src/styles/` (`base.css`, `carousel.css`, `mobile.css`); `/static/icons/` remains mounted for YAML station/topic icons and RSS feeds.
- **PWA Caching & Freshness (`vite-plugin-pwa`):**
  - FastAPI serves `frontend/dist/index.html`, `/sw.js`, and `/manifest.webmanifest` with `Cache-Control: no-cache`, and mounts `/assets` for content-hashed bundles.
  - [`frontend/src/sw.ts`](../frontend/src/sw.ts) uses Workbox `injectManifest` precaching with **network-first** navigation/asset updates, **stale-while-revalidate** for `/static/icons/`, and **strictly bypasses** `/api/*`, `/archive/*`, `/data/*`, `/feeds/*`, cross-origin HLS streams, and HTTP `Range` requests.

### HTTP-Only CLI Frontend (`app/cli/`)
- Mirrors feature modules under [`app/cli/modules/`](../app/cli/modules/) (`auth`, `favorites`, `player`, `regular_programs`, `reminders`, `schedules`, `settings`, `sync_jobs`, `tags`, `telegram`), each split into `commands.py` (Click wiring), `api.py` (HTTP calls), and `view.py` (terminal/JSON output).
- **Strict Boundary:** Never imports backend repositories or SQLite directly. Every request routes through [`app/cli/core/api_client.py`](../app/cli/core/api_client.py) (`TarangaApiClient` using `httpx`, sending the matching `Origin` header, resuming remembered admin sessions after 401, and persisting scoped admin cookies in `~/.config/taranga-rewrite/session.json` with mode `0600`).

### Standalone Pipeline CLI (`app/pipeline/`)
- Separate Click entry point (`python -m app.pipeline`) invoking `PipelineService` directly on the local or OCI host for batch `pull`, `prep`, `colab`, `extract`, `sync`, and `learn-slots` operations.

---

## 6. Core Data & Execution Flows

### End-to-End Transcription & Schedule Extraction Pipeline
```mermaid
%%{init: {'theme': 'base', 'themeVariables': {'background': '#ffffff', 'lineColor': '#334155', 'fontFamily': 'system-ui, -apple-system, sans-serif', 'fontSize': '13px'}, 'flowchart': {'curve': 'stepAfter', 'nodeSpacing': 32, 'rankSpacing': 44}}}%%
flowchart LR
    classDef trigger fill:#c9971a,stroke:#9a7212,stroke-width:1.5px,color:#ffffff,font-weight:bold
    classDef stage fill:#f4d03f,stroke:#c9a215,stroke-width:1.5px,color:#1f2937,font-weight:bold
    classDef gpu fill:#0f766e,stroke:#115e59,stroke-width:1.5px,color:#ffffff,font-weight:bold
    classDef store fill:#2c5282,stroke:#1a365d,stroke-width:1.5px,color:#ffffff,font-weight:bold

    Cron(["OCI Timer / Admin\nSync Job"]):::trigger

    subgraph PipeBoundary["PIPELINE ORCHESTRATOR (app.pipeline sync)"]
        subgraph IngestBox["1. INGEST & PREP"]
            Pull(["pull\n1h Age Floor"]):::stage
            Prep(["prep\nWAV + Bulletin Gate"]):::stage
            Pack(["pack_batch_bundle\nYAML + Glossary Cache"]):::stage
        end

        subgraph GpuBox["2. REMOTE GPU WORKER"]
            Colab(["Colab L4 / T4\nWhisper + Gemma-2"]):::gpu
        end

        subgraph PublishBox["3. EXTRACT & HYGIENE"]
            Extract(["extract_schedules\nJSON + FTS5 Index"]):::stage
            AudioQC(["Audio Maintenance\nQC + 1h Lossless Merge"]):::stage
        end
    end

    subgraph OutputBox["GENERATED OUTPUTS"]
        WavQueue[("OCI pending WAV queue\n/data/hdd/code/scraper/bulletin_wavs")]:::store
        WebData[("web/data/*.json\n& transcripts/")]:::store
        FTS[("SQLite FTS5\ntranscript_fts")]:::store
        Archive[("fm_archive/\nCombined .m4a")]:::store
    end

    Cron --> Pull --> Prep --> WavQueue --> Pack --> Colab --> Extract --> AudioQC
    Extract --> WebData
    Extract --> FTS
    AudioQC --> Archive

    style PipeBoundary fill:#ffffff,stroke:#1d5fa7,stroke-width:2px,color:#0f4c81
    style IngestBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style GpuBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style PublishBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
    style OutputBox fill:#ffffff,stroke:#2b6cb0,stroke-width:1.5px,stroke-dasharray:5 4,color:#0f4c81
```

### Live/Archive Playback & Event-Driven Presence Flow
1. Browser loads `/` → fetches `/api/settings` and `/api/schedules/*` (merged with live YAML catalog, regular-program unifications, and tag visibility).
2. On play, `PlayerController` streams either live HLS (`hls.mjs`) or archived `.mp3`/`.m4a` via `GET /archive/{rel_path}` (Range-enabled, GZip-bypassed) and sends periodic presence heartbeats to `/api/presence/heartbeat`.
3. `PresenceService` triggers `_wake_telegram()` via `loop.call_soon_threadsafe`, waking `_telegram_loop` from zero-CPU idle sleep to emit active-listener updates while listeners remain connected.

### Feeds, Reminders & Tagged Downloads
- **Podcast / RSS:** `schedules/rss_feed.py` renders per-station XML feeds referencing `/archive/...` enclosures.
- **Calendar Reminders:** `reminders/ics_builder.py` generates RFC 5545 `.ics` files for single-event export or live `webcal://` subscriptions.
- **Tagged Downloads:** `GET /archive/download/{rel_path}` losslessly remuxes ID3/MP4 metadata tags via `FfmpegAudioBackend` into a temporary file cleaned up by Starlette's `BackgroundTask`.

---

## 7. Architecture Decision Log

| ADR | Title | Summary |
| --- | --- | --- |
| [ADR 001](./adr/001-yaml-only-regular-programs.md) | Pure YAML-Only Regular Programs | Removed SQLite tables and browser edit flows for regular programs in favor of declarative per-station `config/regular_programs/<station_id>.yaml` files with automatic unification and auto-tagging. |
| [ADR 003](./adr/003-oci-colab-pipeline.md) | Native Colab GPU Batch Runner & Standalone OCI Automation | Brought the full `pull → prep → colab → extract` pipeline, YAML-driven batch bundling, and OCI systemd automation inside `taranga-rewrite` with zero legacy repo runtime dependency. |
| [ADR 004](./adr/004-json-runtime-state-store.md) | Split Small Runtime State Out of `web/tags.db` into Atomic JSON Files | Kept relational broadcast metadata (`tags`, `favorites`, `reminders`, `transcript_fts`) in SQLite WAL while moving small mutable runtime state to `JsonFileStore` under `web/state/`. |
| [ADR 005](./adr/005-react-typescript-vite-pwa.md) | Migrate Web/PWA Frontend to React + TypeScript + Vite PWA | Replaced Vanilla ES Modules with React 19 + strict TypeScript + Vite PWA (`vite-plugin-pwa`), Zustand domain/audio stores, singleton HLS/audio engine, and reused CSS themes served from `frontend/dist/`. |
| [ADR 006](./adr/006-remember-admin-browser.md) | Remember an Admin Browser | Added an opt-in, rotating 30-day HttpOnly credential that resumes the existing short-lived admin session. |
| [ADR 007](./adr/007-oci-owned-pending-wav-queue.md) | OCI-Owned Pending WAV Queue | OCI owns bulletin-timed WAV preparation, the pending queue, and chunked Colab transcription. The host handles source playback copies and transcript extraction, with an explicit transcript-aware historical backfill command. |
| [ADR 008](./adr/008-hourly-station-scoped-colab-drains.md) | Station-Scoped Colab Drains | OCI drains capped station batches after a 10-minute delay, skips empty WAV queues, and rotates pending stations round-robin. |

---

## References
- [README.md](../README.md) — Project overview, quick start, and documentation ownership table
- [AGENTS.md](../AGENTS.md) — Project-specific agent rules, YAML config rules, and runtime constraints
- [docs/roadmap.md](./roadmap.md) — Delivery phases and exit checks
- [docs/features.md](./features.md) — Master committed feature catalog
- [docs/ideas.md](./ideas.md) — Uncommitted ideas and open design decisions
- [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) — Known issues, root causes, and fixes
