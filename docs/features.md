# Taranga Master Feature Catalog

> Committed feature backlog for **Taranga (`taranga-rewrite`)**.  
> Delivery phases and exit checks live in [docs/roadmap.md](./roadmap.md). Uncommitted ideas live in [docs/ideas.md](./ideas.md).

## Status Definitions
- **Done:** Implemented in applicable Web UI and HTTP-only CLI surfaces. Use the tests and roadmap exit checks for verification coverage.
- **In progress:** Partially shipped or actively being built.
- **Planned:** Committed to the roadmap and ready to schedule.
- **Deferred:** Intentionally paused pending prerequisites or higher-priority work.

## Committed Feature Backlog

| Feature area | Difficulty | Priority | Status | Feature slice | Current scope, status notes, or dependency |
| --- | --- | --- | --- | --- | --- |
| Schedule & Live UX | Easy | High | Done | #1 Recorded-Only Default Schedule Loading | Filters normal mode to dates with recordings and auto-loads latest recorded date. |
| Schedule & Live UX | Medium | High | Done | #2 Live Today-Schedule Sync, Highlight & Auto-Scroll | Loads today's IST schedule in Live mode, highlights `.is-live-now`, auto-scrolls, and adds sticky `.header-quickbar`. |
| Localization & i18n | Easy | High | Done | #3 Localized Short Dates (No Year) | `static/js/core/dateFormat.js` formats ISO dates into localized `en-GB`/`kn-IN` short labels while keeping canonical ISO keys. |
| Localization & i18n | Medium | High | Done | #4 English / Kannada UI Language Switcher | `#lang-toggle` backed by `station_name_language` via Explicit State Sync; live-updates all views without reload. |
| Localization & i18n | Easy–Medium | High | Done | #5 Strict Language-Filtered Text & Tags | Suppresses opposite-script titles/stations/tags using live `config/tag_translations.yaml` & `config/carousel_topics.yaml`. |
| App-Bar & Canvas Views | Easy | High | Done | #6 Top-Level Stop / Resume & Live Icon Button | `#header-playback-toggle` controls active Live/Archive audio; `#header-live` uses broadcast SVG icon. |
| App-Bar & Canvas Views | Medium | High | Done | #7 Inline Favorites, Regulars & Tags Toggle Views | Renders Favorites, Regulars, and Tags inline inside `#app-main` as stateless toggle panels. |
| Player & Carousel | Medium | High | Done | #8 Inline Player Controls on Active Carousel Card | `.inline-card-player` renders play/pause, seek, scrubber, and prev/next directly inside the active card. |
| PWA & Mobile Polish | Easy | Medium | Done | #9 Block Pinch Zoom in PWA | Viewport lock + `touchGestures.js` blocks pinch zoom while preserving `A−`/`A+` text controls. |
| Player & Carousel | Easy | Medium | Done | #10 App-Bar Play → Pause Icon State | Bound audio lifecycle listeners on both archive and live `<audio>` elements. |
| App-Bar & Canvas Views | Easy | Medium | Done | #11 Animated Live Icon Next to Tags | Moved `#header-live` into `.header-quickbar` with staggered wave pulse animation (`prefers-reduced-motion` safe). |
| Player & Carousel | Easy | Medium | Done | #12 Remove List View & Layout Toggle | Standardized Web UI exclusively on Carousel layout; removed legacy table view & config. |
| Player & Carousel | Easy | Medium | Done | #13 3-Step Carousel Height Presets | `compact` / `medium` (+20%) / `tall` (+40%) configured in `config/ui_settings.yaml`. |
| Schedule & Live UX | Medium | High | Done | #14 Date Picker Without Pausing Live Audio | Opening date picker switches canvas to Schedule without interrupting Live audio until a recording is played. |
| Localization & i18n | Medium | High | Done | #15 Full Settings & Controls Localization | Live `config/ui_strings.yaml` exposed on `/api/program-catalog` and applied via `applyUiStrings()`. Shared Settings editing requires admin access, with overrides in `web/state/user_settings.json` by default. |
| Player & Carousel | Medium | High | Done | #16 Integrated Carousel-Only Player & Unified SVG Icons | Removed bottom player bar; unified inline card player across Schedule & Favorites with animated equalizer icons. |
| Player & Carousel | Medium | Medium | Done | #17 Additional Carousel Themes & Theme-Colored Live Icon | Added `vivid`, `aurora`, and `pastel` themes (8 total) and theme-inherited Live wave colors. |
| Regular Programs | Medium | Medium | Done | #18 Interactive Regular Program Episodes View with configured recurring weekdays | Clicking a Regular Program card opens its dated episodes list with click-to-play support. |
| PWA & Mobile Polish | Medium | High | Done | #19 PWA App Optimizations | Versioned `static/sw.js` shell caching, `#offline-banner`, and `#pwa-install-btn`. |
| Telegram & Ops | Medium | Medium | Done | #20 5-Minute Active-User Listening Updates | `app/modules/telegram/` reporter with idle suppression, deduplication, `config/telegram.yaml`, and CLI commands. |
| PWA & Mobile Polish | Difficult | High | Done | #21 Background PWA Playback — Android Chrome | Persistent `<audio>` elements, Media Session artwork/actions, `playerResilience.js` HLS/archive recovery, Range-safe SW. |
| PWA & Mobile Polish | Difficult | Medium | Planned | #21b Background PWA Playback — iOS Safari | Native HLS stall/error reload recovery, `playsinline`, idle `AudioContext` suspend, and Safari-safe `setPositionState()`. |
| Telegram & Ops | Difficult | Medium | Planned | #22 Standalone Telegram Bot (`/users`, `/schedule`) | Command dispatcher + long-polling/webhook consuming `PresenceService` & `SchedulesService` with `chat_id` allowlist. |
| Archive & Storage | Hardest | Low | Planned | #23 Cross-Station Archive Deduplication | Metadata pre-filter + acoustic fingerprinting, canonical file + links, dry-run reports, and ref-counted Trash (`config/archive_dedup.yaml`). |
| Performance & Architecture | Easy–Medium | High | Done | #24 Event-Driven Sleep & Scheduled Wakeups | Replaced fixed polling in sync scheduler, Telegram reporter, SSE job/console streams, and frontend live slot rollover. |
| Schedule Cleanup | Easy–Medium | Medium | Done | #25 Neutral Schedule Program Titles | Live `config/title_cleanup.yaml` regex rules stripping past/future broadcast tense phrasing on `GET /data/<station>.json`. |
| Schedule Cleanup | Easy–Medium | Medium | Done | #26 Long-Title Regular & Topic Fallback | `max_heading_chars: 50` fallback in `ProgramHeadingSplitter` via Regular Programs & Carousel Topics. |
| Stream Reliability | Medium | High | Planned | #27 Daily Playwright Live Stream URL Capture & Sync | Headless Playwright `.m3u8` capture + HLS validation, `--dry-run`/`--apply` sync to `config/stations.yaml` via `config/stream_discovery.yaml`. |
| PWA & Mobile Polish | Easy | High | Done | #28 Automatic PWA Asset Updates | Network-first JS/CSS in `static/sw.js`, foreground `registration.update()`, idle auto-reload / `#pwa-update-banner`. |
| Discovery & Sharing | Easy | Medium | Done | #29 Shareable Program Deep Links | `/?station=&date=&time=` deep link sync, Share button on cards, and CLI `schedules link`. |
| Player & Carousel | Easy | Medium | Done | #30 Playback Speed & Recently Played History | YAML-configured speed presets (`0.8×–1.5×`) and `static/js/modules/history/` resume panel. |
| Player & Carousel | Easy | Medium | Done | #31 Continuous Catch-Up Auto-Play | Auto-advances to next chronological recorded slot (including next day) when a slot queue finishes. |
| Discovery & Sharing | Easy | Low | Done | #32 Desktop Keyboard Shortcuts | `static/js/core/keyboardShortcuts.js` with input/dialog guards and `#shortcuts-dialog` help modal. |
| Discovery & Sharing | Medium | High | Done | #33 Cross-Date / Cross-Station Full-Text Search | `GET /api/schedules/search` and CLI `schedules search` across Kannada, English, romanized titles, and tags. |
| Discovery & Sharing | Medium | High | Done | #34 Multi-Station "What's On Now" Live Overview Grid | `GET /api/schedules/on-now`, The Web panel shows localized current and upcoming titles and subheadings, with 60s refresh and one-tap Live streaming. CLI `schedules on-now` includes titles and subheadings in text and JSON. |
| PWA & Mobile Polish | Difficult | Medium | Planned | #35 Offline Episode Pinning / Downloads in PWA | Pin/cache specific recorded episodes via Cache Storage / IndexedDB with storage-quota indicators and one-tap removal. |
| Reminders & Calendar | Medium–Difficult | High | Done | #36 Program Reminders & Calendar Export | SQLite `program_reminders`, `config/reminders.yaml`, RFC 5545 live `/feeds/reminders.ics` + single `.ics` + Google Calendar quick-add, card bell UI, and CLI `reminders`. |
| Audio Polish | Medium | Medium | Planned | #37 Volume Leveling / Loudness Normalization | Consistent loudness across stations/recordings via Web Audio dynamics compression and/or EBU R128 pipeline normalization. |
| Telegram & Ops | Easy | High | Done | #38 Proactive Telegram Ops Alerts | `ops_alerts` in `config/telegram.yaml`: failed jobs, disk/stale/WAV/Colab/stream checks, cooldowns, quiet hours, and morning digest. |
| Archive & Storage | Medium | High | Planned | #39 Smart Archive Retention Policy | `config/retention.yaml` with `--dry-run`/`--apply` pruning older than `N` days while protecting Favorited and Tagged slots. |
| Operations & Deploy | Easy | Medium | Planned | #40 Automated OCI Deploy Health Verification | Post-deploy check in `scripts/deploy_oci.sh` verifying `taranga.service`, `/api/settings` HTTP 200, and live YAML validity. |
| Analytics & Ops | Medium | Low | Planned | #41 Admin Listening Insights Dashboard | Admin-only weekly/monthly summary of top stations, most-played programs, peak hours, and Live vs. Archive share. |
| Feeds & Integrations | Easy–Medium | Medium | Done | #42 Podcast / RSS Feed Export | RSS 2.0 + iTunes XML feed at `GET /feeds/{station_id}.xml` and `GET /feeds/index.json`. |
| Stream Reliability | Easy | High | Planned | #43 Backup Live Stream URL & Domain Allowlist | Optional `fallback_live_stream_url` in `config/stations.yaml` for automatic failover + trusted-domain validation for `#27`. |
| Audio Pipeline | Medium | High | Done | #44 Audio Quality Checks, Corrupt/Silent Cleanup & 1-Hour Combining | Date-scoped post-extract QC and lossless merging of past-day 15-minute chunks. Silence detection is opt-in in `config/audio_metadata.yaml`. Today-only extraction skips archive maintenance. |
| Operations & Security | Easy | High | Done | #45 Sync/Console Log Rotation & Secret Redaction | `log_retention` in `config/sync_jobs.yaml`, secret redaction across logs/SSE/summaries, auto-prune, and CLI `sync-jobs prune-logs`. |
| Audio Pipeline | Difficult | Low | Planned | #46 Program-Boundary Offset Detection | Detect silence/speech-music transitions near slot boundaries to suggest accurate start offsets without mutating originals. |
| Audio Pipeline | Easy–Medium | Medium | Done | #47 ID3 / MP4 Metadata Tagging for Archive Files | Lossless `ffmpeg -c copy` tagging, on-the-fly `/archive/download/{rel_path}`, inline Download button, and CLI `schedules archive-maintenance`. |
| Audio Pipeline | Easy–Medium | Medium | Planned | #48 Program Chapter Markers in Combined `.m4a` Hour Files | Embed FFmpeg `FFMETADATA1` chapter markers for each program inside combined 1-hour `.m4a` files (builds on `#44` & `#47`). |
| Discovery & Sharing | Medium | High | Done | #49 Listener-Facing Transcript Full-Text Search | Incremental SQLite FTS5 index over cleaned Kannada/English transcripts (`config/transcript_search.yaml`), `GET /api/schedules/transcript-search`, `#transcript-search-panel` with slot jump & playback, and CLI `schedules search-transcripts`. |
| Schedule & Live UX | Medium | High | Done | #50 Live Bookmarks & Deferred Slot/Archive Resolution | One-tap `☆ Save Live` on `#live-player` saving unlisted/unscheduled live moments as pending Favorites; `GET /api/schedules/resolve-slot` auto-hydrates matched titles, `fm_archive/` fallback files, and exact `seek_seconds` once synced; CLI `schedules resolve-slot`. |
| Frontend Architecture | Difficult | Medium | Done | #51 React + TypeScript + Vite PWA Frontend Migration | Big-bang cutover from Vanilla ES Modules to React + TypeScript + Vite PWA (`vite-plugin-pwa`) using **Zustand** for domain/audio state and **reusing existing CSS** (8 themes + carousel/mobile shell); singleton audio engine for HLS/Media Session/background playback; FastAPI serves `frontend/dist/` while preserving `/static/icons/` and Workbox bypass for `/api/`, `/archive/`, `/data/`, and Range requests. |
| Discovery & Reliability | Medium | High | Done | #52 Cross-Station Syndicated Program Linking (Phase 1) | Opt-in `config/syndicated_programs.yaml` + `app/core/syndication.py` stamping `syndicated_id` during `extract`; cross-station audio fallback (`fallback_station`) & subheading enrichment; deduplication in all-stations Regular Programs, Tags, and Program Search across Backend, Web UI, and CLI. |
| Discovery & Reliability | Medium | Medium | Planned | #53 Cross-Station Syndicated Linking (Phase 2) | Follow-on syndication features building on `#52`: cross-station admin tag propagation, Favorites/History sibling sync, `resolve_slot()` fallback for live bookmarks, On Now live stream failover, and per-program syndicated RSS feeds. |
| Operations & Reliability | Medium | High | Done | #54 Live OCI Colab Sync Visibility | Sync & Health shows active OCI Colab lease, current/next batch, pending WAV counts by station, recent safe stage activity, watcher drain/reconcile settings, Colab batch/GPU settings, and the local transcript-sync interval, refreshed every 30 seconds; `sync-jobs oci-status` exposes the same status through the HTTP-only CLI. |
