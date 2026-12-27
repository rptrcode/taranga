# ADR 001: Pure YAML-Only Regular Programs

## Context
The `regular_programs` module originally migrated two SQLite tables (`regular_program_edits`, `regular_program_cleanup`) along with browser edit modals, schedule-row promotion (`↻ Regular`), and manual Scan & Clean Up merge endpoints (`PUT /api/regular-programs`, `GET/POST /api/regular-programs/cleanup`).

In practice, Taranga's long-term workflow is **Automation-First**: recurring shows, canonical headings, spelling aliases, and automatic show tags are managed declaratively in YAML (`config/regular_programs/<station_id>.yaml`) rather than edited interactively in the browser. Both SQLite tables in production were empty (`0` rows).

## Decision
1. **Single Source of Truth in YAML:** Remove SQLite persistence (`regular_program_edits`, `regular_program_cleanup`) from `app/modules/regular_programs/`. All recurring show definitions live in per-station YAML files under `config/regular_programs/<station_id>.yaml` (and optional `regular_slots`/`weekly_slots` in `config/stations.yaml`), read live via `mtime` caching.
2. **Automatic Unification & Auto-Tagging:** `RegularProgramsService` matches each station's YAML slots (`station_id`, `slot_time`, optional `days`, and title/prefix aliases) against loaded broadcasts to:
   - Unify spelling variants automatically under the canonical YAML heading while preserving per-airing subheadings.
   - Automatically propagate `tags` to matching episodes via `TagsService` (`episode_tags`), defaulting to the Kannada title (`title.kn`) when `tags` is omitted, or using explicit `tags: [...]` / `tags: []`.
   - Keep single-date suppression working via SQLite `tag_exclusions` and guest visibility via the `hidden_tags` setting.
3. **Read-Only Web UI & CLI:** Remove browser editing, schedule promotion, and Scan & Clean Up UI/API/CLI commands, retaining `GET /api/regular-programs`, the read-only Regular Programs view (grouped cards, tags, episode accordion, inline playback), and `taranga regular-programs list`.

## Trade-Offs
- **Pros:** Single declarative source of truth; git-friendly and portable across OCI/local deployments; simpler backend and UI with zero edit/merge state conflicts.
- **Cons:** Changes to regular-program titles or tags require editing `config/regular_programs/<station_id>.yaml` (which live-reloads without restarting the server); `POST /api/tags/rename` does not rewrite YAML files.
