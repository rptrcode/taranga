# Taranga Ideas & Parking Lot

> Uncommitted / `Not planned` ideas, exploratory follow-ons, and open design decisions.  
> Keeping speculative items here ensures [docs/roadmap.md](./roadmap.md) and [docs/features.md](./features.md) stay focused on committed work.

## Graduation Workflow (`Capture → Commit → Ship`)
1. **Capture:** Log new ideas or follow-on enhancements below with brief motivation and open questions.
2. **Commit:** When prioritized, promote the idea into [docs/features.md](./features.md) (`Planned`) and assign it to a phase in [docs/roadmap.md](./roadmap.md).
3. **Ship:** Implement under `AGENTS.md` standards, verify via `pytest` + live Web UI/CLI, mark `Done` in `docs/features.md`, and remove from this parking lot.

---

## Short-Term Follow-On Candidates (`Not planned`)
- **Optional Telegram Heads-Up Alerts for Program Reminders (`#36` follow-on):** Reuse `app/modules/telegram/` to optionally ping Telegram `N` minutes before a saved reminder airs (event-driven wake loop, toggled via `config/reminders.yaml`).
- **Reminder Bell on Regular Program Cards:** Add the quick-reminder bell icon to Regular Program cards (defaulting `repeat_type` to `daily` or `weekly`) in addition to schedule cards.
- **Two-Tier `config/app.example.yaml` Split:** Track a host-neutral `config/app.example.yaml` while gitignoring host-specific paths in `config/app.yaml` if Taranga is ever shared across multiple developer machines.

## Long-Term / Exploratory Candidates (`Not planned`)
- **Direct Google Calendar OAuth 2.0 Two-Way Sync:** Real-time push/update/delete to Google Calendar for users who prefer not to use an `.ics` subscription app like ICSx⁵ (trade-off: requires Google Cloud OAuth credentials and consent setup).
- **Per-User Profiles / Multi-Device Sync:** Optional lightweight account sync for favorites, playback history, and reminders if Taranga ever moves beyond personal/family self-hosting.
- **Automated Program Clipping & Shareable Audio Snippets:** Export a short trimmed `.m4a`/`.mp3` excerpt of a specific timestamp range from an archived broadcast.

## Open Implementation Decisions
- **`#27` Playwright Stream Discovery Hosting:** Decide whether daily headless Playwright capture runs on the local Linux host or OCI VM (ARM64 Chromium memory footprint vs. residential IP availability).
- **`#37` Loudness Normalization Strategy:** Decide between client-side Web Audio `DynamicsCompressorNode` (zero re-encoding, works for Live + Archive) vs. pipeline EBU R128 loudness normalization (permanent archive consistency, extra CPU cost).
