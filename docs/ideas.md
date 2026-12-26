# Taranga Ideas & Parking Lot

> Uncommitted / `Not planned` ideas, exploratory follow-ons, and open design decisions.  
> Keeping speculative items here ensures [docs/roadmap.md](./roadmap.md) and [docs/features.md](./features.md) stay focused on committed work.

## Graduation Workflow (`Capture → Commit → Ship`)
1. **Capture:** Log new ideas or follow-on enhancements below with brief motivation and open questions.
2. **Commit:** When prioritized, promote the idea into [docs/features.md](./features.md) (`Planned`) and assign it to a phase in [docs/roadmap.md](./roadmap.md).
3. **Ship:** Implement under [AGENTS.md](../AGENTS.md) standards, verify via `pytest` + live Web UI/CLI, mark `Done` in [docs/features.md](./features.md), and remove from this parking lot.

---

## Short-Term Follow-On Candidates (`Not planned`)
- **Reminder Bell on Regular Program Cards & "On Now" Grid (`#36` follow-on):** Add the quick-reminder bell icon to Regular Program cards (defaulting `repeat_type` to `daily` or `weekly`) and the "What's On Now" live grid so listeners can set recurring reminders directly from those views.
- **Optional Telegram Heads-Up Alerts for Saved Reminders (`#36` follow-on):** Reuse `app/modules/telegram/` with an event-driven wake timer to optionally ping Telegram `N` minutes before a saved reminder airs (toggled via `config/reminders.yaml`).
- **Sleep Timer Smooth Fade-Out & "Stop at End of Current Program":** Add a gentle 5-second volume fade-out before stopping playback, plus an **"End of this program"** option alongside fixed minute presets.
- **Per-Show / Per-Tag Podcast RSS Feeds (`#42` follow-on):** Expose dedicated RSS/Podcast URLs per Regular Program or Topic Tag (e.g., `/feeds/regular/{station_id}/{slug}.xml`) so listeners can subscribe to a single favorite show in AntennaPod or Pocket Casts.
- **Client-Side Silence Skipping Toggle:** Optional Web Audio silence-trimming toggle in the inline player for faster catch-up listening on news bulletins and talk shows.
- **Two-Tier `config/app.example.yaml` Split:** Track a host-neutral `config/app.example.yaml` while gitignoring host-specific paths in `config/app.yaml` if Taranga is ever shared across multiple developer machines.

## Long-Term / Exploratory Candidates (`Not planned`)
- **Listener-Facing Transcript Full-Text Search:** Index cleaned Kannada/English bulletin transcripts so listeners can search *inside* spoken content (not just program titles) and jump directly to the matching broadcast slot.
- **Daily "Special Programs Today" Highlight Digest:** Auto-generate a concise morning summary (Telegram or Web card) of notable non-routine specials (concerts, dramas, yakshagana, interviews) across stations by filtering out routine daily repeats.
- **Automated Program Clipping & Shareable Audio Snippets:** Export a trimmed `.m4a`/`.mp3` excerpt of a chosen start/end timestamp range from an archived broadcast (with lossless ID3/MP4 tags) for easy WhatsApp/Telegram sharing.
- **Android Auto / Car Bluetooth Media Browse:** Explore a lightweight Trusted Web Activity (TWA) or companion Android wrapper exposing Taranga's station list, Favorites, and Recently Played via `MediaBrowserService` for hands-free car playback.
- **Direct Google Calendar OAuth 2.0 Two-Way Sync:** Real-time push/update/delete to Google Calendar for users who prefer not to use an `.ics` subscription app like ICSx⁵ (trade-off: requires Google Cloud OAuth credentials and consent setup).
- **Per-User Profiles / Cross-Device Sync:** Optional lightweight account sync for personal favorites, playback resume positions, and reminders if Taranga ever expands beyond single-household self-hosting.

## Open Implementation Decisions
- **`#27` Playwright Stream Discovery Hosting:** Decide whether daily headless Playwright capture runs on the local Linux host or OCI ARM64 VM (Chromium memory footprint vs. residential IP availability).
- **`#37` Loudness Normalization Strategy:** Decide between client-side Web Audio `DynamicsCompressorNode` (zero re-encoding, covers Live + Archive) vs. pipeline EBU R128 loudness normalization (consistent offline/downloaded files, extra CPU cost).
- **`#39` Archive Retention Granularity:** Decide between a single global retention window vs. per-station retention days in `config/retention.yaml` (with automatic protection for Favorited and Tagged slots).
- **`#48` Chapter Marker Re-tagging Scope:** Decide whether to embed FFmpeg `FFMETADATA1` chapters only on newly combined `.m4a` hour files going forward or include a one-time backfill command for existing past-day combined files.
