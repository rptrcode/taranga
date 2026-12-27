# ADR 004: Split Small Runtime State Out of `web/tags.db` into Atomic JSON Files

- **Status:** Accepted
- **Date:** 2026-12-22

## Context
Previously, `web/tags.db` (SQLite WAL) stored both relational broadcast metadata (`program_tags`, `tag_rules`, `tag_exclusions`, `favorites`) and small mutable runtime state (`sync_jobs`, `sync_schedules`, `user_settings`, `listener_names`), plus two unused legacy tables (`regular_program_edits`, `regular_program_cleanup`).

Because `_sync_scheduler_loop()` polls `tick_due_schedules()` every 15 seconds, opening and closing a WAL-mode SQLite connection on every tick continuously created, modified, and deleted `web/tags.db-wal` and `web/tags.db-shm`—triggering file-watcher activity on `web/tags.db*` every 15 seconds even when zero tags or schedules existed.

## Decision
1. **Keep relational broadcast metadata in SQLite (`web/tags.db`):**
   - `program_tags`, `tag_rules`, `tag_exclusions`, and `favorites` were retained at the time of this decision. The reminders module also stores `program_reminders` in this database.
2. **Move small mutable runtime state to thread-safe, in-memory-cached atomic JSON files under `paths.state_dir` (`./web/state` in `config/app.yaml`, overrideable via `TARANGA_STATE_DIR`):**
   - `sync_state.json` (`sync_jobs` + `sync_schedules`)
   - `user_settings.json` (`user_settings` overrides)
   - `listener_names.json` (`listener_names`)
3. **Centralize JSON concurrency in `app/core/json_store.py` (`JsonFileStore`):**
   - Lazy one-time disk load with in-memory reads. The scheduler now uses an event and the next due time to determine when to wake.
   - `threading.Lock` around read-modify-write mutations and atomic temp-file + `os.replace()` writes (skipped on no-op mutations).
4. **Preserve module boundaries:** Keep `SyncJobsRepositoryProtocol`, `SettingsRepositoryProtocol`, and `ListenerNameRepositoryProtocol` unchanged so pure services, routers, Web UI, and CLI require zero modifications.

## Trade-offs
- **Pros:** Eliminates SQLite WAL churn from recurring sync schedule reads; keeps `web/tags.db` clean and purpose-built; runtime state is human-readable JSON; zero service/API/UI changes.
- **Cons:** Two persistence mechanisms (SQLite for relational tag/favorite queries, JSON for small runtime state); assumes a single server process owns `web/state/*.json` (matches our single-process modular monolith architecture).
