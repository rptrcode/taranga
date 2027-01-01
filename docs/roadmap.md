# Taranga Delivery Roadmap

> Strategic delivery phases and measurable exit checks for **Taranga (`taranga-rewrite`)**.  
> For item-by-item committed backlog status, see [docs/features.md](./features.md). For uncommitted / parking-lot ideas, see [docs/ideas.md](./ideas.md). Historical rewrite parity log is archived in [docs/rewrite.md](./rewrite.md).

Phase status records delivery history and intent. The exit checks below are acceptance criteria for automated and live verification.

## Target Architecture Components

| Component | Location | Responsibility |
| --- | --- | --- |
| **Backend Modular Monolith** | `app/modules/<feature>/` | Pure FastAPI domain modules (`router -> service -> repository`) with Pydantic v2 schemas, `Protocol` interfaces, and SQLite (`web/tags.db`) + JSON state (`web/state/`). |
| **Live YAML Config Layer** | `config/*.yaml` | Single-responsibility, `mtime`-cached user-configurable YAML files (no hardcoded presets, no secrets in repo). |
| **Web / PWA Frontend** | `frontend/src/`, `frontend/dist/`, `static/icons/` | React + TypeScript + Vite PWA (`vite-plugin-pwa`) with Zustand domain/audio stores, reused CSS themes, Carousel-first UX, Kannada/English i18n, and singleton HLS/background audio engine. |
| **HTTP-Only CLI Frontend** | `app/cli/modules/<feature>/` | Click CLI (`commands -> api / view`) calling the FastAPI server exclusively over HTTP (`httpx` + cookie persistence). |
| **Colab & OCI Sync Pipeline** | `app/modules/pipeline/`, `colab/`, `scripts/` | Automated WAV prep, Colab Whisper/Gemma transcription & schedule extraction, lossless audio QC/merging/tagging, and OCI overnight sync. |
| **Ops, Feeds & Calendar Sync** | `app/modules/telegram/`, `app/modules/reminders/`, `app/modules/schedules/rss_feed.py` | Active-listener & proactive Telegram ops alerts, RSS/Podcast feeds, and RFC 5545 `.ics` / `webcal://` program reminders for calendar import or subscription. |

---

## Delivery Phases

### Phase 0 — Core Rewrite Parity *(Done)*
- **Scope:** FastAPI modular monolith scaffolding, auth/presence, settings, schedules, audio player, favorites, regular programs, tags, sync jobs, HTTP-only CLI parity, and live YAML config migration (archived in [docs/rewrite.md](./rewrite.md)).
- **Exit checks:**
  - All core backend modules wired with `router -> service -> repository` and unit/API tests passing.
  - Web UI shell and HTTP-only CLI achieve full parity with the legacy app on port `8069`.

### Phase 1 — Carousel-First UX, Full i18n & PWA Polish *(Done)*
- **Scope:** Recorded-only default schedule loading, Live mode today-schedule sync & highlight, localized short dates, English/Kannada language switcher with strict language filtering, unified Carousel-only inline player with animated SVG icons & 8 themes, 3-step height presets, interactive Regular Program episodes, PWA app-shell caching, and automatic idle asset updates (`#1`–`#19`, `#28`).
- **Exit checks:**
  - Zero bottom player bar or list-view remnants; all playback controls live inside active carousel tiles.
  - Switching Kannada/English live-updates all labels, dates, titles, and tags without page reload.
  - PWA auto-updates JS/CSS network-first and prompts or reloads cleanly when idle.

### Phase 2 — Event-Driven Loops, Discovery & Playback UX *(Done)*
- **Scope:** Event-driven scheduler, listener reports, SSE, and live rollover (`#24`), neutral title tense cleanup & long-title fallback (`#25`–`#26`), shareable deep links, playback speed & recently played history, continuous catch-up auto-play, desktop keyboard shortcuts, cross-date/cross-station full-text search, and multi-station "What's On Now" grid (`#29`–`#34`).
- **Exit checks:**
  - The sync scheduler waits for a schedule change when no schedules are active. The listener reporter waits for active listeners. Ops alerts, presence heartbeats, and the open “What’s On Now” view have their own periodic work.
  - Verify deep links, full-text search, and "What's On Now" through their applicable Web UI, CLI, and automated checks. Verify keyboard shortcuts in the browser.

### Phase 3 — Ops Alerts, Audio Hygiene, Feeds & Calendar Reminders *(Done)*
- **Scope:** 5-minute Telegram active-listener updates (`#20`), proactive Telegram ops alerts & morning digest (`#38`), Podcast/RSS XML feeds (`#42`), audio quality checks / corrupt-silent cleanup / 1-hour lossless combining (`#44`), sync/console log rotation & secret redaction (`#45`), lossless ID3/MP4 tagging & tagged downloads (`#47`), Program Reminders (once & repeat) with `.ics` / `webcal://` export and subscription (`#36`), Listener-Facing Transcript Full-Text Search (`#49`), and Live Bookmarks with Deferred Slot/Archive Resolution (`#50`).
- **Exit checks:**
  - Post-extract audio maintenance runs cleanly without breaking archive playback or seeking.
  - Verify reminders CRUD, the live feed, and per-event exports with unit, API, and CLI tests. Verify Google Calendar quick-add and Android subscription in their respective clients.

### Phase 4 — Stream Reliability, Archive Retention & Ops Tooling *(Planned)*
- **Scope:** Automated daily Playwright live stream URL capture & sync (`#27`), backup live stream URL & trusted-domain allowlist (`#43`), smart archive retention policy protecting Favorited/Tagged slots (`#39`), automated OCI deploy health verification (`#40`), program chapter markers in combined `.m4a` hour files (`#48`), and admin listening insights dashboard (`#41`).
- **Exit checks:**
  - Live stream rotation and failover recover automatically with zero manual URL edits and dry-run/apply safety.
  - Retention pruning preserves all Favorited and Tagged recordings in dry-run and apply modes.
  - `scripts/deploy_oci.sh` verifies `taranga.service` active status, `/api/settings` HTTP 200, and YAML validity post-deploy.
  - Combined `.m4a` files display clickable program chapters in external players (VLC/Android).
  - Admins can view weekly and monthly station, program, peak-hour, and live-versus-archive listening summaries.

### Phase 5 — Mobile Audio Polish, Offline PWA & Standalone Bot *(In Progress)*
- **Scope:** Background PWA playback for Android Chrome (`#21`, *Done*) and iOS Safari (`#21b`), offline episode pinning/downloads in PWA (`#35`), volume leveling / EBU R128 loudness normalization (`#37`), and standalone Telegram bot for `/users` and `/schedule` (`#22`).
- **Exit checks:**
  - Lock-screen / Control Center playback survives backgrounding on both Android Chrome and iOS Safari PWAs.
  - Pinned episodes play cleanly offline with quota visibility and one-tap eviction.
  - Check loudness consistency across stations and recordings for the selected normalization strategy.
  - Authorized Telegram `chat_id`s can query active listeners and latest schedules without opening the Web UI.

### Phase 6 — Advanced Audio Intelligence & Storage Deduplication *(Planned)*
- **Scope:** Program-boundary offset detection (`#46`), cross-station acoustic archive deduplication with reference-counted Trash handling (`#23`), and exploratory Carnatic announcement-to-song discovery for long recordings.
- **Exit checks:**
  - Offset suggestions improve playback start accuracy without mutating original archive recordings.
  - Deduplication dry-run reports accurately identify cross-station relays, and deleting one station slot never breaks another station's audio link.
  - A Colab evaluation on long archive recordings produces timestamped Kannada/English announcement transcripts and pairs likely song introductions with the following Carnatic music interval. Report transcription and pairing accuracy against a manually reviewed sample before deciding whether to integrate it into schedule processing.

### Phase 7 — React + TypeScript + Vite PWA Frontend Modernization *(Done)*
- **Scope:** Big-bang migration of the Web/PWA frontend from Vanilla ES Modules to React + TypeScript + Vite PWA (`vite-plugin-pwa`), using **Zustand** for domain and high-frequency audio state and **reusing existing CSS** (`base.css`, `carousel.css`, `mobile.css`) for 8-theme and mobile carousel parity (`#51`).
- **Exit checks:**
  - `tsc --noEmit`, Vitest unit/component tests, and `vite build` succeed with zero errors; FastAPI serves `frontend/dist/` cleanly while preserving `/static/icons/`.
  - All 12 frontend modules, 8 themes, Kannada/English live i18n, deep links, keyboard shortcuts, and inline carousel player achieve full parity with zero playback glitches on view switches.
  - Singleton audio engine preserves HLS live streaming, Media Session controls, and Android/iOS background PWA playback; Service Worker strictly bypasses `/api/*`, `/archive/*`, `/data/*`, HLS streams, and HTTP `Range` requests.
  - Legacy `templates/base.html` and `static/js/` are retired, `tests/test_api_routes.py` passes, and `AGENTS.md`, `docs/architecture.md`, and a dedicated ADR are updated.

### Phase 8 — Cross-Station Syndicated Program Linking *(In Progress)*
- **Scope:** Canonical YAML syndication catalog (`config/syndicated_programs.yaml`) for truly relayed broadcasts (`#52` Phase 1: `syndicated_id` stamping, cross-station audio fallback + subheading enrichment during `extract`, and deduplication in Regular Programs, Tags, and Program Search — *Done*; `#53` Phase 2: cross-station admin tag propagation, Favorites/History sibling sync, `resolve_slot()` fallback, On Now live fallback, and syndicated per-program RSS feeds — *Planned*).
- **Exit checks:**
  - Relayed shows (e.g., `Vanita Vihara`, `Pragathi Patha`, `Pradesha Samachara`) deduplicate cleanly in all-stations Regulars, Tags, and Program Search while local shows remain strictly per-station.
  - When a station misses a syndicated slot recording (e.g., stream outage), `extract` attaches sibling fallback audio (`fallback_station`) and displays `via <station>` in Web UI and CLI.
  - Phase 2 extends syndication linking across admin tagging, Favorites/History, live bookmarks, and syndicated RSS feeds.

---

### Phase 9 — Live OCI Colab Sync Visibility *(Done)*
- **Scope:** Extend the existing Sync & Health status contract and section with live OCI watcher/Colab session, batch activity, pending WAV queue, and safe configuration details (`#54`). Refresh the OCI snapshot every 30 seconds while the Health tab is open and expose the same fields in the HTTP-only CLI.
- **Exit checks:**
  - Confirm the OCI status endpoint reports the active lease, queue sample, recent stage/batch messages, and whitelisted watcher/Colab/sync settings without exposing process arguments or credential values.
  - Verify the Sync & Health section refreshes automatically and `sync-jobs oci-status` presents the same operational details.
  - Run sync-job tests, frontend typecheck/tests/build, and documentation checks.

---

## References
- [README.md](../README.md) — Project overview, quick start, and documentation index
- [AGENTS.md](../AGENTS.md) — Project-specific architecture, YAML, and workflow rules
- [docs/architecture.md](./architecture.md) — Living system design and architecture blueprint
- [docs/features.md](./features.md) — Committed feature catalog and feature status
- [docs/ideas.md](./ideas.md) — Uncommitted ideas and open design decisions
- [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) — Known issues, root causes, and fixes
- [docs/rewrite.md](./rewrite.md) — Archived core rewrite parity log
