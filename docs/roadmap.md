# Taranga Delivery Roadmap

> Strategic delivery phases and measurable exit checks for **Taranga (`taranga-rewrite`)**.  
> For item-by-item committed backlog status, see [docs/features.md](./features.md). For uncommitted / parking-lot ideas, see [docs/ideas.md](./ideas.md). Historical rewrite parity log is archived in [docs/rewrite.md](./rewrite.md).

## Target Architecture Components

| Component | Location | Responsibility |
| --- | --- | --- |
| **Backend Modular Monolith** | `app/modules/<feature>/` | Pure FastAPI domain modules (`router -> service -> repository`) with Pydantic v2 schemas, `Protocol` interfaces, and SQLite (`web/tags.db`) + JSON state (`web/state/`). |
| **Live YAML Config Layer** | `config/*.yaml` | Single-responsibility, `mtime`-cached user-configurable YAML files (no hardcoded presets, no secrets in repo). |
| **Web / PWA Frontend** | `templates/base.html`, `static/js/modules/<feature>/`, `static/sw.js` | Vanilla HTML/CSS/ES Modules following Separated Presentation (`controller -> api / view`), Carousel-first UX, Kannada/English i18n, and background Android PWA audio. |
| **HTTP-Only CLI Frontend** | `app/cli/modules/<feature>/` | Click CLI (`commands -> api / view`) calling the FastAPI server exclusively over HTTP (`httpx` + cookie persistence). |
| **Colab & OCI Sync Pipeline** | `app/modules/pipeline/`, `colab/`, `scripts/` | Automated WAV prep, Colab Whisper/Gemma transcription & schedule extraction, lossless audio QC/merging/tagging, and OCI overnight sync. |
| **Ops, Feeds & Calendar Sync** | `app/modules/telegram/`, `app/modules/reminders/`, `app/modules/schedules/rss_feed.py` | Active-listener & proactive Telegram ops alerts, RSS/Podcast feeds, and RFC 5545 `.ics` / `webcal://` program reminders for native Android Calendar. |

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
- **Scope:** Zero-polling event-driven scheduler/Telegram/SSE/live-rollover loops (`#24`), neutral title tense cleanup & long-title fallback (`#25`–`#26`), shareable deep links, playback speed & recently played history, continuous catch-up auto-play, desktop keyboard shortcuts, cross-date/cross-station full-text search, and multi-station "What's On Now" grid (`#29`–`#34`).
- **Exit checks:**
  - 0 idle background wakeups when no listeners or recurring schedules are active.
  - Deep links, full-text search, keyboard shortcuts, and "What's On Now" verified in Web UI, CLI, and `pytest`.

### Phase 3 — Ops Alerts, Audio Hygiene, Feeds & Calendar Reminders *(Done)*
- **Scope:** 5-minute Telegram active-listener updates (`#20`), proactive Telegram ops alerts & morning digest (`#38`), Podcast/RSS XML feeds (`#42`), audio quality checks / corrupt-silent cleanup / 1-hour lossless combining (`#44`), sync/console log rotation & secret redaction (`#45`), lossless ID3/MP4 tagging & tagged downloads (`#47`), Program Reminders (once & repeat) with native Android Calendar `.ics` / `webcal://` sync (`#36`), Listener-Facing Transcript Full-Text Search (`#49`), and Live Bookmarks with Deferred Slot/Archive Resolution (`#50`).
- **Exit checks:**
  - Post-extract audio maintenance runs cleanly without breaking archive playback or seeking.
  - Reminders CRUD, live `/feeds/reminders.ics`, per-event `.ics`, and Google Calendar quick-add pass unit, API, and CLI tests.

### Phase 4 — Stream Reliability, Archive Retention & Ops Tooling *(In Progress)*
- **Scope:** Automated daily Playwright live stream URL capture & sync (`#27`), backup live stream URL & trusted-domain allowlist (`#43`), smart archive retention policy protecting Favorited/Tagged slots (`#39`), automated OCI deploy health verification (`#40`), program chapter markers in combined `.m4a` hour files (`#48`), and admin listening insights dashboard (`#41`).
- **Exit checks:**
  - Live stream rotation and failover recover automatically with zero manual URL edits and dry-run/apply safety.
  - Retention pruning preserves all Favorited and Tagged recordings in dry-run and apply modes.
  - `scripts/deploy_oci.sh` verifies `taranga.service` active status, `/api/settings` HTTP 200, and YAML validity post-deploy.
  - Combined `.m4a` files display clickable program chapters in external players (VLC/Android).

### Phase 5 — Mobile Audio Polish, Offline PWA & Standalone Bot *(In Progress)*
- **Scope:** Background PWA playback for Android Chrome (`#21`, *Done*) and iOS Safari (`#21b`), offline episode pinning/downloads in PWA (`#35`), volume leveling / EBU R128 loudness normalization (`#37`), and standalone Telegram bot for `/users` and `/schedule` (`#22`).
- **Exit checks:**
  - Lock-screen / Control Center playback survives backgrounding on both Android Chrome and iOS Safari PWAs.
  - Pinned episodes play cleanly offline with quota visibility and one-tap eviction.
  - Authorized Telegram `chat_id`s can query active listeners and latest schedules without opening the Web UI.

### Phase 6 — Advanced Audio Intelligence & Storage Deduplication *(Planned)*
- **Scope:** Program-boundary offset detection (`#46`) and cross-station acoustic archive deduplication with reference-counted Trash handling (`#23`).
- **Exit checks:**
  - Offset suggestions improve playback start accuracy without mutating original archive recordings.
  - Deduplication dry-run reports accurately identify cross-station relays, and deleting one station slot never breaks another station's audio link.

---

## References
- [README.md](../README.md) — Project overview, quick start, and documentation index
- [AGENTS.md](../AGENTS.md) — Project-specific architecture, YAML, and workflow rules
- [docs/features.md](./features.md) — Master committed feature catalog (`#1`–`#48`)
- [docs/ideas.md](./ideas.md) — Uncommitted ideas and open design decisions
- [TROUBLESHOOTING.md](../TROUBLESHOOTING.md) — Known issues, root causes, and fixes
- [docs/rewrite.md](./rewrite.md) — Archived core rewrite parity log
