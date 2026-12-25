# Taranga Future Roadmap

Planned UX, PWA, integration, and storage enhancements queued beyond the core parity modules archived in [docs/rewrite.md](./docs/rewrite.md).

> **Mandatory Implementation Standard (`AGENTS.md`):** Every roadmap item implemented in the future **must strictly follow all rules in [AGENTS.md](./AGENTS.md)** — modular monolith boundaries & stable public contracts, pure services (`router -> service -> repository`), Separated Presentation / Humble View / Explicit State Sync (`controller -> api / view`), anti-pattern guardrails (no Smart Views, Fat Controllers, God Objects, or circular imports), YAML-only non-secret config under `config/` with no hardcoded user-configurable parameters, secrets strictly via environment variables, Pros/Cons/Caveats/Recommendation for design alternatives, and updating `TROUBLESHOOTING.md`, `README.md`, and ADRs under `docs/adr/` when required.

---

## Feature Groups by Difficulty

| Group | Feature Group | Difficulty | Status | Included Items |
| --- | --- | --- | --- | --- |
| **A** | [Schedule & Live Streaming UX](#group-a--schedule--live-streaming-ux-easy--medium--x-done) | **Easy – Medium** | **Completed** | 1. Recorded-Only Default Schedule Loading *(Completed)*<br>2. Live Streaming Today-Schedule Sync, Live Highlight, Auto-Scroll & Sticky Quick-Icon App Bar *(Completed)* |
| **B** | [Localization & Date Presentation](#group-b--localization--date-presentation-easy--medium--x-done) | **Easy – Medium** | **Completed** | 3. Localized Short Dates — No Year in UI *(Completed)*<br>4. English / Kannada UI Language Switcher *(Completed)*<br>5. Strict Language-Filtered Text & Tags *(Completed)* |
| **C** | [Unified Main-Canvas Views & App-Bar Controls](#group-c--unified-main-canvas-views--app-bar-controls-easy--medium--x-done) | **Easy – Medium** | **Completed** | 6. Top-Level Stop / Resume Quick Control & Live Icon Button *(Completed)*<br>7. Inline List / Carousel Favorites, Regulars & Tags Toggle Views *(Completed)*<br>8. Inline Player Controls on Currently Playing Carousel Card *(Completed)* |
| **D** | [Easy — Quick UI & PWA Refinements](#group-d--easy--quick-ui--pwa-refinements--x-done) | **Easy** | **Completed** | 9. Block Pinch Zoom in PWA App *(Completed)*<br>10. App-Bar Play → Pause Icon State During Playback *(Completed)*<br>11. Animated Live Icon Moved to Second Row Next to Tags *(Completed)*<br>12. Remove List View & Layout Toggle Completely *(Completed)*<br>13. 3-Step Carousel Height Presets: Compact / +20% / +40% *(Completed)* |
| **E** | [Medium — Carousel-First UX, Full i18n, Themes & Alerts](#group-e--medium--carousel-first-ux-full-i18n-themes--alerts--x-done) | **Medium** | **Completed** | 14. Date Picker Switches to Schedule Without Pausing Live Audio *(Completed)*<br>15. Full Settings & Controls Localization on Language Switch *(Completed)*<br>16. Integrated Carousel-Only Player — Remove Bottom Player Bar & Unified Animated SVG Icons *(Completed)*<br>17. Additional Carousel Themes & Theme-Colored Live Icon *(Completed)*<br>18. Interactive Regular Program Group Episodes View *(Completed)*<br>19. PWA App Optimizations *(Completed)*<br>20. 5-Minute Active-User Listening Updates to Telegram *(Completed)* |
| **F** | [Difficult — Background PWA Audio & Standalone Bot](#group-f--difficult--background-pwa-audio--standalone-bot) | **Difficult** | **In Progress** | 21. Background Playback for PWA App — Android Chrome *(Completed)*<br>21b. Background Playback for PWA App — iOS Safari *(Planned)*<br>22. Standalone Telegram Bot — Current Users & Latest Schedule *(Planned)* |
| **G** | [Hardest — Cross-Station Audio Deduplication](#group-g--hardest--cross-station-audio-deduplication) | **Hardest** | **Planned** | 23. Cross-Station Archive Deduplication *(Planned)* |
| **H** | [Easy – Medium — Event-Driven Sleep & Zero-Polling Loops](#group-h--easy--medium--event-driven-sleep--zero-polling-loops--x-done) | **Easy – Medium** | **Completed** | 24. Event-Driven Sleep & Push Upgrades (Sync Scheduler, Telegram Reporter, SSE Log Streaming & Live Slot Rollover) *(Completed)* |
| **I** | [Easy – Medium — Schedule Text Normalization & Cleanup](#group-i--easy--medium--schedule-text-normalization--cleanup--x-done) | **Easy – Medium** | **Completed** | 25. Neutral Schedule Program Titles — Strip Past/Future Broadcast Tense Phrasing *(Completed)*<br>26. Long-Title Regular Program & Topic Heading Fallback *(Completed)* |
| **J** | [Medium — Automated Daily Live Stream Discovery](#group-j--medium--automated-daily-live-stream-discovery) | **Medium** | **Planned** | 27. Daily Playwright Live Stream URL Capture & Sync *(Planned)* |
| **K** | [Easy — PWA Automatic Updates](#group-k--easy--pwa-automatic-updates--x-done) | **Easy** | **Completed** | 28. Automatic PWA Asset Updates — Network-First JS/CSS & Idle Auto-Reload *(Completed)* |
| **L** | [Easy – Medium — Discovery, Sharing & Playback UX](#group-l--easy--medium--discovery-sharing--playback-ux--x-done) | **Easy – Medium** | **Completed** | 29. Shareable Program Deep Links *(Completed)*<br>30. Playback Speed Control & Recently Played History *(Completed)*<br>31. Continuous Catch-Up Auto-Play *(Completed)*<br>32. Desktop Keyboard Shortcuts *(Completed)*<br>33. Cross-Date / Cross-Station Full-Text Search *(Completed)*<br>34. Multi-Station "What's On Now" Live Overview Grid *(Completed)* |
| **M** | [Medium – Difficult — Offline PWA, Reminders & Audio Polish](#group-m--medium--difficult--offline-pwa-reminders--audio-polish) | **Medium – Difficult** | **In Progress** | 35. Offline Episode Pinning / Downloads in PWA *(Planned)*<br>36. Program Reminders & Native Android Calendar Sync *(Completed)*<br>37. Volume Leveling / Loudness Normalization *(Planned)* |
| **N** | [Easy – Medium — Operations, Retention & Listening Insights](#group-n--easy--medium--operations-retention--listening-insights) | **Easy – Medium** | **In Progress** | 38. Proactive Telegram Ops Alerts *(Completed)*<br>39. Smart Archive Retention Policy *(Planned)*<br>40. Automated OCI Deploy Health Verification *(Planned)*<br>41. Admin Listening Insights Dashboard *(Planned)* |
| **O** | [Easy – Difficult — Feeds, Stream Failover, Audio Quality & Log Hygiene](#group-o--easy--difficult--feeds-stream-failover-audio-quality--log-hygiene) | **Easy – Difficult** | **In Progress** | 42. Podcast / RSS Feed Export *(Completed)*<br>43. Backup Live Stream URL & Domain Allowlist *(Planned)*<br>44. Audio Quality Checks, Corrupt/Silent Cleanup & 1-Hour Combining *(Completed)*<br>45. Sync/Console Log Rotation & Secret Redaction *(Completed)*<br>46. Program-Boundary Offset Detection *(Planned)*<br>47. ID3 / MP4 Metadata Tagging for Archive Files *(Completed)*<br>48. Program Chapter Markers in Combined `.m4a` Hour Files *(Planned)* |

---

## Group A — Schedule & Live Streaming UX *(Easy – Medium)* — `[x] Done`

### 1. Recorded-Only Default Schedule Loading
- **Status:** Done
- **Difficulty:** Easy
- **Target Modules:** `schedules` (`static/js/modules/schedules/schedulesController.js`, `schedulesView.js`)
- **Implemented:**
  - In normal (non-live) mode, filters selectable dates to dates with at least 1 recording (`archive_files` / `recordings`) and automatically loads the latest recorded date.
  - Displays `"No recorded schedules available for <Station> yet."` when a station has 0 recordings across all dates.

### 2. Live Streaming Today-Schedule Sync, Running-Program Highlight & Auto-Scroll
- **Status:** Done
- **Difficulty:** Medium
- **Target Modules:** `player` (`playerController.js`), `schedules` (`schedulesController.js`, `schedulesView.js`), `static/css/base.css`, `static/css/carousel.css`, wired via `static/js/app.js`
- **Implemented:**
  - Entering or switching stations in Live mode loads today's IST (`Asia/Kolkata`, `YYYY-MM-DD`) schedule even with 0 recordings, or shows `"No schedule available for <Station> for today (<YYYY-MM-DD>)."` without displaying a stale date.
  - Exiting Live mode automatically reloads the latest recorded date; `stopLive()` is guarded with `wasLive` so normal archive playback never triggers reloads.
  - Highlights the currently running program (`.is-live-now` + `● Live` badge) in both Carousel (all 5 themes) and List views, auto-scrolls smoothly to it, and updates on a 30-second live rollover timer.
  - Expanded sticky `#app-header` with an always-visible `.header-quickbar` containing Date Picker (interactive calendar `#date-picker-dialog`), Favorites, Regulars, and Tags — icon + text on desktop (`> 640px`) and icon-only with compact corner badges on mobile (`≤ 640px`).

---

## Group B — Localization & Date Presentation *(Easy – Medium)* — `[x] Done`

### 3. Localized Short Dates (No Year in UI)
- **Status:** Done
- **Difficulty:** Easy
- **Target Modules:** `static/js/core/dateFormat.js` + `schedules`, `favorites`, `tags`, `regular_programs` controllers/views
- **Implemented:**
  - Shared `static/js/core/dateFormat.js` formats canonical ISO `YYYY-MM-DD` strings into localized short dates with no year (`en-GB` e.g. `20 Dec`, `kn-IN` e.g. `20 ಡಿಸೆಂ`), plus localized calendar month headings and short weekday labels.
  - Canonical ISO `YYYY-MM-DD` values are preserved in all option values, DOM `dataset`, storage keys, and API payloads while Humble Views render pre-formatted `dateLabel`s across date trigger/calendar, schedule list/carousel, favorites, tagged programs, exclusions, row-tag modal, and regular-program promote modal.

### 4. English / Kannada UI Language Switcher
- **Status:** Done
- **Difficulty:** Medium
- **Target Modules:** `templates/base.html`, `settings` (`settingsView.js`, `settingsController.js`), `schedules`, `favorites`, `tags`, `regular_programs`, wired via `static/js/app.js`
- **Implemented:**
  - Added `#lang-toggle` button inside the `#app-toolbar` controls drawer backed by `station_name_language` (`kannada` / `english`) via **Explicit State Sync** (`localStorage` for guests, `PUT /api/settings` for admins).
  - Live-updates `document.documentElement.lang`, station picker/trigger labels, program titles/headings, topic chips, tags, and short date labels across all views without page reload.

### 5. Strict Language-Filtered Text & Tags (Kannada / English)
- **Status:** Done
- **Difficulty:** Easy–Medium
- **Target Modules:** `static/js/core/langFilter.js`, `config/tag_translations.yaml`, `config/carousel_topics.yaml`, `app/modules/schedules/` (`GET /api/program-catalog`), `schedules`, `favorites`, `regular_programs`, `tags` controllers/views
- **Implemented:**
  - **Kannada view (`kn`):** Strictly suppresses English/Latin program text, station names, topic chips (`label_kn` from `config/carousel_topics.yaml`), and unmapped English tags.
  - **English view (`en`):** Strictly suppresses Kannada-script program text, station names, and unmapped Kannada tags.
  - Live `mtime`-cached `config/tag_translations.yaml` exposed on `GET /api/program-catalog` maps canonical tags to `{ kn, en }` display labels while preserving canonical tag keys in SQLite and API payloads.

---

## Group C — Unified Main-Canvas Views & App-Bar Controls *(Easy – Medium)* — `[x] Done`

### 6. Top-Level Stop / Resume Quick Control & Live Icon Button
- **Status:** Done
- **Difficulty:** Easy
- **Target Modules:** `templates/base.html`, `player` (`playerView.js`, `playerController.js`), `static/css/base.css`, `static/css/mobile.css`, wired via `static/js/app.js`
- **Implemented:**
  - Added `#header-playback-toggle` in `.header-right` (`toggleAnyPlayback()`) controlling whichever playback is active (Live stream or Archive queue) with `aria-pressed`, play/pause SVG icons, and resume memory for the last active stream/track.
  - Converted `#header-live` to a crisp radio/broadcast SVG icon button (icon + label on desktop `> 640px`, icon-only on mobile `≤ 640px`).

### 7. Inline List / Carousel Favorites, Regulars & Tags Toggle Views
- **Status:** Done
- **Difficulty:** Medium
- **Target Modules:** `favorites` (`favoritesController.js`, `favoritesView.js`), `regular_programs` (`regularProgramsController.js`, `regularProgramsView.js`), `tags` (`tagsController.js`, `tagsView.js`), `schedules` (`schedulesController.js`, `schedulesView.js`), wired via `static/js/app.js`
- **Implemented:**
  - Rendered **Favorites**, **Regulars**, and **Tags** directly inside `<main id="app-main">` (`#favorites-panel`, `#regular-programs-panel`, `#tags-panel`) using the active **Carousel** (with all 5 themes) or **List** layout, synced via `onLayoutChange`.
  - Wired `#favorites-btn`, `#regular-programs-btn`, and `#tags-btn` as stateless toggle buttons (`aria-pressed` / `.is-active`): clicking once opens the inline view; clicking again toggles off to `"schedule"` derived directly from `playerController.isLiveActive()` (Live today-schedule + auto-scroll when Live is active, or Schedule view when off).

### 8. Inline Player Controls on Currently Playing Carousel Card
- **Status:** Done
- **Difficulty:** Medium
- **Target Modules:** `schedules` (`schedulesController.js`, `schedulesView.js`), `player` (`playerController.js`), `static/css/carousel.css`, `static/css/mobile.css`, wired via `static/js/app.js`
- **Implemented:**
  - `PlayerController` exposes `getPlaybackSnapshot()` and emits `onPlaybackStateChange` + lightweight `onPlaybackProgress` snapshots through `static/js/app.js`.
  - `SchedulesView` renders compact `.inline-card-player` controls (`play/pause`, `−step`/`+step` seek, progress scrubber + elapsed/total time, and `prev`/`next` track buttons when `queueLength > 1`) directly inside the matching `.live-carousel-card` (`.is-playing-card`), updates progress in-place without rebuilding DOM, and routes control intents back to `PlayerController`.

---

## Group D — Easy — Quick UI & PWA Refinements — `[x] Done`

### 9. Block Pinch Zoom in PWA App
- **Status:** Completed
- **Difficulty:** Easy
- **Target Modules:** `templates/base.html`, `static/css/mobile.css`, `static/js/core/touchGestures.js`, `static/js/app.js`
- **Implemented:**
  - Updated viewport meta (`maximum-scale=1.0, user-scalable=no, viewport-fit=cover`), set `touch-action: manipulation` / `pan-y` in `mobile.css`, and added `preventPinchZoom()` in `touchGestures.js` blocking iOS `gesturestart`/`gesturechange` and multi-touch `touchmove` while keeping `A−` / `A+` zoom controls intact.

### 10. App-Bar Play → Pause Icon State During Playback
- **Status:** Completed
- **Difficulty:** Easy
- **Target Modules:** `player` (`static/js/modules/player/playerView.js`, `playerController.js`), `templates/base.html`, `static/css/base.css`
- **Implemented:**
  - Bound `play`, `playing`, `pause`, and `ended` listeners on both `archiveAudioEl` and `liveAudioEl` so `#header-playback-toggle` reliably switches between Play and Pause SVG icons and `aria-pressed` state whenever playback is active.

### 11. Animated Live Icon Moved to Second Row (Next to Tags)
- **Status:** Completed
- **Difficulty:** Easy
- **Target Modules:** `templates/base.html`, `static/css/base.css`, `static/css/mobile.css`, `player` (`playerView.js`)
- **Implemented:**
  - Moved `#header-live` into `.header-quickbar` right next to `#tags-btn` with auto-flowing equal mobile columns (`grid-auto-flow: column; grid-auto-columns: minmax(0, 1fr)`).
  - Added staggered `@keyframes taranga-live-wave` broadcast wave pulse animation when `.btn-live.is-live-active` is set, respecting `prefers-reduced-motion`.

### 12. Remove List View & Layout Toggle Completely
- **Status:** Completed
- **Difficulty:** Easy
- **Target Modules:** `templates/base.html`, `schedules`, `favorites`, `regular_programs`, `tags`, `static/css/base.css`, `static/css/mobile.css`, `static/js/app.js`, `config/ui_settings.yaml`, `app/modules/settings/models.py`
- **Implemented:**
  - Removed `#schedule-layout-toggle`, `renderScheduleList`, `.schedule-table` CSS, `schedule_layout` config, and all `list` layout branches across Schedule, Favorites, Regulars, and Tags — standardizing the Web UI on Carousel view.

### 13. 3-Step Carousel Height Presets (Compact / +20% / +40%)
- **Status:** Completed
- **Difficulty:** Easy
- **Target Modules:** `config/ui_settings.yaml`, `app/modules/settings/models.py`, `settings` (`settingsView.js`, `settingsController.js`), `templates/base.html`, `static/css/carousel.css`, `static/js/app.js`
- **Implemented:**
  - Added `carousel_height_preset` (`compact` = `8.5rem`, `medium` = `10.2rem` [+20%], `tall` = `11.9rem` [+40%]) in `config/ui_settings.yaml` and `DEFAULT_SETTINGS`, wired to `#carousel-height-toggle` via Explicit State Sync (`data-carousel-height` + `--carousel-card-min-h`).

---

## Group E — Medium — Carousel-First UX, Full i18n, Themes & Alerts — `[x] Done`

### 14. Date Picker Switches to Schedule Without Pausing Live Audio
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `schedules` (`schedulesController.js`), `player` (`playerController.js`), wired via `static/js/app.js`
- **Implemented:**
  - Clicking `#date-picker-btn` (even from Favorites, Regulars, or Tags) immediately switches the main canvas to Schedule view without pausing Live audio; Live audio stops only when a recorded schedule slot is explicitly played.

### 15. Full Settings & Controls Localization on Language Switch
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `config/ui_strings.yaml`, `app/modules/schedules/` (`GET /api/program-catalog`), `static/js/core/uiStrings.js`, `settings` (`settingsView.js`, `settingsController.js`), `templates/base.html`, `static/js/app.js`
- **Implemented:**
  - Live `mtime`-cached `config/ui_strings.yaml` exposed via `GET /api/program-catalog` and applied live via `applyUiStrings()` + `SettingsView` so all settings, toolbar buttons, quickbar labels, placeholders, and dialog headers update on Kannada/English switch.

### 16. Integrated Carousel-Only Player (Remove Bottom Player Bar & Unified Animated SVG Icons)
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `templates/base.html`, `static/js/core/inlineCardPlayer.js`, `player` (`playerController.js`, `playerView.js`), `schedules` (`schedulesController.js`, `schedulesView.js`), `favorites` (`favoritesController.js`, `favoritesView.js`), `static/css/base.css`, `static/css/carousel.css`, `static/css/mobile.css`, `static/js/app.js`
- **Implemented:**
  - Removed `<footer id="player-bar">` and dock modes completely; moved all player controls (play/pause, `−step`/`+step`, range scrubber + timestamps, sleep timer, multi-track prev/next + track pills) into the active carousel tile via shared `static/js/core/inlineCardPlayer.js`.
  - Applied identical click-to-play & inline player controls to **Favorites** cards (removing the separate `▶ Play` button) and moved compact `★`/`☆` favorite buttons to the top-right corner of cards to save vertical space.
  - Replaced mixed Unicode glyphs with one consistent SVG icon pack + animated playing equalizer bars (`prefers-reduced-motion` safe); clicking the app-bar Play button while paused resumes playback and auto-scrolls to the currently playing item.

### 17. Additional Carousel Themes & Theme-Colored Live Icon
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `static/css/carousel.css`, `static/css/base.css`, `settings` (`settingsView.js`), `config/ui_settings.yaml`
- **Implemented:**
  - Added 3 new carousel themes modeled on the user's reference screenshot (`vivid`, `aurora`, `pastel` — 8 themes total) with structured `.live-card-top` + `.live-card-icon-badge` anatomy and oversized right-side watermarks.
  - Updated `.btn-live.is-live-active` and live-wave animations to inherit the active theme text color (`var(--text)` / `var(--accent-soft)`) instead of hardcoded red.

### 18. Interactive Regular Program Group Episodes View
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `regular_programs` (`regularProgramsController.js`, `regularProgramsView.js`), `static/css/base.css`, wired via `static/js/app.js`
- **Implemented:**
  - Clicking a Regular Program carousel card opens its dated episodes list (`day_entries` / `dates`) with localized short dates, strict language-filtered titles, a Back button, and click-to-play support.

### 19. PWA App Optimizations
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `static/sw.js`, `templates/base.html`, `static/js/app.js`, `static/css/base.css`
- **Implemented:**
  - Upgraded `static/sw.js` with versioned `taranga-shell-v1` stale-while-revalidate caching for `/static/*` and network-first navigation fallback for `/` while bypassing `/api/*`, `/archive/*`, and `/data/*`.
  - Added `#offline-banner` (`online`/`offline` listeners) and `#pwa-install-btn` (`beforeinstallprompt`).

### 20. 5-Minute Active-User Listening Updates to Telegram
- **Status:** Completed
- **Difficulty:** Medium
- **Target Modules:** `app/modules/telegram/` (`models.py`, `schemas.py`, `interfaces.py`, `repository.py`, `service.py`, `dependencies.py`, `router.py`, `__init__.py`), `app/cli/modules/telegram/`, `config/telegram.yaml`, wired in `app/main.py` & `app/cli/main.py`
- **Implemented:**
  - Pure `TelegramReporterService` reading active listeners via `PresenceSnapshotProtocol`, formatting concise updates with idle suppression and unchanged-snapshot deduplication per live `mtime`-cached `config/telegram.yaml`, with secrets strictly from `TARANGA_TELEGRAM_BOT_TOKEN` & `TARANGA_TELEGRAM_CHAT_IDS`.
  - Wired `asyncio` background reporter loop in `app/main.py` lifespan, admin-only `GET /api/telegram/status` & `POST /api/telegram/send-now`, HTTP CLI `telegram status` / `send-now`, and unit/API tests (`tests/modules/telegram/test_service.py`).

---

## Group F — Difficult — Background PWA Audio & Standalone Bot

### 21. Background Playback for PWA App — Android Chrome
- **Status:** Completed
- **Difficulty:** Difficult
- **Target Modules:** `templates/base.html`, `static/js/app.js`, `player` (`static/js/modules/player/playerController.js`, `playerSync.js`, `playerResilience.js`), `static/sw.js`
- **Implemented:**
  - Attached persistent hidden `<audio id="archive-audio">` and `<audio id="live-audio">` elements in `templates/base.html` wired into `PlayerController`.
  - Upgraded `MediaSessionSync` with absolute-URL PNG artwork (`taranga-180.png`, `taranga-192.png`, `taranga-512.png`), dynamic mode/queue-bounded action handlers (`seekbackward`, `seekforward`, `seekto` with `fastSeek`, `previoustrack`, `nexttrack`), position-state sync on `loadedmetadata`/`durationchange`/`ratechange`/`seeked`, and a Live `pauseLive()` flow that preserves the lock-screen notification in `"paused"` state so Play resumes Live radio instead of falling back to archive.
  - Added modular `static/js/modules/player/playerResilience.js` with Android-tuned `hls.js` buffering (`ANDROID_HLS_CONFIG`), fatal `Hls.Events.ERROR` recovery (`startLoad` / `recoverMediaError` with exponential backoff), archive stall/error backoff recovery, and `visibilitychange` / `pagehide` / `online` lifecycle sync.
  - Preserved Media Session across archive-to-archive track transitions, fixed `loadedmetadata` seek-listener cleanup, added throttled 10s + background position persistence, and added wall-clock `sleepTimer.check()` on `timeupdate` / foreground resume.
  - Hardened `static/sw.js` (`taranga-shell-v7`) to explicitly bypass any `Range` header request and precache `taranga-180.png?v=4` & `taranga-512.png?v=4`.

### 21b. Background Playback for PWA App — iOS Safari
- **Status:** Planned
- **Difficulty:** Difficult
- **Target Modules:** `templates/base.html`, `player` (`static/js/modules/player/playerController.js`, `playerResilience.js`, `playerSync.js`, `playerTone.js`)
- **Requirements:**
  - Add native HLS (`application/vnd.apple.mpegurl`) stall/error reload recovery for iOS Safari standalone PWAs.
  - Handle iOS Safari-specific quirks: `playsinline` / `webkit-playsinline` attributes, suspending idle Web Audio `AudioContext` after station-switch chimes so it never competes with `<audio>` background routing, Safari-safe `setPositionState()` clearing, and real-device iOS lock-screen / Control Center verification.

### 22. Standalone Telegram Bot (Without Opening the Web App)
- **Status:** Planned
- **Difficulty:** Difficult
- **Target Modules:** `app/modules/telegram/` (command dispatcher + long-polling/webhook adapter), consuming `PresenceService` and `SchedulesService` via `Protocol` interfaces
- **Requirements:**
  - Allow authorized users to interact with Taranga directly from Telegram without opening the Web UI:
    - **Get current active users & now-playing files** (e.g. `/users` or `/nowplaying`).
    - **Get latest available schedule** for a station or default station (e.g. `/schedule`, `/schedule mysuru`, station inline keyboard buttons).
  - Enforce an authorized `chat_id` allowlist supplied via environment variables and keep all bot formatting in a dedicated presenter/formatter separate from domain services.

---

## Group G — Hardest — Cross-Station Audio Deduplication

### 23. Cross-Station Archive Deduplication
- **Status:** Planned
- **Difficulty:** Hardest
- **Target Modules:** `archive_files` / `cli_pipeline` (dedicated deduplication service & CLI command), `config/archive_dedup.yaml`
- **Requirements:**
  - Detect identical or relayed broadcasts recorded simultaneously across multiple stations (e.g., statewide Kannada/Sanskrit news relays or syndicated shows aired across Mysuru, Mangaluru, Dharwad, etc.).
  - Combine fast metadata pre-filtering (date, overlapping broadcast time window, similar duration) with acoustic fingerprinting / audio similarity matching so cross-station relays with different bitrates, codecs, or start offsets are identified accurately.
  - Deduplicate storage safely (canonical file + hardlink/symlink or shared archive reference) while preserving full playback compatibility across all station schedules.
  - Provide dry-run reports, admin review/approval before modifying disk files, and reference-counted Trash handling so removing one station's slot never breaks another station's audio link.

---

## Group H — Easy – Medium — Event-Driven Sleep & Zero-Polling Loops — `[x] Done`

### 24. Event-Driven Sleep & Push Upgrades (Replace Fixed Polling Loops)
- **Status:** Completed
- **Difficulty:** Easy – Medium
- **Target Modules:** `app/main.py`, `app/modules/sync_jobs/` (`service.py`, `providers.py`, `router.py`), `app/modules/auth/` (`service.py` — `PresenceService`), `app/modules/telegram/` (`service.py`), `static/js/modules/schedules/schedulesController.js`
- **Goal:** Eliminate unnecessary fixed-interval background wakeups and file tail-polling across backend and frontend while improving timing precision and strictly honoring `AGENTS.md` module boundaries (`Protocol` callbacks/events, pure services).

#### A. Recurring Sync Scheduler (`sync_jobs`)
- **Feature Using It:** Admin **Sync → Recurring Schedules** (automated daily, weekly, and staggered interval sync jobs).
- **How It Works Today:** `_sync_scheduler_loop()` in `app/main.py` sleeps blindly for `scheduler.poll_interval_seconds` (15s in `config/sync_jobs.yaml`) and calls `sync_jobs_service.tick_due_schedules()` in a loop—waking up 4×/min even when 0 schedules are enabled, and adding up to `poll_interval_seconds` of start drift.
- **How to Fix It:**
  1. Add a pure helper `SyncJobsService.seconds_until_next_due(now)` returning `float | None` from the in-memory `JsonFileStore` schedule list (`None` when 0 enabled schedules exist).
  2. Inject an optional `on_schedule_change` callback / `asyncio.Event` into `SyncJobsService` (triggered on `create_schedule`, `update_schedule`, `delete_schedule`).
  3. In `_sync_scheduler_loop()`, wait with `asyncio.wait_for(wake_event.wait(), timeout=delay)` (or `await wake_event.wait()` indefinitely when `delay is None`, capped to a max safety window e.g. 1h for clock-jump resilience).
  - **Result:** 0 idle wakeups when no schedules exist; exact-second firing when a schedule is due.

#### B. 5-Minute Active-User Telegram Reporter (`telegram` + `auth` presence)
- **Feature Using It:** **Telegram Active-Listener Updates** (sends concise active-listener summaries every 5 minutes when users are listening).
- **How It Works Today:** `_telegram_loop()` in `app/main.py` runs `await asyncio.sleep(interval)` every 5 minutes 24/7, even overnight when 0 listeners are connected (waking up just to discover `active_count == 0` and suppress sending).
- **How to Fix It:**
  1. Expose a lightweight listener-activity event hook on `PresenceService` (via a `Protocol` or callback registered in `app/main.py` wiring) that signals an `asyncio.Event` whenever active listeners transition from `0 → >0`.
  2. In `_telegram_loop()`, when `TelegramReporterService` reports 0 active listeners (and idle summary already sent/suppressed), await the presence wake event indefinitely instead of sleeping 5 minutes repeatedly; resume the 5-minute reporting cycle as soon as a listener connects.
  - **Result:** 0 overnight wakeups while keeping 5-minute reporting unchanged during active listening sessions.

#### C. Live SSE Sync Job & Console Log Streaming (`sync_jobs`)
- **Feature Using It:** Admin **Sync → Live Job Log & Console Log Viewer** (Server-Sent Events streaming real-time pipeline output to the Web UI).
- **How It Works Today:** `/api/jobs/{job_id}/stream` and `/api/console-logs/{log_name}/stream` in `app/modules/sync_jobs/router.py` poll the log file from disk every `250–400ms` (`await asyncio.sleep(0.25 if chunk_sent else 0.4)`).
- **How to Fix It:**
  1. For active background jobs owned by `SubprocessSyncCommandRunner` (`app/modules/sync_jobs/providers.py`), broadcast newly read stdout/stderr lines directly to subscribed per-job `asyncio.Queue` listeners (replaying existing file content once on subscribe for late joiners, then pushing live chunks with zero file polling).
  2. For standalone external CLI logs (`cli_*.log`), optionally replace the `400ms` sleep loop with Linux `inotify` (`IN_MODIFY`) or keep a low-frequency fallback when `inotify` is unavailable.
  - **Result:** Instant sub-millisecond log delivery in the UI with zero repeated `stat`/`read` disk polling.

#### D. Frontend Live-Mode Currently-Playing Program Rollover (`schedules`)
- **Feature Using It:** **Live Streaming Mode** (`.is-live-now` highlight, `● Live` badge, and smooth auto-scroll to the currently airing radio program).
- **How It Works Today:** `SchedulesController` (`static/js/modules/schedules/schedulesController.js`) runs `setInterval(() => this._handleLiveClockTick(), 30_000)` every 30 seconds while Live mode is active to detect when the clock crosses into the next program slot.
- **How to Fix It:**
  1. Compute the exact milliseconds until the next scheduled slot start time (`nextSlotStartMs - nowMs`, clamped to a safe minimum e.g. `1_000ms` and re-synced on `visibilitychange` when returning from a backgrounded tab).
  2. Schedule a single one-shot `setTimeout` instead of a 30-second `setInterval`, and re-arm it for the following slot after each rollover.
  - **Result:** Exact-second program rollover on the carousel with zero 30-second polling ticks.

#### Loops Intentionally Kept Periodic (Do Not Convert)
- **Browser Presence Heartbeat** (`static/js/modules/auth/authController.js`): Inherently periodic liveness ping required to keep server-side listener TTL active.
- **Subprocess Cancel Wait** (`app/modules/sync_jobs/providers.py`): Transient ≤5s wait only executed when an admin explicitly cancels a running job.

---

## Group I — Easy – Medium — Schedule Text Normalization & Cleanup — `[x] Done`

### 25. Neutral Schedule Program Titles (Remove Past/Future Broadcast Tense Phrasing)
- **Status:** Completed
- **Difficulty:** Easy – Medium
- **Target Modules:** `config/title_cleanup.yaml`, `app/modules/schedules/` (`title_normalizer.py`, `service.py`, `router.py`), `tests/modules/schedules/test_title_normalizer.py`
- **Implemented:**
  - Added live `mtime`-cached `config/title_cleanup.yaml` with Kannada and English regex rules stripping past/future broadcast tense phrasing (e.g. `ಪ್ರಸಾರವಾಗಲಿದೆ`, `ಪ್ರಸಾರವಾಯಿತು`, `ಆಲಿಸಬಹುದು`, `will be broadcast`, `was broadcast`, `You can listen to`) and trailing punctuation.
  - Added pure `normalize_program_title()` & `normalize_schedule_payload()` in `app/modules/schedules/title_normalizer.py` with non-empty fallback safety, applied live on `GET /data/<station_id>.json`.
  - Added unit tests in `tests/modules/schedules/test_title_normalizer.py`.

### 26. Long-Title Fallback via Regular Programs & Carousel Topics
- **Status:** Completed
- **Difficulty:** Easy – Medium
- **Target Modules:** `config/program_headings.yaml`, `app/modules/schedules/` (`models.py`, `schemas.py`, `repository.py`), `static/js/modules/schedules/headingSplitter.js`, `static/js/modules/schedules/schedulesView.js`
- **Implemented:**
  - Added live `mtime`-cached `max_heading_chars: 50` in `config/program_headings.yaml` exposed on `GET /api/program-catalog`.
  - Added `_fallbackLongTitle()` in `ProgramHeadingSplitter.split()` when Tiers 1–4 do not split a title exceeding `max_heading_chars`: (1) full-string Regular Programs / catalog candidate match respecting word boundaries, (2) Carousel Topics keyword match promoting localized `label_kn` / `label` to `heading` and full text to `subheading`, and (3) clean line-clamp fallback.
  - Suppressed duplicate `.live-card-topic-chip` in `SchedulesView` when the card heading matches the topic chip label.

---

## Group J — Medium — Automated Daily Live Stream Discovery

### 27. Daily Playwright Live Stream URL Capture & Sync
- **Status:** Planned
- **Difficulty:** Medium
- **Target Modules:** `app/modules/pipeline/` (dedicated stream-discovery service/stage & CLI command), `app/modules/sync_jobs/` (optional daily schedule trigger), `config/stations.yaml`, `config/stream_discovery.yaml`
- **Problem:**
  - Upstream Akashvani / Waves live HLS `.m3u8` URLs can rotate or expire without notice, requiring manual browser inspection and edits to `config/stations.yaml`.
- **Requirements:**
  - Run a headless Playwright job once per day (scheduled via `sync_jobs` or a `systemd` timer) to open the configured radio portal(s), intercept live `.m3u8` network requests for each station, and verify that each captured URL returns a valid HLS playlist (`200`/`302` + `#EXTM3U`).
  - Keep all portal URLs, station selectors/slugs, timeouts, and retry limits in live `mtime`-cached YAML under `config/stream_discovery.yaml` (no hardcoded URLs, selectors, or credentials).
  - Diff captured URLs against `config/stations.yaml` (`stations.<id>.live_stream_url`), support `--dry-run` and `--apply` modes with atomic file writes, and emit concise logs (plus optional Telegram notification) when any station URL rotates or fails capture.
  - Keep Playwright isolated behind a `Protocol` provider interface so unit tests can verify diffing, validation, and YAML update logic without launching a real browser.

---

## Group K — Easy — PWA Automatic Updates — `[x] Done`

### 28. Automatic PWA Asset Updates (Network-First JS/CSS & Idle Auto-Reload)
- **Status:** Completed
- **Difficulty:** Easy
- **Target Modules:** `static/sw.js`, `static/js/modules/player/playerSync.js`, `static/js/modules/player/playerController.js`, `templates/base.html`, `static/css/base.css`
- **Implemented:**
  - Switched `/static/js/*` and `/static/css/*` in `static/sw.js` (`taranga-shell-v11`) to network-first with offline cache fallback while keeping icons, vendor libraries, and manifest on stale-while-revalidate.
  - Added foreground `visibilitychange` `registration.update()` polling in `registerPlayerServiceWorker()`.
  - Added `controllerchange` handling that reloads automatically when playback is idle or reveals `#pwa-update-banner` (`"Update ready · Reload"`) when live/archive audio is actively playing.

---

## Group L — Easy – Medium — Discovery, Sharing & Playback UX — `[x] Done`

### 29. Shareable Program Deep Links
- **Status:** Completed
- **Difficulty:** Easy
- **Implemented:**
  - Added `static/js/core/deepLinks.js` parsing `/?station=<id>&date=<YYYY-MM-DD>&time=<HH:MM>` on load, syncing the browser URL via `history.replaceState`, highlighting/scrolling the linked card, and pre-loading its recording queue.
  - Added a Share button on every schedule card (`navigator.share` with clipboard fallback + `#app-toast` feedback) and CLI `schedules link <station_id> [--date] [--time]`.

### 30. Playback Speed Control & Recently Played History
- **Status:** Completed
- **Difficulty:** Easy
- **Implemented:**
  - Added YAML-configured `playback_speed_presets` (`0.8,0.9,1,1.15,1.25,1.5`), `default_playback_speed`, and `recently_played_max_items` in `config/ui_settings.yaml`.
  - Added inline card player speed control (`localStorage`-persisted, synced to Media Session) and a **Recently Played** panel (`static/js/modules/history/`) storing resume timestamps and track indices for one-tap catch-up.

### 31. Continuous Catch-Up Auto-Play
- **Status:** Completed
- **Difficulty:** Easy
- **Implemented:**
  - Added `catchup_autoplay_default` in `config/ui_settings.yaml`, per-browser toggle on the inline card player, and `onQueueEnded` auto-advance to the next chronological recorded slot (spanning days when at end-of-day).

### 32. Desktop Keyboard Shortcuts
- **Status:** Completed
- **Difficulty:** Easy
- **Implemented:**
  - Added `static/js/core/keyboardShortcuts.js` (`Space`/`K`, `←`/`J`, `→`/`L`, `,`/`.`, `[`/`]`/`0`, `A`, `S`, `/`, `C`/`D`/`T`, `R`, `N`, `H`, `1`–`4`, `?`) with input/dialog guards and a `#shortcuts-dialog` help modal.

### 33. Cross-Date / Cross-Station Full-Text Search
- **Status:** Completed
- **Difficulty:** Medium
- **Implemented:**
  - Added `SchedulesService.search_schedules()` and `GET /api/schedules/search?q=...&station_id=...&recorded_only=true&limit=50` searching Kannada, English, romanized titles, and tags across all stations/dates newest-first.
  - Wired HTTP-only CLI `schedules search <query>` (`app/cli/modules/schedules/`) and `schedulesApi.searchSchedules()` on the Web UI.
  - Added unit tests in `tests/modules/schedules/test_search.py`.

### 34. Multi-Station "What's On Now" Live Overview Grid
- **Status:** Completed
- **Difficulty:** Medium
- **Implemented:**
  - Added `SchedulesService.get_on_now()` and `GET /api/schedules/on-now` returning current and upcoming IST broadcast slots across all configured stations, plus HTTP-only CLI `schedules on-now`.
  - Added `#on-now-panel` (`static/js/modules/on_now/`) accessible from `.header-quickbar` and shortcut `N` with one-tap Live streaming, schedule jump, and 60s auto-refresh.

---

## Group M — Medium – Difficult — Offline PWA, Reminders & Audio Polish

### 35. Offline Episode Pinning / Downloads in PWA
- **Status:** Planned
- **Difficulty:** Difficult
- **Requirements:**
  - Let listeners pin/cache specific recorded episodes via Cache Storage / IndexedDB for offline commute playback, with clear storage-quota indicators and one-tap removal.

### 36. Program Reminders & Native Android Calendar Sync
- **Status:** Completed
- **Difficulty:** Medium – Difficult
- **Implemented:**
  - Added live `mtime`-cached `config/reminders.yaml`, SQLite `program_reminders` repository, pure RFC 5545 `.ics` / Google Calendar URL builder (`app/modules/reminders/ics_builder.py`), and FastAPI endpoints (`GET/POST/PUT/DELETE /api/reminders`, live subscribable `GET /feeds/reminders.ics`, and one-tap `GET /api/reminders/{id}.ics`).
  - Supports **Once**, **Daily**, **Weekdays**, **Weekends**, **Weekly (custom days)**, and **Monthly** repeat rules with optional end dates, `Asia/Kolkata` `VTIMEZONE`, `VALARM` lead-time presets, and `SEQUENCE` bumping on edits.
  - Wired into the Web UI (`static/js/modules/reminders/`, card bell button on schedule cards, `#reminder-dialog`, `#reminders-panel` with `webcal://` subscribe, copy feed URL, `.ics` download, and Google Calendar quick-add) and HTTP-only CLI (`reminders list|add|update|delete|feed-url|export-ics`).
  - Added unit, API, and CLI tests in `tests/modules/reminders/`.

### 37. Volume Leveling / Loudness Normalization
- **Status:** Planned
- **Difficulty:** Medium
- **Requirements:**
  - Keep volume consistent across stations and archive recordings via optional Web Audio dynamics compression in the player and/or EBU R128 loudness normalization in the audio pipeline.

---

## Group N — Easy – Medium — Operations, Retention & Listening Insights

### 38. Proactive Telegram Ops Alerts
- **Status:** Completed
- **Difficulty:** Easy
- **Implemented:**
  - Added `ops_alerts` live YAML config in `config/telegram.yaml` and pure health evaluators in `app/modules/telegram/ops_alerts.py` covering failed sync jobs (immediate), low disk space, stale stations (>24h), pending WAV backlog spikes, low Colab CU balance, `#44` corrupt/silent audio spikes, live `.m3u8` stream probes, silent service startup notices, and 1×/day silent morning health digests.
  - Built anti-spam guardrails: batched single-message periodic alerts, per-key cooldown, edge-triggered `✅ Recovered` notices, IST quiet hours (`silent` / `defer`), and Telegram `disable_notification` support; wired `POST /api/telegram/ops-check`, `POST /api/telegram/daily-digest`, periodic lifespan task, and HTTP-only CLI `telegram ops-check` / `telegram daily-digest`.

### 39. Smart Archive Retention Policy
- **Status:** Planned
- **Difficulty:** Medium
- **Requirements:**
  - Add YAML-configured retention rules (`config/retention.yaml`) with `--dry-run` / `--apply` to prune recordings older than `N` days while automatically protecting **Favorited** and **Tagged** slots.

### 40. Automated OCI Deploy Health Verification
- **Status:** Planned
- **Difficulty:** Easy
- **Requirements:**
  - Extend `scripts/deploy_oci.sh` with a post-deploy verification step checking `taranga.service` status, `/api/settings` HTTP 200, and live YAML config validity.

### 41. Admin Listening Insights Dashboard
- **Status:** Planned
- **Difficulty:** Medium
- **Requirements:**
  - Add an admin-only summary of weekly/monthly top stations, most-played programs, peak listening hours, and Live vs. Archive share derived from presence/playback metrics.

---

## Group O — Easy – Difficult — Feeds, Stream Failover, Audio Quality & Log Hygiene

### 42. Podcast / RSS Feed Export
- **Status:** Completed
- **Difficulty:** Easy – Medium
- **Implemented:**
  - Added pure RSS 2.0 + iTunes XML builder in `app/modules/schedules/rss_feed.py` and wired `GET /feeds/{station_id}.xml?lang=kn|en&limit=50&tag=<optional>` + `GET /feeds/index.json` in `app/modules/schedules/router.py`.
  - Added unit tests in `tests/modules/schedules/test_rss_feed.py`.

### 43. Backup Live Stream URL & Domain Allowlist
- **Status:** Planned
- **Difficulty:** Easy
- **Requirements:**
  - Support an optional `fallback_live_stream_url` per station in `config/stations.yaml` for automatic player failover when the primary `.m3u8` fails, plus trusted-domain validation when #27 (Playwright capture) updates URLs.

### 44. Audio Quality Checks, Corrupt/Silent Cleanup & 1-Hour Combining
- **Status:** Completed
- **Difficulty:** Medium
- **Implemented:**
  - Added `app/modules/schedules/audio_maintenance.py` and `config/audio_metadata.yaml` (live `mtime`-cached) with automatic post-`extract` hook in `app/modules/pipeline/service.py`.
  - Detects and deletes (or quarantines) 0-byte, corrupt/unreadable, truncated, and mostly-silent (`<= -60 dB`) audio files, then losslessly merges contiguous same-hour 15-min chunks on completed past days (`date < today IST`) into `:00`-aligned `_60m`/`_45m`/`_30m` files (Option A) with updated duration matching in `archive_matcher.py` and auto-seek support in `playerController.js`.

### 45. Sync/Console Log Rotation & Secret Redaction
- **Status:** Completed
- **Difficulty:** Easy
- **Implemented:**
  - Added `app/modules/sync_jobs/log_hygiene.py` (`prune_old_logs`, `redact_log_text`) with live `mtime`-cached `log_retention` settings in `config/sync_jobs.yaml` (`max_age_days`, `max_job_logs`, `max_console_logs`, `auto_prune_on_launch`, `redact_secrets`).
  - Scrubbed secrets across `GET /api/jobs/{id}?include_log=true`, SSE job/console streams, and persisted `summary_text`; added `POST /api/jobs/logs/prune`, auto-prune on job launch, admin UI **Prune Logs** button, HTTP-only CLI `sync-jobs prune-logs [--dry-run]`, and unit tests in `tests/modules/sync_jobs/test_log_hygiene.py`.

### 46. Program-Boundary Offset Detection
- **Status:** Planned
- **Difficulty:** Difficult
- **Requirements:**
  - When broadcasts run slightly early or late relative to the announced schedule, analyze silence or speech/music transitions near boundaries to suggest accurate start offsets without modifying original recordings.

### 47. ID3 / MP4 Metadata Tagging for Archive Files
- **Status:** Completed
- **Difficulty:** Easy – Medium
- **Implemented:**
  - Losslessly embeds `artist` (station), `date`, `album`, `title` (program title), `genre`, and `comment` via `ffmpeg -c copy` (ID3v2.3 for `.mp3`, MP4 atoms for `.m4a`) in `audio_maintenance.py`, skipping already-matching files.
  - Added on-the-fly tagged download endpoint `GET /archive/download/{rel_path}` with an inline player Download button, admin `POST /api/schedules/archive-maintenance`, HTTP-only CLI `schedules archive-maintenance`, and tests in `tests/modules/schedules/test_audio_maintenance.py`.

### 48. Program Chapter Markers in Combined `.m4a` Hour Files
- **Status:** Planned
- **Difficulty:** Easy – Medium
- **Requirements:**
  - Embed FFmpeg `FFMETADATA1` chapter markers for each program airing inside combined 1-hour `.m4a` files (`1000_..._60m.m4a`) so external players (VLC, Apple, Android) display clickable program chapters.
