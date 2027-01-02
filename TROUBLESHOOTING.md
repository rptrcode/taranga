# Taranga Rewrite — Troubleshooting Guide

Known issues, root causes, and verified fixes for `taranga-rewrite`.

## WAV Preparation or Colab Starts on the Host

- **Symptoms:** A host command prepares WAVs or starts a local Colab session, or the OCI watcher queue stays empty while the host has pending WAV files.
- **Root Cause:** The host pipeline previously ran `prep` and `colab` against its own `web/pending_wavs` queue, while the OCI watcher owned a separate queue.
- **Fix (`app/modules/pipeline/service.py`, `app/modules/pipeline/repository.py`, `app/modules/pipeline/watcher.py`, and `app/pipeline/cli.py`):** Host sync skips WAV preparation and delegates Colab to OCI. Host archive pulls exclude `.wav` files. OCI watches source archive recordings and crops bulletin timings into its own queue. When WAVs exist, the watcher waits 10 minutes after arrival and after each run before starting the next station batch. Each run is capped at 10 WAVs across two dates. Recombine-only targets remain queued until WAV work exists, so an empty WAV queue does not query or start Colab. Pending stations rotate round-robin, including after watcher restarts. Each Colab session has a 2-hour-50-minute ceiling. Teardown retries `colab stop`, verifies that the session disappeared from `colab status`, and preserves an unconfirmed lease for the one-minute reaper. Heartbeats keep active leases fresh. Within a drain, daily transcript files move through the stages one at a time while the ASR and LLM stay loaded for the run. The worker returns completed outputs even if a later file fails. OCI removes a WAV only when the combined manifest includes its raw transcript and cleaned Kannada plus romanized output both exist. Failed and unfinished WAVs remain eligible for the next delayed run. Legacy host queue handoff checks raw transcripts and `.combined_manifest.json`, drops derived WAVs with confirmed transcripts, and transfers only unprocessed candidates in batches configured by `remote_pull.pending_wav_transfer_batch_size`. The watcher ignores hidden rsync staging paths. For newly configured historical bulletin timings, run `.venv/bin/python -m app.pipeline backfill-wavs --backfill-new-bulletins` and inspect the dry run, then add `--apply` to crop missing transcripts and transfer WAVs to OCI. The backfill checks raw transcript files and `.combined_manifest.json` before preparing each candidate. The OCI Activity view shows backlog counts by station, warns above 50 WAVs, and raises a high alert above 100. Log timestamps are displayed in IST.
- **Caveat / Verification:** The host may continue pulling non-WAV source recordings for archive playback. Completed OCI transcripts appear in host schedule extraction after a transcript pull. Smaller batches can require more provisioning cycles, and recombine-only targets wait for WAV work. A failed daily transcript may need to rerun, but completed daily outputs are retained and their WAVs are not selected again. Run `.venv/bin/pytest -q tests/modules/pipeline/test_pipeline.py tests/modules/pipeline/test_colab_runner.py tests/modules/pipeline/test_bulletin_audit.py tests/test_documentation.py`; deploy and verify OCI crop, queue, and drain behavior only after active sync work is idle.

## Live Sync Banners Show “Gathering Samples” or No ETA

- **Symptoms:** A live host or OCI banner has no useful estimate while a run is active, even though completed job or OCI run logs are retained.
- **Root Cause:** The OCI banner previously showed only estimates derived from live completed-WAV samples. Recombine-only runs can complete useful work without producing WAV samples, and host banners displayed a placeholder when no exact history match existed.
- **Fix ([`frontend/src/modules/sync_jobs/etaEstimator.ts`](frontend/src/modules/sync_jobs/etaEstimator.ts), [`LiveSyncBanner.tsx`](frontend/src/modules/sync_jobs/LiveSyncBanner.tsx)):** Seed the OCI estimate from successful runs with the same WAV-versus-recombine workload class, scale by available workload counts, and reduce remaining time as the run progresses. Prefer live sample-based Colab estimates when available. Host estimates continue using matching successful sync history. Hide the ETA when there is no comparable history or live sample.
- **Accuracy tracking:** Host daily and manual jobs log structured `sync_eta_observation` records at most once per minute and one `sync_eta_result` after completion. OCI runs log `oci_eta_observation` and `oci_eta_result` records using the historical or live-sample estimate and the finished OCI run duration. Records include predicted and actual wall-clock duration, signed error, and percentage error. Inspect `journalctl --user -u taranga.service` to compare predictions with outcomes. OCI status telemetry is cached for 15 seconds, while the banner polls every 5 seconds.
- **Caveat / Verification:** Historical durations are approximate when stations, files, model speed, or network conditions vary. Host estimates use only matching history from the same run category. Both banners show how many historical runs informed their estimates. Run `cd frontend && npm test -- --run && npm run build` and `.venv/bin/pytest -q tests/modules/sync_jobs/ tests/test_documentation.py`.

## Old Host or OCI Sync Logs Are Retained Too Long

- **Symptoms:** Completed local, scheduled daily, or OCI run logs remain after the configured retention period.
- **Root Cause:** Host cleanup previously ran only when a new sync launched, with a 14-day default. The OCI probe also kept only the recent tail of long run files, which dropped the start and workload entries needed for ETA matching.
- **Fix ([`config/sync_jobs.yaml`](config/sync_jobs.yaml), [`config/pipeline.yaml`](config/pipeline.yaml)):** Host manual and scheduled daily logs now use a seven-day age limit and a weekly age/count cleanup that protects active logs. OCI run JSONL logs are pruned weekly after seven days. The host probe preserves run-start and workload events with the recent log tail.
- **Prevention / Verification:** Check the admin Sync page for estimates based on recent matching history. Run `.venv/bin/pytest -q tests/modules/pipeline/test_pipeline.py tests/modules/sync_jobs/test_service.py tests/test_documentation.py` and `cd frontend && npm test -- --run && npm run build`.

## OCI Run Logs Do Not Appear

- **Symptoms:** An OCI Colab drain completes, but its run does not appear in the admin Sync page.
- **Root Cause:** The watcher could not write its OCI-local JSONL run file, or the host SSH status probe could not read the run files.
- **Fix:** Verify the watcher account can write its project `logs/oci_runs/` directory and that SSH from the host can read it. No allocator API, URL, or secret is used.
- **Prevention / Verification:** Inspect `journalctl -u taranga-oci-watcher.service` for file-write errors, then refresh the admin Sync page. A successful run creates `logs/oci_runs/oci_run_<id>.jsonl` with timestamps on every displayed line. Host job IDs cycle from `1` through `999`. OCI IDs are `1001` through `1999`, with the internal counter also cycling from `1` through `999`. The oldest matching record or log is removed when an ID is reused.

## Sync Banners Overflow on Mobile and Hide the Active Job ID

- **Symptoms:** Long OCI progress lines can widen the page on a phone, shifting content horizontally. The global running or queued sync banner does not identify its local job.
- **Root Cause:** Preformatted OCI progress text preserved unbroken lines, while the sticky banner's mobile children could exceed the viewport. Active job IDs were available in the UI state but were omitted from the global banner.
- **Fix (`frontend/src/modules/sync_jobs/LiveSyncBanner.tsx`, `SyncJobsPanel.tsx`, `frontend/src/styles/app.css`):** Wrap long OCI progress text, constrain the sticky banner to the viewport, and show the job ID in live and sync-panel notices whenever a local job is known.
- **Caveat:** OCI-only progress does not always map to a local sync job ID. In that case, the banner continues to identify the Colab session when available.
- **Prevention / Verification:** Run `npm --prefix frontend test -- --run`, `npm --prefix frontend run build`, and `.venv/bin/pytest -q tests/test_documentation.py`. Check a running local sync banner and a long OCI activity line at 360–430px viewport width.

## Admin Actions Ask for Sign-In After Several Hours

- **Symptoms:** Pull, Refresh OCI, Colab quota, or another admin action reports “Admin sign-in required” while the browser still has **Remember this browser for 30 days** enabled.
- **Root Cause:** The active admin session lasts 8 hours. The remembered credential lasts 30 days and is scoped to `/api/admin/session`, where it is rotated into a new 8-hour session. Ordinary HTTP requests could now recover after a 401, but live `EventSource` streams and the CLI used separate paths that did not renew the session.
- **Fix (`frontend/src/core/apiClient.ts`, `frontend/src/modules/sync_jobs/syncJobsStore.ts`, `app/cli/core/api_client.py`, `app/cli/modules/auth/`):** The shared browser client resumes after an admin API 401 and retries once. A failed live job stream checks the admin session, then reconnects once at the last received byte offset. CLI login now remembers the browser for 30 days by default, supports `--no-remember`, and the HTTP client resumes and persists rotated cookies after a 401. The CLI session file remains mode `0600`. Remember-token digests remain in `web/state/admin_remember_tokens.json`.
- **Caveat:** Recovery requires a valid, unexpired remember credential. If the 30-day credential expired, was revoked by logout, or was not enabled, the original sign-in error remains and the user must sign in again. The stream reconnect is attempted once per selected job log.
- **Prevention / Verification:** Run `npm --prefix frontend test -- --run`, `npm --prefix frontend run build`, `.venv/bin/pytest -q tests/cli/test_cli.py tests/modules/auth/test_service.py tests/test_api_routes.py tests/test_documentation.py`. Verify an expired 8-hour session resumes for pull, Refresh OCI, Colab, CLI calls, and an active job log stream when a remembered credential is still valid.

## App Status Banners Have Different Styling and Hide Operation Results

- **Symptoms:** Service restart, UI update, offline, and sync notices look unrelated. Successful reloads leave only a transient toast or no visible summary, and some notices cannot be dismissed.
- **Root Cause:** Each notice family defined its own layout and surface styles, while reload success was reported through short-lived toast state.
- **Fix:** Shared `.app-banner` styles now provide consistent spacing, borders, severity colors, and mobile wrapping. Service and UI reload success remain visible with a completion summary and a close button. Recent successful sync jobs show a concise title, job ID, and completion status. Detailed stage output remains in the Sync page and job log. Active notices retain their actions and can be closed.
- **Caveat:** UI reload, service restart, and sync completion confirmations persist in browser local storage until dismissed. A completed sync can seed a new confirmation when detected within ten minutes of finishing.
- **Prevention / Verification:** Run `npm --prefix frontend run build` and `npm --prefix frontend test -- --run`. Check offline, service restart, UI update, live sync, completed sync, and module error notices at mobile and desktop widths.

## Sync Page Does Not Estimate Completion Time by Run Type and Workload

- **Symptoms:** A running sync shows elapsed time without a useful total or per-stage estimate, and small and large runs appear interchangeable.
- **Root Cause:** The page did not compare completed jobs, separate scheduled daily runs from manual runs, or use available file counts. Older logs also lack wall-clock timestamps at stage boundaries, so historical per-stage durations cannot be recovered reliably.
- **Fix:** The Sync pipeline view estimates total and remaining time from up to 20 successful jobs with matching run type, stages, date scope, station count, and date count. It scales estimates when matching file counters are available. Job log hydration exposes counters and recorded stage durations, and new runner sessions record stage durations for future per-stage estimates. Host daily and manual estimates are separate from OCI Colab. Host and OCI ETA observations plus final prediction errors are emitted as structured service logs for accuracy review. The live banner also shows the OCI Colab active batch ETA from heartbeat token rate and a session-total ETA from completed WAV duration samples, including when no local sync job record exists. Completed, active, and queued WAV counts from the progress table feed the remaining-time calculation.
- **Caveat:** The initial per-stage historical estimates will be sparse until new jobs finish. Full-sync history is filtered by run category and scope. Colab total ETA is unavailable until the current session has at least one completed WAV with elapsed time, while the current batch ETA needs a positive heartbeat token rate and remaining token count. These values are estimates and do not include unpredictable retries or provisioning delays.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/sync_jobs/ tests/test_documentation.py`, `npm --prefix frontend test -- --run`, and `npm --prefix frontend run build`. Confirm scheduled and manual runs use separate samples and changed file counts adjust the estimate.

## Frontend Build Warns About the Radio Icon and a Large Entry Bundle

- **Symptoms:** Vite reports that `/static/icons/topics/radio.svg` cannot be resolved during the build and warns that the main JavaScript chunk exceeds 500 KB.
- **Root Cause:** The icon is served by the backend's `/static` mount but was absent from Vite's public asset tree. The app shell also eagerly imported every view, and the player eagerly imported the full HLS implementation.
- **Fix:** Mirror the radio icon into `frontend/public/static/icons/topics/radio.svg`, lazy-load navigation views in `frontend/src/App.tsx`, and load `hls.js/light` only when an HLS stream is requested in `frontend/src/modules/player/playerStore.ts`. The light build omits alternate audio, subtitles, DRM, and some advanced codec features. This trade-off suits the app's radio streams, which do not use those capabilities.
- **Prevention / Verification:** Run `npm --prefix frontend run build` and `npm --prefix frontend test`. Confirm no unresolved icon or chunk-size warning appears and that all 25 frontend tests pass.

## Sync & Health Alerts Are Difficult to Scan

- **Symptoms:** The Sync & Health page presents alerts from different operational areas together, making it difficult to find related issues.
- **Root Cause:** Alerts were displayed in one mixed list, grouped by severity instead of the affected operational area.
- **Fix:** Alerts have their own Sync & Health tab and render in Recording, Transcription backlog, Schedule & data quality, Infrastructure, and Other groups. Severity remains visible on each alert, and the UI displays all alerts instead of hiding entries after six. The Health & OCI tab stays focused on metrics and station health.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/sync_jobs/test_service.py tests/test_documentation.py` and `npm --prefix frontend run build`.

## Sync & Health Schedule Warnings Do Not Identify the Affected Slots

- **Symptoms:** A schedule warning reports only a station, count, and date for unscheduled/placeholder slots, leaving it unclear whether recordings are missing.
- **Root Cause:** `collect_station_health()` in [`app/modules/sync_jobs/health.py`](app/modules/sync_jobs/health.py) counted synthetic unscheduled slots and legacy `Broadcast (...)` placeholders without including their times or archive-file counts in the alert.
- **Fix:** Schedule warnings include each affected time and any archived-file count. These slots indicate that archived audio has no matched program entry. When files are attached, they remain available under the generic `Recorded Broadcast` label.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/sync_jobs/test_service.py` and confirm schedule alerts identify exact times and archive counts when available.

## OCI Deployment Succeeds but Host API Does Not Pick Up Changes

- **Symptoms:** `scripts/deploy_oci.sh` reports a successful deployment and the OCI watcher is active, but the live host API still runs the previous backend code or the API health check is missing from the deployment output.
- **Root Cause:** Taranga's user-facing API runs on the host from `/home/sptr/code/scraper/taranga-rewrite` as the user service `taranga.service`. `scripts/deploy_oci.sh` syncs to the separate `colorcode-vm` host at `/data/hdd/code/scraper/taranga` and restarts the OCI pipeline watcher `taranga-oci-watcher.service`. The OCI machine does not host the API listener on port `8069` in the current setup.
- **Fix:** For host backend changes, run `systemctl --user restart taranga.service` on the host and verify `systemctl --user is-active taranga.service` plus `curl --fail http://127.0.0.1:8069/api/health`. For OCI pipeline changes, run `./scripts/deploy_oci.sh` and verify `ssh colorcode-vm 'systemctl is-active taranga-oci-watcher.service'`. When shared pipeline code changes, do both.
- **Prevention / Verification:** Check the host-vs-OCI runtime table in [README.md](README.md#colab--oci-pipeline-workflow) and the agent restart rules in [AGENTS.md](AGENTS.md) before deploying. Do not use OCI port `8069` as the host API health check.

## Shravana Capture Cards Show Offline Despite Fresh Archive Files

- **Symptoms:** The Sync & Health page shows Shravana and Chromium as active, recent `.m4a` files have just been written, but all station cards say `Offline` and `No ffmpeg`.
- **Root Cause:** The OCI probe was changed to emit credential-safe `station=<id>` recorder summaries instead of full FFmpeg command lines. The capture parser still only recognized the older `fm_archive/<date>/<station>/` path format, so it discarded every active recorder.
- **Fix ([`app/modules/sync_jobs/health.py`](app/modules/sync_jobs/health.py)):** Parse both the sanitized `station=<id>` format and the legacy archive-path format. Keep full process arguments out of status output.
- **Prevention / Verification:** Keep a regression test for sanitized recorder summaries and run `.venv/bin/pytest -q tests/modules/sync_jobs/test_service.py`. A fresh OCI probe should show active recorder counts alongside recent file ages.

## RSS Feeds (`/feeds/{station_id}.xml`) Return 0 Episodes and `HEAD` Returns `405`

- **Symptoms:** Opening `/feeds/AIR_Mysuru.xml` returns a valid `<channel>` with zero `<item>` entries, podcast clients sending `HEAD` receive `405 Method Not Allowed`, and `GET /api/schedules/search` misses dict-shaped `days` payloads.
- **Root Cause:** `build_station_rss_xml()` (`app/modules/schedules/rss_feed.py`) and `SchedulesService.search_schedules()` (`app/modules/schedules/service.py`) checked `isinstance(payload.get("days"), list)`, whereas `web/data/<station>.json` stores `days` as a dict keyed by ISO date. Additionally, `/feeds/{station_id}.xml` only registered `GET` and hardcoded `type="audio/mpeg"` for `.m4a` enclosures.
- **Fix ([`app/modules/schedules/models.py`](app/modules/schedules/models.py), [`app/modules/schedules/rss_feed.py`](app/modules/schedules/rss_feed.py), [`app/modules/schedules/service.py`](app/modules/schedules/service.py), [`app/modules/schedules/router.py`](app/modules/schedules/router.py)):**
  - Added shared `iter_schedule_days(payload)` in `models.py` supporting both dict-keyed and list-shaped `days`, and wired it into `rss_feed.py` and `service.py`.
  - Inferred enclosure MIME type from file extension (`audio/mp4` for `.m4a`) and enabled `GET` + `HEAD` on `/feeds/{station_id}.xml`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/schedules/ tests/cli/test_cli.py`, restart `taranga.service`, and confirm `curl -I http://127.0.0.1:8069/feeds/AIR_Mysuru.xml` returns `200 OK` and `GET` returns populated `<item>` entries.

## Recorded Archive Files Missing From Schedule (Bulletin-Less Stations Like `FM_Amrutvarshini` and Partial-Day Gaps)

- **Symptoms:** Stations without schedule bulletins (such as `FM_Amrutvarshini`) show `"No schedule available"` (`days: {}`) even though `.m4a` recordings exist in `fm_archive`, and partially-transcribed days hide recordings that fall in unscheduled time gaps.
- **Root Cause:**
  1. `config/stations.yaml` defines `FM_Amrutvarshini` whereas Shravana/archive folders use `Amrutvarshini`; `index_archive_files()` (`app/modules/pipeline/extractor/archive_matcher.py`) indexed by raw folder name without alias mapping, so `extract_stage.py` found zero files for `FM_Amrutvarshini`.
  2. `extract_stage.py` only generated fallback slots when `if not slots:` (completely empty day), so any recording outside existing slot windows on partially-scheduled days was silently dropped.
- **Fix ([`config/stations.yaml`](config/stations.yaml), [`config/ui_strings.yaml`](config/ui_strings.yaml), [`app/modules/pipeline/extractor/archive_matcher.py`](app/modules/pipeline/extractor/archive_matcher.py), [`app/modules/pipeline/extract_stage.py`](app/modules/pipeline/extract_stage.py), [`app/modules/pipeline/extractor/regular_slots.py`](app/modules/pipeline/extractor/regular_slots.py), [`app/modules/schedules/service.py`](app/modules/schedules/service.py), [`app/modules/sync_jobs/health.py`](app/modules/sync_jobs/health.py), [`frontend/src/modules/schedules/SchedulesPanel.tsx`](frontend/src/modules/schedules/SchedulesPanel.tsx), [`frontend/src/styles/app.css`](frontend/src/styles/app.css), [`app/cli/modules/schedules/view.py`](app/cli/modules/schedules/view.py)):**
  - Added `archive_aliases: [Amrutvarshini]` in `config/stations.yaml` and wired `build_station_alias_map()` into `index_archive_files()` and `sync_jobs/health.py`.
  - Updated `attach_archive_coverage()` to return unmatched recordings and added `build_unscheduled_slots()` to group unmatched files by clock hour into compact `unscheduled: True` slots inline in chronological order (excluded from Regular Programs clustering and keyword search).
  - Rendered `unscheduled` cards with dashed muted styling and localized `Unscheduled` / `ವೇಳಾಪಟ್ಟಿ ಇಲ್ಲ` badges in Web UI, and `[unscheduled]` tags in the CLI.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_extract_stage.py tests/modules/schedules/ tests/modules/sync_jobs/test_service.py tests/cli/test_cli.py tests/test_documentation.py`, `npm --prefix frontend test -- --run`, and `npm --prefix frontend run build`, then run `extract --apply` and confirm `web/data/FM_Amrutvarshini.json` populates hourly playable slots.

## Pipeline State Diagram Shows Empty Substage Circles and No Live Upload/Station Details

- **Symptoms:** In **Sync & Health → Pipeline State**, active jobs show empty `○` substage nodes (e.g., `Provision & Upload`) with only static description text instead of live file upload counts, stations being processed, or per-stage log metrics, and `Extract & Maintain` can appear before `Prep WAVs` / `Colab GPU`.
- **Root Cause:**
  1. `SyncJobRecord` (`app/modules/sync_jobs/models.py`) and `SyncJobsRepository._ALLOWED_JOB_UPDATE_FIELDS` (`app/modules/sync_jobs/repository.py`) omitted `skipped_stages`, `current_substage`, `completed_substages`, and `substage_detail`, silently dropping all substage updates emitted by `SubprocessSyncCommandRunner`, and `stream_job_logs()` (`router.py`) excluded substage/metrics fields from SSE `state_key`.
  2. Stages were stored and rendered in arbitrary click order rather than canonical execution order (`pull → pull_transcripts → prep → colab → extract`), and `SyncJobsPanel.tsx` did not auto-attach SSE to an already-running job.
- **Fix ([`app/modules/sync_jobs/progress_parser.py`](app/modules/sync_jobs/progress_parser.py), [`app/modules/sync_jobs/models.py`](app/modules/sync_jobs/models.py), [`app/modules/sync_jobs/repository.py`](app/modules/sync_jobs/repository.py), [`app/modules/sync_jobs/providers.py`](app/modules/sync_jobs/providers.py), [`app/modules/sync_jobs/service.py`](app/modules/sync_jobs/service.py), [`app/modules/sync_jobs/router.py`](app/modules/sync_jobs/router.py), [`frontend/src/modules/sync_jobs/SyncPipelineDiagram.tsx`](frontend/src/modules/sync_jobs/SyncPipelineDiagram.tsx), [`frontend/src/modules/sync_jobs/SyncJobsPanel.tsx`](frontend/src/modules/sync_jobs/SyncJobsPanel.tsx), [`app/cli/modules/sync_jobs/view.py`](app/cli/modules/sync_jobs/view.py)):**
  - Added pure incremental log parser `progress_parser.py` extracting structured per-stage/substage `stage_metrics` (upload counts, stations, dates, batches, GPU, ASR/LLM progress, extract stats) with multi-batch Colab substage resets.
  - Persisted substage fields and `stage_metrics` in `SyncJobRecord` / `SyncJobsRepository`, hydrated legacy/running job logs on read, included them in SSE `state_key`, enforced canonical stage order, rendered dynamic telemetry in Web UI and CLI, and auto-attached SSE for active jobs.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/sync_jobs/ tests/cli/test_cli.py tests/test_documentation.py`, `npm --prefix frontend test -- --run`, and `npm --prefix frontend run build`.

## `prep` Misses Mid-Hour Bulletins (e.g., `06:45-06:50`) on Older Merged `_60m` / `_45m` Archive Files

- **Symptoms:** Running `app.pipeline sync --stages prep,colab,extract --station AIR_Hospet --date-mode all` only prepares `06:45` WAVs for today's unmerged 15-minute chunks and skips `0600_DDMMYY_60m.m4a` / `0615_DDMMYY_45m.m4a` on older archived days.
- **Root Cause:** `_discover_local_bulletin_files()` and `run_pull()` in [`app/modules/pipeline/service.py`](app/modules/pipeline/service.py) passed `cfg.chunk_duration_min` (`15m`) to `overlaps_bulletin_windows()` instead of parsing the actual duration suffix via `parse_chunk_duration_minutes(path.name, default_min=cfg.chunk_duration_min)`. As a result, `0600_*_60m.m4a` was treated as `06:00–06:15` instead of `06:00–07:00`.
- **Fix ([`app/modules/pipeline/service.py`](app/modules/pipeline/service.py), [`tests/modules/pipeline/test_pipeline.py`](tests/modules/pipeline/test_pipeline.py)):** Updated both `_discover_local_bulletin_files()` and `run_pull()` to resolve chunk duration with `parse_chunk_duration_minutes(path.name, default_min=cfg.chunk_duration_min)` (still capped by the next chunk's start time when present).
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_pipeline.py` and verify `.venv/bin/python -m app.pipeline sync --stages prep --station AIR_Hospet --date-mode all --force` (dry-run) discovers `0600_*_60m.m4a` and `0615_*_45m.m4a` files for `06:45-06:50`.

## Colab GPU Runtime Left `IDLE` for Hours After `RuntimeError: Connection was lost.`

- **Symptoms:** `colab status` on OCI shows a `taranga-*` T4/L4 runtime sitting `Status: IDLE` for hours burning compute units while `taranga-oci-watcher.service` logs `[colab hb] exec batch N | step=2h32m | silent=2h32m` after an earlier `RuntimeError: Connection was lost.` traceback.
- **Root Cause:**
  1. When `google-colab-cli`'s websocket drops (`RuntimeError: Connection was lost.`), a non-daemon background thread inside `colab exec` can keep the subprocess alive and stdout open indefinitely. `ColabCliStageRunner._invoke_cmd()` had no silence or wall-clock timeout, so it blocked forever without reaching `finally: colab stop`.
  2. `finally: colab stop` previously sat inside `try:` *after* `_provision_gpu()`, did not retry or verify exit codes, did not run on `SIGTERM` (e.g., `systemctl restart`, `deploy_oci.sh`, Web UI Cancel Job), and had no durable lease or out-of-band reaper for orphaned `IDLE` `taranga-*` sessions.
- **Fix ([`config/oci.yaml`](config/oci.yaml), [`app/modules/pipeline/colab/models.py`](app/modules/pipeline/colab/models.py), [`app/modules/pipeline/colab/lease.py`](app/modules/pipeline/colab/lease.py), [`app/modules/pipeline/colab/runner.py`](app/modules/pipeline/colab/runner.py), [`app/modules/pipeline/watcher.py`](app/modules/pipeline/watcher.py), [`app/modules/pipeline/service.py`](app/modules/pipeline/service.py), [`app/pipeline/cli.py`](app/pipeline/cli.py)):**
  - Added durable session lease (`logs/colab_lease.json`), process-group isolation (`start_new_session=True`), and YAML-configurable `exec_silence_timeout_sec` (`900s`), `cmd_timeout_sec` (`600s`), `stop_timeout_sec` (`60s`), `stop_retries` (`3`), `idle_reaper_grace_sec` (`300s`), and `max_session_runtime_sec` (`10800s`).
  - Wrapped `_provision_gpu()` inside `finally:` teardown with verified/retried `_stop_session()`, wired `SIGTERM` handlers in `watcher.py` and `app/pipeline/cli.py` to call `stop_active_colab_sessions()`, and added an independent `cleanup_idle_sessions()` reaper on watcher startup, every 5 minutes, and before provisioning.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_colab_runner.py`, deploy via `scripts/deploy_oci.sh`, and confirm `colab status` on OCI reports `No active sessions.` whenever no batch is running.

## Live OCI Capture (Shravana) Shows Wrong Capturing/Stalled Count (e.g., `10/12 capturing`) When All Streams Are Active

- **Symptoms:** In **Sync → Live OCI Capture (Shravana)** (and the public capture pill), healthy active streams show as `stalled` with yesterday's `.m4a` file (e.g., `10/12 capturing`, `2 stalled`) while `journalctl -u shravana@opc.service` shows all 12 `ffmpeg` workers `OK / ACTIVE`.
- **Root Cause:** `SshOciStatusProvider.fetch_oci_status()` in [`app/modules/sync_jobs/health.py`](app/modules/sync_jobs/health.py) selected `latest_day` using `ls -1dt /data/hdd/code/scraper/fm_archive/[0-9][0-9][0-9][0-9][0-9][0-9] | head -n 1` (directory `mtime`). When an older day folder (e.g., `281226`) had subdirectories cleaned up, its directory `mtime` became newer than today's folder (`291226`, whose own `mtime` does not change when `ffmpeg` writes inside `291226/<station>/`), causing the probe to inspect yesterday's remaining `.m4a` files.
- **Fix ([`app/modules/sync_jobs/health.py`](app/modules/sync_jobs/health.py), [`tests/modules/sync_jobs/test_service.py`](tests/modules/sync_jobs/test_service.py)):**
  - Replaced `ls -1dt` with `ls -1d ... | awk -F/ '{b=$NF; printf "%s%s%s %s\n", substr(b,5,2), substr(b,3,2), substr(b,1,2), $0}' | sort -rn | head -n 1` so `latest_day` always selects the newest calendar `DDMMYY` directory.
  - Updated `_parse_oci_probe_output()` to keep the freshest segment across duplicate/aliased station rows and mark a long-running worker (`uptime > 120s`) with no `.m4a` file as `stalled`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/sync_jobs/test_service.py`, restart `taranga.service`, and click **↻ Refresh** in **Sync → Live OCI Capture (Shravana)** to confirm `12/12 capturing` with today's `DDMMYY` segments.

## Search View Spoken Transcript Cards Have Blank Date/Time, Duplicate Hits, and Highlight Every Card on the Same Station

- **Symptoms:** In Search → Spoken Transcripts, every card's top-left date/time badge is blank, clicking one card highlights and opens `<InlineTilePlayer />` on every card for the same station simultaneously, playback starts at the top of the hour (`09:00:00`) instead of the program time (`09:05:00`), and the same broadcast appears twice (per-bulletin + combined file).
- **Root Cause:**
  1. `GET /api/schedules/transcript-search` returns `date`, `time`, `program_kn`, and `program_en`, whereas `SearchPanel.tsx` read `hit.schedule_date` and `hit.slot_time` (both `undefined`), leaving the badge blank, causing `isCurrent` (`playerDate === undefined && playerTime === ""`) to match every hit on that station, and skipping `computeProgramStartSeekSeconds()`.
  2. `SchedulesService.search_transcripts()` returned both per-bulletin (`DDMMYY_HHMM_...`) and combined (`DDMMYY_combined_...`) transcript hits for the same `(station_id, date, time, lang)`.
- **Fix ([`frontend/src/core/types.ts`](frontend/src/core/types.ts), [`frontend/src/modules/search/SearchPanel.tsx`](frontend/src/modules/search/SearchPanel.tsx), [`app/modules/schedules/service.py`](app/modules/schedules/service.py)):**
  - Aligned `TranscriptSearchHit` and `SearchPanel.tsx` with `date`/`time`/`program_kn`/`program_en`, rendering the localized date/time pill, program heading, and open-in-schedule button while scoping `isCurrent` strictly to the clicked `(station_id, date, time)`.
  - Deduplicated transcript hits by `(station_id, date, resolved_time, lang)` in `SchedulesService.search_transcripts()`, preferring `*_combined_*` files.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/schedules/test_service.py`, `npm --prefix frontend test -- --run`, and `npm --prefix frontend run build`, restart `taranga.service`, and search `"lung cancer"` in Search View to confirm unique cards with dates/times, single-card playback state, and `09:05:00` start seek.

## Schedule Card Heading Disagrees With Its Transcript Subheading (e.g., `Folk Songs` Over a Health Program)

- **Symptoms:** On dates where a station aired a different show in a regular time slot (or where an older transcript shifted morning slots `+12h`), a card shows the YAML regular title as its heading (e.g., `ಜಾನಪದ ಸಂಗೀತ` / `Folk Songs` at `12:45`, `ಕನ್ನಡ ಚಿತ್ರಗೀತೆಗಳು` at `20:15`, `ಹಿಂದಿ ಚಿತ್ರಗೀತೆಗಳು` at `20:30`) while the subheading describes a completely different known program (`ನಮ್ಮ ಆರೋಗ್ಯ`, `ಯುವವಾಣಿ`, `ಆಯುಷ್ವಾಣಿ`).
- **Root Cause:** `apply_configured_regular_programs()` (`app/modules/pipeline/extractor/regular_slots.py`) unconditionally forced the slot's configured YAML entry as the heading without checking whether the transcript explicitly named a different known program from `config/regular_programs/<station_id>.yaml`.
- **Fix ([`app/modules/pipeline/extractor/regular_slots.py`](app/modules/pipeline/extractor/regular_slots.py), [`config/regular_programs/AIR_Mysuru.yaml`](config/regular_programs/AIR_Mysuru.yaml)):**
  - Added `_resolve_effective_program()` to inspect each transcribed slot's transcript text (`subheading` or raw `program` text), keeping the slot's configured YAML entry when the transcript matches it or is generic/additive, and falling back to the matching known program from the station's YAML catalog when the transcript explicitly names a different known show.
  - Added `cleanup_kn_prefixes: ["ನಮ್ಮ ಆರೋಗ್ಯ"]` on `ನಾರಾಯಣ ಆಸ್ಪತ್ರೆ ಪ್ರಾಯೋಜಿತ ಆರೋಗ್ಯ ಕಾರ್ಯಕ್ರಮ` in `config/regular_programs/AIR_Mysuru.yaml`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_extract_stage.py tests/modules/schedules tests/cli/test_cli.py`, restart `taranga.service`, and confirm `GET /data/AIR_Mysuru.json` resolves `12:45`, `20:15`, `20:30`, and `23:00` headings to match their transcripts.

## Opening a Shared Deep Link (`?station=...&date=...&time=...`) Does Not Scroll to or Auto-Play the Program

- **Symptoms:** Clicking a shared link such as `https://taranga.siritech.cc/?station=AIR_Mysuru&date=2026-12-28&time=12%3A45` loads the station and date, strips `time` from the URL, stays at the top of the schedule, and does not start playing the linked program.
- **Root Cause:**
  1. `App.tsx` parsed `deep.time` via `parseDeepLinkParams()` but only forwarded `{ station, date }` to `initStationsAndCatalog()`, never looking up the target slot or calling `playArchive()`, and `syncBrowserDeepLink()` immediately overwrote the URL without `time`.
  2. `SchedulesPanel.tsx` only auto-scrolled to today's live slot (`activeDate === todayIst`) and had no focus ref for a deep-linked `time`.
  3. `playArchive()` in `playerStore.ts` swallowed browser autoplay rejections (`NotAllowedError`) silently without exposing a one-tap resume prompt.
- **Fix ([`frontend/src/modules/schedules/schedulesStore.ts`](frontend/src/modules/schedules/schedulesStore.ts), [`frontend/src/modules/schedules/SchedulesPanel.tsx`](frontend/src/modules/schedules/SchedulesPanel.tsx), [`frontend/src/modules/player/playerStore.ts`](frontend/src/modules/player/playerStore.ts), [`frontend/src/App.tsx`](frontend/src/App.tsx)):**
  - Added `focusedSlotTime`, `normalizeSlotTime()`, and shared `resolveSlotTitles()` in `schedulesStore.ts`.
  - Updated `App.tsx` startup to pass `deep.time`, auto-play the matched recorded slot (preserving mid-hour `computeProgramStartSeekSeconds()` offset), keep `time` synced in the address bar, and show a one-tap **Play now** banner if the browser blocks unmuted autoplay.
  - Updated `SchedulesPanel.tsx` to prioritize `scrollIntoView({ behavior: "smooth", block: "center" })` for `focusedSlotTime`.
- **Prevention / Verification:** Run `npm --prefix frontend test -- --run` and `npm --prefix frontend run build`, then open `/?station=AIR_Mysuru&date=2026-12-28&time=12%3A45` and confirm it scrolls directly to `12:45`, retains `time=12%3A45` in the URL, and starts playback (or shows the one-tap **Play now** banner if blocked by browser autoplay policy).

## Transcript Combine Misses Cross-Day Bulletins, Shifts Morning Slots +12h, or Leaks News / Stubs

- **Symptoms:**
  1. Combined daily transcripts (`<DDMMYY>_combined_kannada.txt`) miss slots from the previous evening's `18:00`/`23:00` next-day bulletin (e.g., `AIR_Mysuru` `291226` had `0` `|| ALT:` lines despite `281226_1800` containing Dec 29's full schedule), and evening bulletins are skipped once morning `06:00` writes `_combined_clean_kannada.txt`.
  2. Morning slots (`07:50`–`11:30`) shift +12h into night (`19:50`–`23:30`) in `AIR_Mysuru` and `AIR_Dharwad`; shared-title multi-time chains produce 1-word stubs (`0745 ಮಧ್ಯಾಹ್ನ.`, `1945 ಹಾಗೂ.`); inline `ಮರುಪ್ರಸಾರ 1810` steals the next show's text; clock-seconds IDs (`0635 ಸೆಕೆಂಡುಗಳು`) and English/Sanskrit news leak into slots.
  3. Stage 2/3 LLMs drop or mutate `HHMM` timestamps, omit spaces (`0610ಗೀತಾರಾಧನ`), leave bare `||`, emit Kanglish in English output (`AIR_Mangaluru` `281226`), or re-normalize evening times to morning (`18:50 → 06:00`).
  4. `time_parser.py` leaves orphan `ಗೆ` (`2200 ಗಂಟೆಗೆ` → `ಗೆ ...`) and drops English titles when the timestamp is at the end (`... at 2035.`).
- **Root Cause:**
  1. `pack_batch_bundle()` (`app/modules/pipeline/colab/batcher.py`) only packed `*.txt` for `batch.day_keys`, omitting `(D-1)` raw transcripts for `includes_next_day: true` stations; `_has_combined_transcript()` (`app/modules/pipeline/service.py`) checked only `<DDMMYY>_combined_clean_kannada.txt` instead of per-bulletin raw transcripts; `sync_transcripts()` (`app/modules/pipeline/repository.py`) omitted `.combined_manifest.json`.
  2. `load_station_config()` (`colab/daily_merged_pipeline.py`) rejected `"HH:MM-HH:MM"` time ranges from `config/regular_programs/*.yaml`, silently dropping all recurring station slots and `cleanup_kn_prefixes`.
  3. `normalize_kannada_times_to_24h()` allowed adjacent afternoon film-song mentions (`07:45 ಮಧ್ಯಾಹ್ನ 14:40`) to advance `last_main_minutes` into PM, parsed `ಸೆಕೆಂಡುಗಳು` clock IDs as schedule slots, and lacked `regular_programs` AM/PM anchoring; `extract_dated_slots_from_raw()` prepended wrapped `leading` text to the next slot (or dropped `> 90` chars), split inline `ಮರುಪ್ರಸಾರ` mentions as standalone slots, and missed same-line closing/news cues.
  4. Stage 2/3 lacked deterministic `HHMM ` preservation, Kanglish retry detection, and title verification in `split_static_slot_lines()`, and ran a redundant second `normalize_kannada_times_to_24h()` pass on `_combined_kannada.txt` with `bulletin_info=None`.
  5. `_LEADING_CONNECTOR_RE` (`app/modules/pipeline/extractor/time_parser.py`) used `\b` after Kannada words (which fails on combining vowel signs like `ೆ` in `ಗಂಟೆಗೆ`) and ignored text before a single post-title timestamp.
- **Fix ([`config/transcript_rules.yaml`](config/transcript_rules.yaml), [`app/modules/pipeline/colab/batcher.py`](app/modules/pipeline/colab/batcher.py), [`app/modules/pipeline/service.py`](app/modules/pipeline/service.py), [`app/modules/pipeline/repository.py`](app/modules/pipeline/repository.py), [`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py), [`app/modules/pipeline/extractor/time_parser.py`](app/modules/pipeline/extractor/time_parser.py)):**
  - Packed `(D-1)` raw transcripts for `includes_next_day: true` stations + `transcript_rules.yaml` in `batcher.py`, checked per-bulletin raw transcripts in `service.py`, and synced `.combined_manifest.json` in `repository.py`.
  - Fixed `load_station_config()` to parse `"HH:MM-HH:MM"` ranges, `cleanup_kn_prefixes`, and `paired_times`, and loaded externalized ASR time/cue variants from `config/transcript_rules.yaml`.
  - Hardened Stage 1.5 with `day_slots` AM/PM anchoring, adjacent multi-time drift protection, `ಸೆಕೆಂಡುಗಳು`/closing/news truncation, `\ufffd` scrubbing, previous-slot `leading` attachment, post-title canonicalization, rebroadcast title copying, and YAML-weighted candidate scoring.
  - Added `_enforce_line_hhmm()`, `is_kanglish_line()`, bare-`||` stripping, title-verified `split_static_slot_lines()`, and skipped redundant post-Stage-3 time normalization on combined files.
  - Replaced `\b` with `(?=\s|$|[,.:;–—-])` in `time_parser.py`, added post-title `<Title> at HHMM.` fallback, and filtered bare period/conjunction stubs.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_transcript_combine_golden.py tests/modules/pipeline/ tests/modules/schedules/ tests/test_documentation.py`.

## Admin Tools → Schedule Transcripts Modal Appears Blank / Not Loaded

- **Symptoms:** Opening **Admin Tools → Schedule Transcripts** shows an empty dropdown and empty transcript text area with no error message, even when signed in as admin and transcripts exist on disk.
- **Root Cause:** `GET /api/schedule-transcripts` returns `TranscriptBulletinResponse` objects shaped `{ station_id, date, name, variants: { clean_kn, en, raw_kn } }`, but `TranscriptsDialog` (`frontend/src/modules/schedules/ScheduleModals.tsx`) read `t.source` (which does not exist), producing empty strings, and checked `list.length` before `.filter(Boolean)` so the empty-state message was also suppressed.
- **Fix ([`frontend/src/modules/schedules/ScheduleModals.tsx`](frontend/src/modules/schedules/ScheduleModals.tsx)):** Parsed `variants` from `TranscriptBulletinResponse`, populated the bulletin `<select>` with `date · name`, added a variant `<select>` (`Clean Kannada`, `English`, `Raw Kannada`), and fetched the selected variant filename via `GET /api/schedule-transcript`.
- **Prevention / Verification:** Run `npm --prefix frontend test -- --run` and `npm --prefix frontend run build`, then open **Admin Tools → Schedule Transcripts** while signed in as admin and verify bulletins and variants load cleanly.

## Clicking Mid-Hour Programs (e.g., `12:05`, `12:35`) Starts at `00:00` Instead of Seeking

- **Symptoms:** Clicking a program tile starting mid-hour (such as `12:05` or `12:35` inside an hourly `1200_DDMMYY_60m.m4a` recording) starts audio playback at `00:00` (`12:00`) instead of seeking to `05:00` or `35:00`.
- **Root Cause:**
  1. `playArchive()` (`frontend/src/modules/player/playerStore.ts`) did not compute a default start offset from the difference between the slot's `HH:MM` start time and the recording chunk's `HHMM_DDMMYY...` start time.
  2. `playArchive()` set `archive.currentTime = req.seekSeconds` synchronously right after assigning `archive.src = url` (while `readyState === 0`), which browsers ignore or reset to `0` once metadata loads.
- **Fix ([`frontend/src/modules/player/playerStore.ts`](frontend/src/modules/player/playerStore.ts), [`frontend/src/modules/schedules/SchedulesPanel.tsx`](frontend/src/modules/schedules/SchedulesPanel.tsx)):**
  - Added `computeProgramStartSeekSeconds(slotTime, recordingPath)` and applied it automatically in `playArchive()` when `seekSeconds` is omitted on clip index `0` (covering Schedule, Regular Programs, Search, Tags, and Favorites).
  - Deferred `archive.currentTime` assignment via a `loadedmetadata` listener with `pendingArchiveSeekSeconds` (and immediate seek when re-using the same already-loaded `src` across adjacent slots like `12:05` → `12:35`), while guarding `timeupdate` from resetting `currentTime` to `0` before the seek completes.
  - Updated `SchedulesPanel.tsx` resume threshold to `histEntry.currentTime > defaultStartOffset + 10` so stale pre-fix history entries don't override the natural program start offset.
- **Prevention / Verification:** Run `npm --prefix frontend test -- --run` and `npm --prefix frontend run build`, then click a `12:05` and `12:35` tile in the Web UI and verify the player seeks directly to `05:00` and `35:00`.

## Adding a Regular Program Drops or Hides Schedule Subheadings

- **Symptoms:** Adding a show to `config/regular_programs/<station_id>.yaml` replaces or clips the schedule card text without displaying the transcript details in the card subheading, or duplicates the program name at the start of the subheading.
- **Root Cause:**
  1. `apply_configured_regular_programs()` (`app/modules/pipeline/extractor/regular_slots.py`) and `normalize_schedule_payload()` (`app/modules/schedules/title_normalizer.py`) stored `"heading\nsubheading"` only inside `slot["program"][lang]` without populating structured `slot["heading"]` and `slot["subheading"]` fields. `SchedulesPanel.tsx` reads `slot.subheading` exclusively for card subheadings, leaving them blank while jamming the entire string into `<h3>`.
  2. `_merge_regular_title_and_transcript()` checked `cleaned_tail != tail.strip()`, which evaluated `False` whenever `tail` began with whitespace, failing to strip space-separated duplicate prefixes.
  3. `app/cli/modules/schedules/view.py` printed raw embedded newlines instead of `heading — subheading`.
- **Fix ([`app/modules/pipeline/extractor/regular_slots.py`](app/modules/pipeline/extractor/regular_slots.py), [`app/modules/schedules/title_normalizer.py`](app/modules/schedules/title_normalizer.py), [`frontend/src/modules/schedules/SchedulesPanel.tsx`](frontend/src/modules/schedules/SchedulesPanel.tsx), [`app/cli/modules/schedules/view.py`](app/cli/modules/schedules/view.py)):**
  - Fixed `_merge_regular_title_and_transcript()` to use `_LEADING_SEP_RE.match(tail)` and return `(heading, subheading)`, preserving any existing `slot["subheading"]` and populating structured `slot["heading"]` and `slot["subheading"]`.
  - Updated `normalize_schedule_payload()` to normalize and split inline `\n` `program[lang]` values into `slot["heading"]` and `slot["subheading"]`.
  - Added a defensive `\n` split fallback in `SchedulesPanel.tsx` and formatted `heading — subheading` in CLI `render_schedule()`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_extract_stage.py tests/modules/schedules tests/modules/regular_programs tests/cli/test_cli.py`, `npm --prefix frontend test -- --run`, and `npm --prefix frontend run build`, restart `taranga.service`, and confirm `GET /data/AIR_Dharwad.json` exposes clean `heading` and `subheading` fields on regular slots with transcripts.

## Kannada UI Displays English Fallback Labels (e.g., `"44 episodes"` Instead of `"44 ಕಂತುಗಳು"`)

- **Symptoms:** Even when the Web UI is in Kannada mode, chrome labels such as `episodes`, `Regular Programs`, `Search`, and `Favorites` render in English.
- **Root Cause:** `GET /api/program-catalog` returns `ui_strings` keyed by language (`{ kn: { episodes_label: "ಕಂತುಗಳು" }, en: { episodes_label: "Episodes" } }`), whereas `translateUi()` in `frontend/src/core/uiHelpers.ts` only looked up `uiStrings[key][lang]` and fell back to the hardcoded English fallback string.
- **Fix ([`frontend/src/core/uiHelpers.ts`](frontend/src/core/uiHelpers.ts), [`frontend/src/core/types.ts`](frontend/src/core/types.ts), [`frontend/src/modules/schedules/schedulesStore.ts`](frontend/src/modules/schedules/schedulesStore.ts)):** Updated `translateUi()` to resolve language-keyed `{ kn: { key }, en: { key } }` buckets first while keeping fallback support for key-first `{ key: { kn, en } }` objects.
- **Prevention / Verification:** Run `npm --prefix frontend test -- --run` and `npm --prefix frontend run build`, then switch to Kannada in the Web UI and confirm localized labels from `config/ui_strings.yaml` (`ಕಂತುಗಳು`, `ನಿಯಮಿತ ಕಾರ್ಯಕ್ರಮಗಳು`, `ಪ್ರತಿದಿನ`) render properly.

## Regular Program Cards Missing Days / Weekdays in the Program List

- **Symptoms:** Opening **Regular Programs** for a station (e.g., `Regular Programs · ಮೈಸೂರು`) shows program times and episode counts without displaying days/weekdays (or shows stale pre-update cards in an installed PWA).
- **Root Cause:**
  1. `RegularProgramsService` previously returned `weekdays: []` for both YAML daily shows and auto-detected recurring clusters, so only the small subset of YAML weekly shows displayed a weekday label (12 of 144 in `AIR_Mysuru`).
  2. `RegularProgramsPanel.tsx` omitted a `Daily` / `ಪ್ರತಿದಿನ` label for daily YAML shows and formatted weekdays in English only, while `app/cli/modules/regular_programs/view.py` and `RegularProgramItemResponse` omitted `weekdays`.
  3. `frontend/src/sw.ts` called `precacheAndRoute()` before registering the custom network-first `fetch` listener, allowing stale precached `index.html` shells to persist across frontend rebuilds.
- **Fix ([`app/modules/regular_programs/service.py`](app/modules/regular_programs/service.py), [`app/modules/regular_programs/schemas.py`](app/modules/regular_programs/schemas.py), [`app/cli/modules/regular_programs/view.py`](app/cli/modules/regular_programs/view.py), [`frontend/src/core/dateFormat.ts`](frontend/src/core/dateFormat.ts), [`frontend/src/modules/regular_programs/RegularProgramsPanel.tsx`](frontend/src/modules/regular_programs/RegularProgramsPanel.tsx), [`frontend/src/sw.ts`](frontend/src/sw.ts), [`config/ui_strings.yaml`](config/ui_strings.yaml)):**
  - Derived canonical Monday–Sunday observed `weekdays` for auto-detected clusters from their airing dates and exposed `weekdays`, `recorded_dates`, and `recorded_days_count` on `RegularProgramItemResponse`.
  - Added localized `formatWeekdaySchedule()` showing `Daily` / `ಪ್ರತಿದಿನ` for daily YAML shows (or 7-day schedules) and localized weekdays for weekly/multi-day shows in both Web UI and CLI.
  - Registered the network-first navigation/assets `fetch` handler before `precacheAndRoute()` in `frontend/src/sw.ts`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/regular_programs/test_service.py tests/cli/test_cli.py`, `npm --prefix frontend test`, and `npm --prefix frontend run build`, restart `taranga.service`, and confirm `GET /api/regular-programs?station_id=AIR_Mysuru` and the Web UI show `Daily` and weekday schedules across all recurring programs.

## Regular Programs Includes Entries Named “and” or “and again”

- **Cause:** Automatic regular-program detection can group short transcript fragments such as “and” and “and again” as recurring shows.
- **Fix:** Station owners configure `exclude_auto_detected_titles` in `config/regular_programs/<station_id>.yaml`. The regular-program service applies those exclusions only to auto-detected groups. Scheduled YAML programs and their episode data are unaffected.
- **Verification:** Run `.venv/bin/pytest -q tests/modules/regular_programs/test_service.py` and inspect `GET /api/regular-programs?station_id=AIR_Mysuru` for connector-only groups.

## What's On Now Across Stations Shows Times Without Program Titles

- **Cause:** The React cards looked for nested title fields, but the On Now response carries flat `kn`, `en`, and `rom` titles. The response also lacked a dedicated subheading field.
- **Fix:** The cards read the localized API titles directly. The schedules service exposes subheadings for both current and upcoming slots, including detail stored after a newline in schedule titles. The CLI displays the same data.
- **Verification:** Run `npm --prefix frontend test` and `.venv/bin/pytest -q tests/modules/schedules/test_service.py tests/cli/test_cli.py`. For a live check, open **On Now** during a scheduled program with a subheading and compare the card with the station schedule.

## FastAPI TestClient Hangs on the First Request in a Restricted Sandbox

- **Symptoms:** `.venv/bin/pytest -vv` stops at the first CLI integration test. A request to a minimal FastAPI app through `TestClient` also hangs.
- **Cause:** `TestClient` uses an AnyIO blocking portal to schedule work on an asyncio event loop in another thread. Asyncio wakes that loop by writing to a local socketpair. In the restricted sandbox, the socket write raises `PermissionError: [Errno 1] Operation not permitted`. Asyncio catches the write error, so the portal can continue waiting for a callback that never runs.
- **Diagnosis:** Run `.venv/bin/python -c 'import socket; a, b = socket.socketpair(); a.sendall(b"x"); assert b.recv(1) == b"x"'` in the same environment as pytest. The command should complete immediately when local socketpair I/O is permitted.
- **Fix and verification:** Run `.venv/bin/pytest -q` in an environment that permits local socketpair I/O. With that permission, all 117 tests passed, including the API and HTTP-only CLI integration tests.

## Switching Stations Throws `ApiError: Schedule data file not found.` (404) or Overwrites Empty State with `"No programs found."`

- **Symptoms:** Clicking a station without schedule data (missing `web/data/<station_id>.json` or empty `days: {}` like `FM_Amrutvarshini`) either threw an uncaught `404` error or briefly showed `"No recorded schedules available…"` before a subsequent `renderCurrentView()` overwrote it with hardcoded English `"No programs found."`.
- **Root Cause:** Stations defined in `config/stations.yaml` (such as live-only channels or stations with `files_processed: 0` / `days: {}`) have no schedule days. Previously, `SchedulesController` did not track the empty-state reason (`_emptyStatusKey`), so any background `renderCurrentView()` call when `activeDate` was `null` fell through to `renderScheduleCarousel([], { emptyMessage: "No programs found." })`, and empty-state strings were hardcoded in English.
- **Fix (`static/js/modules/schedules/schedulesController.js`, [`config/ui_strings.yaml`](config/ui_strings.yaml)):** `ensureStationLoaded()` returns `{ days: {}, _missing: true }` on `404`; `_applyStationSchedule()` treats both `_missing` and empty `days: {}` as `no_schedule_available` and tracks `_emptyStatusKey` (`live_no_schedule`, `no_schedule_available`, `no_recorded_schedules`) so `renderCurrentView()` and `setLanguage()` re-render the localized message from `config/ui_strings.yaml` instead of overwriting it.
- **Prevention / Verification:** Switch to a live-only/empty station (e.g., `FM_Amrutvarshini`) in both Kannada and English and confirm the localized `"No schedule available at this point"` / `"ಈ ಸಮಯದಲ್ಲಿ ಕಾರ್ಯಕ್ರಮ ಪಟ್ಟಿ ಲಭ್ಯವಿಲ್ಲ"` message persists across background refreshes and language toggles.

## Cannot Access Taranga via LAN IP (`http://<LAN-IP>:8069`)

- **Symptoms:** Opening `http://<LAN-IP>:8069` from another device fails or refuses connection even when `http://127.0.0.1:8069` works locally.
- **Root Cause:** `python -m app.cli serve` previously hardcoded `--host 127.0.0.1` instead of reading `server.host` from `config/app.yaml` (`0.0.0.0`), so uvicorn only bound to the loopback interface. A host firewall (`ufw`) blocking TCP `8069` can also drop LAN traffic.
- **Fix ([`app/cli/main.py`](app/cli/main.py), [`config/app.yaml`](config/app.yaml)):** Set `server.host: 0.0.0.0` and `server.port: 8069` in `config/app.yaml` and updated `serve` in `app/cli/main.py` to resolve `--host` / `--port` via `AppConfig.from_env()`.
- **Prevention / Verification:** Restart `python -m app.cli serve` and confirm uvicorn prints `Uvicorn running on http://0.0.0.0:8069`. If LAN devices still time out, check `sudo ufw status` and allow port `8069/tcp`.

## Clicking `🔒 Admin` Does Nothing (Login Prompt Not Shown)

- **Symptoms:** Clicking the `🔒 Admin` button in the header does nothing and no sign-in dialog opens.
- **Root Cause:** The server was started without `TARANGA_ADMIN_PASSWORD` in its environment, so `GET /api/admin/session` returned `{"configured": false, "authenticated": false}`. Previously, `AuthView.renderSessionStatus()` silently set `authButton.disabled = true` with no feedback.
- **Fix (`static/js/modules/auth/authView.js`, `static/js/app.js`):** Kept `#auth-btn` clickable with a descriptive tooltip and updated the click handler to open `#auth-dialog` showing a clear configuration notice (*"Set `TARANGA_ADMIN_PASSWORD` in the environment and restart"*) while disabling only the password input and submit button. Per `AGENTS.md` §6, credentials are never stored inside the project directory.
- **Prevention / Verification:** Start `python -m app.cli serve` with `TARANGA_ADMIN_PASSWORD` exported in the environment (or via an external host-level `EnvironmentFile` outside the repo) and confirm `GET /api/admin/session` returns `{"configured": true, "authenticated": false}`.

## Mobile Stuck on `"Loading stations…"` with Empty Live/Player Bars Visible

- **Symptoms:** Opening Taranga on a mobile browser (especially after frontend JS updates) stays stuck on `"Loading stations…"` in the default light theme, while the teal `#live-player` (`Stop`) bar and bottom `#player-bar` (`0:00`) are visible despite having the HTML `hidden` attribute.
- **Root Cause:**
  1. An ES module link/export mismatch (e.g., stale cached `.js` modules when `/static` lacked `Cache-Control: no-cache`, or importing a non-existent named export like `apiRequest` instead of `apiClient` from `static/js/core/apiClient.js`) throws a `SyntaxError` before `bootstrap()` executes, leaving `#schedule-body` at `"Loading stations…"`.
  2. Explicit CSS `display: flex` (`.live-panel`) and `display: grid` (`.player-bar`) in `static/css/base.css` overrode the browser's default `[hidden] { display: none; }` rule.
- **Fix ([`app/main.py`](app/main.py), `static/css/base.css`, `static/js/app.js`, `static/js/modules/auth/authController.js`, `static/js/modules/sync_jobs/syncJobsApi.js`):**
  - Replaced `/static` mount with `RevalidatingStaticFiles` setting `Cache-Control: no-cache` on `.js`, `.css`, and `.webmanifest` assets so browsers always revalidate via ETag.
  - Added `[hidden] { display: none !important; }` in `static/css/base.css`.
  - Switched initial boot to `Promise.allSettled([authController.init(), settingsController.init()])`, rendered fatal bootstrap errors visibly in `#schedule-body`, and guarded storage/crypto access in `authController.js`.
  - Fixed `syncJobsApi.js` to import `{ apiClient }` from `../../core/apiClient.js`.
- **Prevention / Verification:** Verify every ES module named `import { ... } from "..."` under `static/js/` matches an actual export in the target file, confirm `Cache-Control: no-cache` on `/static/js/` assets, and hard-refresh once on mobile.

## Bootstrap Error: `Cannot read properties of undefined (reading 'snapshot')`

- **Symptoms:** Loading the Web UI shows `"Unable to initialize Taranga (Cannot read properties of undefined (reading 'snapshot')). Please refresh."` in `#schedule-body`.
- **Root Cause:** `createSleepTimer()` in `static/js/modules/player/playerSync.js` invokes `onRender()` synchronously before returning. When `PlayerController`'s `onRender` callback called `this.getPlaybackSnapshot()`, `this.sleepTimer` had not yet been assigned on `this`, throwing a `TypeError` on `this.sleepTimer.snapshot()`.
- **Fix (`static/js/modules/player/playerController.js`):** Guarded `this.sleepTimer?.snapshot?.()` inside `getPlaybackSnapshot()` and skipped emitting `onPlaybackProgress` inside `onRender` / `onChange` until `this.sleepTimer` is initialized.
- **Prevention / Verification:** Refresh the Web UI and verify `#schedule-body` loads stations and schedules cleanly with zero uncaught errors in DevTools Console.

## Top-Right App-Bar Play Icon Does Not Switch to Animated Equalizer SVG

- **Symptoms:** Clicking Play starts audio, but `#header-playback-toggle` in the top-right corner keeps showing the static Play triangle instead of the animated equalizer SVG.
- **Root Cause:** `SVGElement` does not reflect the `.hidden` JavaScript property to the HTML `hidden` attribute (unlike `HTMLElement`), so `svgEl.hidden = false` never removed `hidden` from `<svg class="icon-playing-eq" hidden>`.
- **Fix (`static/js/modules/player/playerView.js`):** Switched to `toggleAttribute("hidden", ...)` on both `.icon-play` and `.icon-playing-eq` SVGs.
- **Prevention / Verification:** Always use `toggleAttribute("hidden", bool)` (never `.hidden = bool`) when showing/hiding `<svg>` elements.

## Top-Left Station Picker Reverts to `"Stations"` on Reload

- **Symptoms:** After reloading the page, the top-left station button shows `"Stations"` / `"ನಿಲ್ದಾಣಗಳು"` instead of the active station name, and the previously chosen station is not retained across reloads.
- **Root Cause:** `#city-picker-label` (and `#date-picker-label` / `#header-playback-toggle .header-btn-label`) carried `data-i18n` attributes, so `applyUiStrings()` ran after `schedulesController.init()` and overwrote the dynamic station/date text. Additionally, `SchedulesController` did not persist the last selected `station_id` in `localStorage`.
- **Fix (`templates/base.html`, `static/js/modules/schedules/schedulesController.js`):** Removed `data-i18n` from dynamic state-driven labels and persisted `activeStationId` under `taranga_active_station_v1` in `localStorage`, restoring it on `init()`.
- **Prevention / Verification:** Only place `data-i18n` on static UI chrome labels, never on elements whose `textContent` is dynamically driven by controller state. Reload after selecting any station and confirm the top-left button retains its icon and localized name.

## Empty Translucent Squares Appear in the Bottom-Right of Program Cards

- **Symptoms:** Cards in the **Regular Programs**, **Favorites**, and **Tags** tabs show a solid semi-transparent square in the bottom-right corner instead of a topic icon (even for music or devotional shows).
- **Root Cause:** `.live-carousel-card::after` in `static/css/carousel.css` unconditionally rendered a `3.6rem × 3.6rem` colored box masked by `var(--topic-icon)`. Only `SchedulesView` set `--topic-icon` / `data-topic`, so any card rendered by `RegularProgramsView`, `FavoritesView`, or `TagsView` had no mask applied and displayed an unmasked square. Additionally, `SchedulesController` only matched keywords against the active UI language's displayed heading instead of all multilingual fields (`kn`, `en`, `rom`), and `config/carousel_topics.yaml` lacked several common Kannada/English keywords and topic categories.
- **Fix (`static/js/core/carouselTopics.js`, [`config/carousel_topics.yaml`](config/carousel_topics.yaml), `static/css/carousel.css`, `static/js/app.js`):**
  - Extracted shared `resolveCarouselTopic()` (matching across all `kn`/`en`/`rom`/tag fields) and `applyCardTopic()` into `static/js/core/carouselTopics.js`, and wired `getCarouselTopics` into `RegularProgramsController`, `FavoritesController`, and `TagsController` (plus their views).
  - Added 5 new topic SVG icons (`sports.svg`, `nature.svg`, `tech.svg`, `culture.svg`, `talk.svg`) and expanded Kannada/English keywords in `config/carousel_topics.yaml`.
  - Scoped `.live-carousel-card::after` to `.live-carousel-card[data-topic]::after` so cards without a resolved topic never render an unmasked square.
- **Prevention / Verification:** Refresh the browser and inspect cards across **Schedule**, **Regular Programs** (both show groups and drilled-down episodes), **Favorites**, and **Tags**; every card should show a crisp topic SVG watermark (or `radio.svg` fallback) with zero empty squares.

## Time Selector Dropdown Does Nothing or Ignores First Time Slot

- **Symptoms:** Selecting the first time slot (e.g., `06:00`) in the toolbar time dropdown did nothing, picking a time while on **Favorites** / **Regulars** / **Tags** stayed on that panel instead of showing filtered schedule cards, and switching back to a date left the time selector displaying stale state.
- **Root Cause:** `_applyStationSchedule()` pre-selected `times[0]` inside `<select id="time-select">` while the view remained in `"date"` mode, so picking that option fired no `change` event. Additionally, `#time-select` and `#time-range-apply` handlers never called `onNavigateToSchedule?.()`, and `setDateView()` did not clear `activeTime`/`timeRange`.
- **Fix (`templates/base.html`, `static/js/modules/schedules/schedulesView.js`, `static/js/modules/schedules/schedulesController.js`, `static/js/app.js`, [`config/ui_strings.yaml`](config/ui_strings.yaml)):** Replaced `<select id="time-select">` with an animated `#time-picker-dialog` triggered by `#time-picker-btn` (matching `#date-picker-dialog`), featuring an **All times** reset pill, quick period presets (Morning/Afternoon/Evening/Night), a tappable time-slot grid, and inline custom range controls. Every action explicitly invokes `onNavigateToSchedule?.()`, clears/updates trigger state, and validates custom ranges with localized feedback.
- **Prevention / Verification:** Open `#time-picker-dialog` from any tab (including Favorites/Regulars/Tags), tap `06:00`, a period preset, a custom range, and **All times**, and confirm `#schedule-body` updates immediately and `#time-picker-label` reflects the active filter in both Kannada and English.

## Sync `pull_transcripts` Fails With `rsync: change_dir ".../transcripts/<station>" failed (exit 23)`

- **Symptoms:** Running `app.pipeline sync --stages pull,pull_transcripts,extract` fails during `pull_transcripts` with `exit 23: No such file or directory` for a station (e.g., `AIR_Bijapur`, `AIR_Hospet`, or `FM_Amrutvarshini`), aborting `extract`.
- **Root Cause:** `RsyncSshTransfer.sync_transcripts()` previously ran one `rsync` command per station directly against `<remote_transcripts_dir>/<station>/`, so any station without a transcript directory on OCI yet (including bulletin-less stations) caused rsync to abort with exit code 23.
- **Fix ([`app/modules/pipeline/repository.py`](app/modules/pipeline/repository.py)):** Replaced the per-station rsync loop with a single `rsync` rooted at `<remote_transcripts_dir>/` using `--prune-empty-dirs` and `--include=<station>/` + `--include=<station>/*.txt` + `--exclude=*` filter rules. Missing station subdirectories are skipped cleanly in one SSH pass, while missing `<remote_transcripts_dir>` or SSH errors still raise `ServiceUnavailableError`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_pipeline.py` and test `python -m app.pipeline sync --stages pull_transcripts --date-mode today` against OCI.

## Sync `pull` Silently Reports `0 files` (and `prep` Prepares `0 WAV(s)`)

- **Symptoms:** Running `app.pipeline sync --stages pull,prep,colab,extract --apply` (from Web UI or CLI) exits `0` with `pull complete: 0 files (0 overlapping bulletin windows)` and `prep complete: 0 WAV(s) prepared` even when completed day folders exist on `colorcode-vm`.
- **Root Cause:** `remote_pull.remote_archive_dir` in `config/pipeline.yaml` pointed to `/home/ubuntu/fm_archive` instead of `/data/hdd/code/scraper/fm_archive` (where `opc` stores recordings on `colorcode-vm`), and `RsyncSshTransfer.list_remote_date_dirs()` ran `ls -1 <dir> 2>/dev/null || true`, silently swallowing the missing-directory error and returning an empty list.
- **Fix ([`config/pipeline.yaml`](config/pipeline.yaml), [`app/modules/pipeline/repository.py`](app/modules/pipeline/repository.py), [`app/modules/pipeline/models.py`](app/modules/pipeline/models.py)):** Updated `remote_archive_dir` to `/data/hdd/code/scraper/fm_archive` and changed `list_remote_date_dirs()` to verify `test -d <remote_archive_dir>` and raise `ServiceUnavailableError` with host/path/stderr details when the directory is missing or SSH fails.
- **Prevention / Verification:** Run `.venv/bin/python -m app.pipeline pull --date-mode all` (dry-run) and confirm it discovers remote day folders (e.g., `211226`) and eligible audio files, or fails loudly if `remote_pull.remote_archive_dir` is misconfigured.

## Sync Page Keeps Jumping / Shows Visual Artifacts When Cancelling or Viewing Finished Tasks

- **Symptoms:** Cancelling a sync job (or opening the Sync panel when the most recent job is `cancelled`, `succeeded`, or `failed`) causes the entire Sync page to jump and flicker continuously, repeatedly flashing `"Loading sync status & jobs…"` / `"Connecting to log stream…"` and overwriting the `"Cancelled Job #…"` banner.
- **Root Cause:** `SyncJobsController.open()` unconditionally opened an SSE stream (`_connectJobStream()`) for `selectedJobId` even when the job was already in a terminal state. The server's `/api/jobs/{id}/stream` endpoint immediately emitted `event: done`, whose handler unconditionally called `await this.open({ refreshUsage: true })`, wiping `bodyEl.innerHTML` and reconnecting SSE in an infinite loop. Additionally, `_cancelJob()` left the active `EventSource` open, allowing a late `done` event to race with cancellation.
- **Fix (`static/js/modules/sync_jobs/syncJobsController.js`, `static/js/modules/sync_jobs/syncJobsView.js`):**
  - Restricted SSE streaming (`_connectJobStream`) to active jobs (`running`/`queued`) and loaded terminal job logs once via `GET /api/jobs/{id}?include_log=true` (`_loadJobLog`).
  - Added a `_streamGen` generation guard and closed the active `EventSource` immediately inside `_cancelJob()`, refreshing dashboard metadata via `_refreshDashboard()` without reconnecting SSE or clearing the banner.
  - Added in-place `SyncJobsView.updateLiveJobStatus()` for live SSE `status` updates and accurate empty-log placeholders for terminal jobs.
- **Prevention / Verification:** Start a Sync job, click **✕ Cancel**, and confirm the page renders `"Cancelled Job #…"` cleanly with zero jumping, zero flickering, and zero repeated `/api/jobs/{id}/stream` requests in DevTools Network.

## All Schedule Programs Show `"Broadcast (HH:MM)"` / `"ಪ್ರಸಾರ (HH:MM)"` After Running `extract`

- **Symptoms:** After running `app.pipeline sync --stages extract --apply`, almost every slot across all stations and dates (including earlier dates that previously had real titles) shows `Broadcast (HH:MM)` / `ಪ್ರಸಾರ (HH:MM)`, and `prep` prepares excessive WAVs (e.g., 132 WAVs for one day).
- **Root Cause:**
  1. The initial `extract_stage.py` only matched lines starting with `HH:MM <title>` (`:` or `.`), whereas real Kannada/English/Romanized bulletin transcripts use 4-digit military timestamps (`0610`, `1830`) embedded at line start or mid-sentence. Because 0 slots matched, `extract --apply` fell back to generating `Broadcast (HH:MM)` placeholders for every audio chunk and overwrote all `web/data/*.json` files.
  2. `config/pipeline.yaml` used wide placeholder `bulletin_windows` (`05:50-07:15`, `17:50-18:45`) and a catch-all `default:` fallback instead of the exact 5-minute per-station bulletin times from legacy `schedule.yaml`, and did not filter transcripts by bulletin time or inject `expected_from_schedule` regular programs on untranscribed days.
- **Fix ([`config/pipeline.yaml`](config/pipeline.yaml), [`app/modules/pipeline/extractor/`](app/modules/pipeline/extractor/), [`app/modules/pipeline/extract_stage.py`](app/modules/pipeline/extract_stage.py), [`app/modules/pipeline/models.py`](app/modules/pipeline/models.py), [`app/modules/pipeline/repository.py`](app/modules/pipeline/repository.py), [`app/modules/pipeline/service.py`](app/modules/pipeline/service.py)):**
  - Replaced `bulletin_windows` in `config/pipeline.yaml` with the exact per-station 5-minute bulletin windows (plus `includes_next_day`, `tolerance_minutes: 20`, and `chunk_duration_min: 15`) and empty lists `[]` for bulletin-less stations (`AIR_Hospet`, `FM_Amrutvarshini`, `FM_Rainbow`).
  - Built the native modular extractor under `app/modules/pipeline/extractor/` (`time_parser.py`, `transcript_parser.py`, `archive_matcher.py`, `regular_slots.py`) to parse 4-digit/colon/AM-PM trilingual transcripts (`*_clean_kannada.txt`, `*_english.txt`, `*_romanized.txt`), enforce bulletin-only filtering, resolve `includes_next_day` bulletins (`18:00`/`23:00`), inject `expected_from_schedule` slots from `config/regular_programs/*.yaml`, and compute `archive_coverage`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q` (including `tests/modules/pipeline/test_extract_stage.py`) and `.venv/bin/python -m app.pipeline extract --apply`, then confirm all 6 transcribed stations (`AIR_Mysuru`, `AIR_Dharwad`, `AIR_Mangaluru`, `VB_Kannada`, `FM_Chitradurga`, `FM_Hassan`) report `0` `Broadcast (HH:MM)` placeholders across all dates.

## `prep` Prepares `0 WAV(s)` When Recordings Were Already Pulled Locally

- **Symptoms:** Running `app.pipeline sync --stages pull,prep,colab,extract --apply --date-mode last_days --last-days 2` reports `pull complete: 0 files`, `prep complete: 0 WAV(s) prepared`, and `colab stage status: no_pending_wavs` even though untranscribed recordings (e.g., Dec 21) exist locally in `fm_archive/`.
- **Root Cause:** When `"pull"` ran and returned an empty list `[]`, `run_prep()` saw `pulled_files is not None` and skipped `_discover_local_bulletin_files()`. In addition, `_discover_local_bulletin_files()` did not apply `date_mode`/`last_days`/`stations` or skip dates that already have `<DDMMYY>_combined_clean_kannada.txt`.
- **Fix ([`app/modules/pipeline/service.py`](app/modules/pipeline/service.py), [`app/pipeline/cli.py`](app/pipeline/cli.py), `static/js/modules/sync_jobs/syncJobsView.js`, `static/js/modules/sync_jobs/syncJobsController.js`):** Updated `run_prep()` to fall back to `_discover_local_bulletin_files()` when `pull` yields 0 bulletin-overlapping files (while preserving `--colab-only-on-bulletin-overlap` gating), filtered local discovery by `date_mode`/`dates`/`last_days`/`stations` and missing combined transcripts (overridable via `--force`), and added a **Force** checkbox (and 10-run job history cap) to the Sync Web UI.
- **Prevention / Verification:** Run `.venv/bin/python -m app.pipeline sync --stages pull,prep,colab --date-mode last_days --last-days 2` (dry-run) and confirm it discovers only untranscribed bulletin WAVs for the selected date range.

## `web/tags.db` Continuously Shows Filesystem Activity Every 15 Seconds While Idle

- **Symptoms:** File watchers or IDEs report continuous `CREATE`/`MODIFY`/`DELETE`/`CLOSE_WRITE` events on `web/tags.db`, `web/tags.db-wal`, and `web/tags.db-shm` every 15 seconds even when nobody is adding or editing tags.
- **Root Cause:** `_sync_scheduler_loop()` in `app/main.py` polled `sync_jobs_service.tick_due_schedules()` every 15 seconds (`scheduler.poll_interval_seconds`), which previously opened and closed a fresh WAL-mode SQLite connection on `web/tags.db` to query `sync_schedules`. In SQLite WAL mode, opening and closing the sole connection creates and deletes `-wal`/`-shm` sidecar files on every read.
- **Fix ([`app/core/json_store.py`](app/core/json_store.py), [`app/modules/sync_jobs/repository.py`](app/modules/sync_jobs/repository.py), [`app/modules/settings/repository.py`](app/modules/settings/repository.py), [`app/modules/auth/repository.py`](app/modules/auth/repository.py), [`config/app.yaml`](config/app.yaml), [`docs/adr/004-json-runtime-state-store.md`](docs/adr/004-json-runtime-state-store.md)):** Moved small mutable runtime state (`sync_jobs`/`sync_schedules`, `user_settings`, `listener_names`) out of `web/tags.db` into thread-safe, in-memory-cached atomic JSON files under `paths.state_dir` (`./web/state`), so current repositories no longer use those SQLite tables. The scheduler now waits for a schedule change when no schedules are enabled. Other features, including reminders, still use SQLite.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/core/test_json_store.py tests/modules/sync_jobs/test_service.py tests/modules/sync_jobs/test_event_driven.py`. If a deployed instance still shows regular writes while idle, correlate the filesystem events with the running service version, configured jobs, and other processes that use the same files.

## Colab Upload Fails with `TimeoutError('The write operation timed out')`

- **Symptoms:** During `stage: colab`, `colab upload` aborts with `Error: Colab command failed (upload batch 1, exit 1): [colab] Upload failed: ('Connection aborted.', TimeoutError('The write operation timed out'))`.
- **Root Cause:** `build_colab_batches()` previously grouped all stations for the same calendar dates into a single `.tar.gz` bundle (e.g., 13 uncompressed 15-minute WAVs ≈ 250–280 MB), exceeding `google-colab-cli`'s single-request upload write timeout with zero retry attempts. Its later WAV cap also failed to split multiple WAVs within one station-day group, leaving a 38.4 MB two-WAV request.
- **Fix ([`config/oci.yaml`](config/oci.yaml), [`app/modules/pipeline/colab/models.py`](app/modules/pipeline/colab/models.py), [`app/modules/pipeline/colab/batcher.py`](app/modules/pipeline/colab/batcher.py), [`app/modules/pipeline/colab/runner.py`](app/modules/pipeline/colab/runner.py)):** Grouped batches by `(station, DDMMYY)`, logged exact bundle MB, and added `upload_retries: 3` with backoff. After a 38.4 MB two-WAV station bundle still hit repeated write timeouts on Dec 28, set `max_batch_wavs: 1` so each upload contains only one station WAV plus its metadata. Host upload throughput measured about 15.7 Mbps during the failure, so a stalled single Colab request is more likely than a near-zero local uplink.
- **Prevention / Verification:** Run `.venv/bin/python -m app.pipeline --json sync --stages colab` (dry-run) and confirm pending WAVs are split into one-WAV station-day batches before running `--apply`.

## `colab exec` Fails with Exit `2`: `Got unexpected extra argument(s)`

- **Symptoms:** After uploading a batch tarball, `colab exec` exits with code `2` and `Got unexpected extra argument(s) (import os...)`.
- **Root Cause:** `google-colab-cli`'s `colab exec` does not accept Python code as a positional CLI argument; it reads the script from `stdin` and accepts `--timeout 0` and `--env KEY=VAL` options.
- **Fix ([`app/modules/pipeline/colab/runner.py`](app/modules/pipeline/colab/runner.py), [`app/modules/pipeline/colab/remote_script.py`](app/modules/pipeline/colab/remote_script.py)):** Switched `colab exec` to pass remote Python code via `stdin` (`Popen(..., stdin=PIPE)`), added `--timeout 0` and `--env` flags (`HF_TOKEN` passed via `--env` when present), streamed output live to `emit()`, and extracted script/date helpers into `remote_script.py`.
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/pipeline/test_colab_runner.py -q` and confirm `colab exec` receives `--timeout 0` and `stdin` input with zero positional script arguments.

## `colab exec` Fails Silently with `exit 1` and Blank Error Output

- **Symptoms:** After uploading a batch tarball, `app.pipeline sync --stages colab --apply` aborts with `Error: Colab command failed (exec batch 1, exit 1): ` and zero remote output (even with `-v` / `--verbose`).
- **Root Cause:**
  1. `build_remote_batch_exec_code()` in `app/modules/pipeline/colab/remote_script.py` ran `subprocess.call(cmd, env=env)`. Inside Colab's Jupyter kernel, `subprocess.call()` writes to raw OS file descriptors (`fd 1`/`fd 2`) instead of Python's `sys.stdout`, so `colab exec` received no output or traceback.
  2. `pack_batch_bundle()` wrote `build_glossary()` output (`headings`, `aliases`, `station_terms`) to `glossary.json` without `manual_words`/`glossary`/`stopwords`, causing `colab/daily_merged_pipeline.py:load_glossary_from_json()` to immediately raise `ValueError` (exit `1`).
  3. `config/oci.yaml` listed `faster-whisper`, `vllm`, `pyyaml` instead of the dependencies actually imported by `colab/daily_merged_pipeline.py` (`transformers`, `librosa`, `soundfile`, `accelerate`, `bitsandbytes`, `pyyaml`, `vllm`).
- **Fix ([`app/modules/pipeline/colab/remote_script.py`](app/modules/pipeline/colab/remote_script.py), [`app/modules/pipeline/colab/batcher.py`](app/modules/pipeline/colab/batcher.py), [`config/oci.yaml`](config/oci.yaml)):**
  - Switched remote batch execution to `subprocess.Popen(..., stdout=subprocess.PIPE, stderr=subprocess.STDOUT)` forwarding every line to `sys.stdout.write()` + `sys.stdout.flush()`.
  - Added Colab Option 2 `glossary.json` keys (`manual_words`, `glossary`, `stopwords`, `files_scanned`) in `pack_batch_bundle()`.
  - Updated `colab.install_packages` in `config/oci.yaml` to `transformers`, `librosa`, `soundfile`, `accelerate`, `bitsandbytes`, `pyyaml`, `vllm`.
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/pipeline/test_colab_runner.py -q` and confirm both streamed `Popen` forwarding and `glossary.json` `manual_words` assertions pass.

## Colab Worker Logs `"No capture schedule at /content/work/schedule.yaml"` and Skips `regular_programs.yaml`

- **Symptoms:** During `stage: colab`, `daily_merged_pipeline.py` logs `No capture schedule at /content/work/schedule.yaml; using filename-based bulletin defaults.` and never logs `Merged N recurring slot(s) from .../regular_programs.yaml into station_config.` (so `<known_slots>` and next-day bulletin rules are unused on Colab).
- **Root Cause:**
  1. `pack_batch_bundle()` packed `config/pipeline.yaml` as `pipeline.yaml` without synthesizing `schedule.yaml`.
  2. `load_station_config()` in `colab/daily_merged_pipeline.py` returned early when `schedule.yaml` was missing, bypassing the `regular_programs.yaml` loader.
  3. `_synthesize_regular_programs_yaml()` emitted nested `{stations: {<id>: {programs: [...]}}}` instead of the flat `{<station_id>: [entries...]}` mapping expected by `daily_merged_pipeline.py`.
- **Fix ([`app/modules/pipeline/colab/batcher.py`](app/modules/pipeline/colab/batcher.py), [`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py)):** Synthesized `schedule.yaml` from `config/pipeline.yaml` (`bulletin_windows` + `bulletin_defaults`) inside `pack_batch_bundle()`, emitted flat `{station_id: programs}` in `_synthesize_regular_programs_yaml()`, and removed the early `return` in `load_station_config()` so `regular_programs.yaml` always loads.
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/pipeline/test_colab_runner.py -q` and confirm `load_station_config()` loads both `bulletin_schedules` (`includes_next_day`) and `regular_slots`/`weekly_slots` from the packed tarball.

## Colab Worker Fails With `NameError: name '_KANNADA_WORD_RE' is not defined`

- **Symptoms:** After loading Whisper ASR and merging `regular_programs.yaml` (`Merged N recurring slot(s)`), both Stage 1 (`_build_whisper_prompt_ids`) and Stages 2–4 (`run_stages_2_3_4_llm`) crash inside `collect_station_kannada_terms()` with `NameError: name '_KANNADA_WORD_RE' is not defined`.
- **Root Cause:** Lines 810 and 813 of [`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py) referenced `_KANNADA_WORD_RE`, whereas the compiled regex at line 209 is named `KANNADA_WORD_RE` (without a leading underscore).
- **Fix ([`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py), [`tests/modules/pipeline/test_colab_runner.py`](tests/modules/pipeline/test_colab_runner.py)):** Replaced `_KANNADA_WORD_RE` with `KANNADA_WORD_RE` in `collect_station_kannada_terms()` and added a regression test covering Kannada `regular_slots` and `weekly_slots`.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_colab_runner.py` and verify `collect_station_kannada_terms()` returns Kannada titles and words without raising `NameError`.

## Colab LLM Stages 2 & 3 Take ~2.5 Hours per Batch on T4 (Repeated `1280/1280` Token Stalls)

- **Symptoms:** On Colab T4, Stage 1 Whisper ASR finishes in ~9–12 minutes, but Stage 2 (English) and Stage 3 (Clean Kannada) each take ~1h 15m for 8 files, with multiple batches running for ~9.5 minutes at `2.2 tok/s` until hitting `max_new=1280` and Stage 3 prompts reaching `3000–3643` tokens (`13.7 GB` VRAM).
- **Root Cause:**
  1. `extract_dated_slots_from_raw()` in [`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py) unconditionally appended every non-timestamped ASR line onto `slots[-1]["text"]`. Because each 15-minute bulletin WAV contains ~10 minutes of post-bulletin news, talks, or songs without `HHMM` timestamps, Stage 1.5 glued 3–10 KB of non-schedule audio onto a single slot line.
  2. `chunk_lines()` cannot split a single oversized line, so Gemma-2-9B on T4 (`transformers` 4-bit static batching, since vLLM skips bitsandbytes on T4) stalled entire batches for ~9.5 minutes trying to translate and refine irrelevant news/songs.
- **Fix ([`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py), [`config/oci.yaml`](config/oci.yaml), [`tests/modules/pipeline/test_colab_runner.py`](tests/modules/pipeline/test_colab_runner.py)):**
  - Bounded Stage 1.5 slot continuation attachment to `MAX_SLOT_CONTINUATION_LINES = 3` and `MAX_SLOT_CHARS = 450`, added `_POST_BULLETIN_STOP_CUES` to stop attaching when closing or news-bulletin cues appear, and capped `_candidate_quality_score()` length scoring at `MAX_SLOT_CHARS`.
  - Updated `config/oci.yaml` to `default_gpu: L4` with `allow_t4_fallback: true` so Colab automatically uses L4 vLLM FP8 continuous batching when available and falls back to T4 otherwise.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_colab_runner.py` and confirm `test_colab_worker_caps_slot_continuation_lines_and_news_tail` and `test_checked_in_config_defaults_to_l4_with_t4_fallback` pass.

## Whisper Stage 1 Fails With `decoder_input_ids ... exceeds max_target_positions: 448` and Deletes Local Pending WAVs

- **Symptoms:** On Colab, Stage 1 logs `Whisper initial_prompt enabled with 25 Kannada show title(s)` followed by `ValueError: The length of decoder_input_ids ... is 692 ... exceeds the max_target_positions of the Whisper model: 448`. `daily_merged_pipeline.py` then logs `FINAL SUMMARY | All files skipped` and exits `0`, causing `runner.py` to delete the local pending WAV despite writing `0` transcripts.
- **Root Cause:**
  1. `_build_whisper_prompt_ids()` in [`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py) sliced `titles[:25]` assuming 25 titles fit within 224 tokens, whereas Kannada UTF-8 script tokenizes to ~25–30 Whisper BPE tokens per title (688 tokens).
  2. `ColabCliStageRunner._execute_batch()` in [`app/modules/pipeline/colab/runner.py`](app/modules/pipeline/colab/runner.py) unlinked every WAV in `batch.wav_items` whenever `keep_wav=False`, without checking whether `unpack_batch_results()` actually produced `.txt` transcripts.
- **Fix ([`colab/daily_merged_pipeline.py`](colab/daily_merged_pipeline.py), [`app/modules/pipeline/colab/runner.py`](app/modules/pipeline/colab/runner.py), [`app/modules/pipeline/colab/batcher.py`](app/modules/pipeline/colab/batcher.py), [`app/modules/pipeline/colab/remote_script.py`](app/modules/pipeline/colab/remote_script.py), [`config/oci.yaml`](config/oci.yaml)):**
  - Updated `_build_whisper_prompt_ids()` to add Kannada titles incrementally while `len(prompt_ids) <= 120` tokens.
  - Guarded WAV cleanup in `_execute_batch()` to raise `ServiceUnavailableError` if `0` `.txt` transcripts are produced and only delete WAVs whose `(station_id, DDMMYY)` produced a transcript.
  - Decoupled 1-WAV uploads (`batch_<idx>_meta.tar.gz` + per-WAV `batch_<idx>_wav_<k>.tar.gz`) from per-station execution batches (`batch_days: 30`, `max_batch_wavs: 30`) so Whisper and Gemma load once per station instead of once per WAV.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_colab_runner.py` and confirm `test_colab_worker_whisper_prompt_respects_token_cap` and `test_runner_preserves_wavs_when_batch_produces_zero_transcripts` pass.

## Regular Programs Tab Shows `0` Programs or Blank/Duplicate Cards

- **Symptoms:**
  1. Clicking the **Regulars** tab shows `0` in the badge and `"No recurring programs detected for this station yet."` across all stations even when `config/regular_programs/*.yaml` and recorded `web/data/*.json` schedules exist.
  2. Auto-detected regular program cards render with empty headings, and YAML-configured shows appear twice (one titled card + one blank duplicate card).
- **Root Cause:**
  1. `web/data/*.json` stores each slot's `archive_files` as a list of relative path strings (e.g., `"Week51/201226_Sunday/AIR_Mysuru/0630_201226.m4a"`), whereas `FileSystemRegularScheduleProvider.load_corpus()` filtered `archive_files` with `if isinstance(f, dict)`, discarding every string path and leaving `recorded_dates: []`.
  2. `detect_regular_program_clusters()` emitted `"title"` and `"count"` keys in `web/data/*.json`'s `regular_programs` array, whereas `RegularProgramsService` read `"program"` and `"days_count"`. That produced `{}` titles for auto-detected clusters and prevented `_catalog_entry_matches_suggestion()` from deduplicating YAML-configured shows.
- **Fix ([`app/modules/regular_programs/repository.py`](app/modules/regular_programs/repository.py), [`app/modules/regular_programs/models.py`](app/modules/regular_programs/models.py), [`app/modules/regular_programs/service.py`](app/modules/regular_programs/service.py), [`app/modules/pipeline/extractor/regular_slots.py`](app/modules/pipeline/extractor/regular_slots.py)):**
  - Retained both non-empty `str` paths and `dict` entries in `slot.archive_files` and updated `RegularScheduleSlot.archive_files` typing to `tuple[str | dict[str, Any], ...]`.
  - Updated `RegularProgramsService` to read both `"program"` and `"title"` (plus `"days_count"` / `"count"`), skip blank-title suggestions, and updated `detect_regular_program_clusters()` to emit canonical `"program"` and `"days_count"` keys.
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/regular_programs/test_service.py -q` and verify `GET /api/regular-programs?station_id=AIR_Dharwad` returns non-zero `recorded_days_count`, zero blank headings, and no duplicate YAML cards.

## Live Radio Shows `"Stream unavailable for <Station>"` Across All Stations

- **Symptoms:** Clicking Live Radio on any station (`AIR_Mangaluru`, `AIR_Mysuru`, `VB_Kannada`, etc.) immediately shows `"Stream unavailable for <Station>"` with Console error `TypeError: can't define property "manifestLoadPolicy": Object is not extensible` inside `hls.mjs:mergeConfig`.
- **Root Cause:**
  1. `ANDROID_HLS_CONFIG` in `playerResilience.js` was wrapped in `Object.freeze({...})` and passed directly to `new Hls(ANDROID_HLS_CONFIG)`. `hls.js@1.6.13`'s `mergeConfig()` mutates the passed `userConfig` object in-place to migrate legacy retry keys (`manifestLoadingMaxRetry` → `manifestLoadPolicy`), throwing a `TypeError` on the frozen object before any stream request ran.
  2. `PlayerController.startLive()` also called `liveAudioEl.play()` before `Hls.Events.MANIFEST_PARSED`, and `loadHlsConstructor()` relied exclusively on `cdn.jsdelivr.net`.
- **Fix (`static/js/modules/player/playerController.js`, `static/js/modules/player/playerApi.js`, `static/vendor/hls.mjs`, `static/sw.js`):** Passed a mutable copy `new Hls({ ...ANDROID_HLS_CONFIG })`, awaited `MEDIA_ATTACHED` → `loadSource()` → `MANIFEST_PARSED` before `liveAudioEl.play()`, vendored `hls.js@1.6.13` locally at `static/vendor/hls.mjs` with CDN fallback, and bumped `CACHE_NAME` to `taranga-shell-v9`.
- **Prevention / Verification:** Never pass an `Object.freeze()` object directly into third-party constructors that normalize/mutate config (`new Hls({ ...config })`). Refresh the browser and verify Live Radio plays across `AIR_Mangaluru`, `AIR_Mysuru`, and `VB_Kannada`.

## Public Site (`https://taranga.siritech.cc/`) Hangs / Times Out While Local Port `8069` Works

- **Symptoms:** `https://taranga.siritech.cc/` completes TLS on `129.225.100.249:443` and then hangs until timeout (`curl: (28)`), while `taranga.service` is `active (running)` on `0.0.0.0:8069`. Locally, `multiapps-oci-tunnel.service` (and `nidhi-tunnel.service`) crash-loop in `activating (auto-restart)` with `Error: remote port forwarding failed for listen port 18169`.
- **Root Cause:** OCI's `sshd` (`colorcode-vm`) had `ClientAliveInterval 0` (disabled) and neither `/etc/ssh/sshd_config.d/90-multiapps-tunnel.conf` nor `90-nidhi-tunnel.conf` set `ClientAliveInterval`. After a home network drop/IP change, the orphaned `sshd-session` on OCI stayed alive for ~2+ hours waiting on OS TCP keepalive, holding `127.0.0.1:18069`, `18169`, and `19169`. Because `multiapps-oci-tunnel.service` sets `-o ExitOnForwardFailure=yes`, failing to bind `18169` aborted the entire tunnel while Caddy forwarded HTTPS requests into the dead socket.
- **Fix (OCI `/etc/ssh/sshd_config.d/90-multiapps-tunnel.conf`, `90-nidhi-tunnel.conf`, local `~/.config/systemd/user/multiapps-oci-tunnel.service`):** Added `ClientAliveInterval 15` and `ClientAliveCountMax 2` to both `Match User apps-tunnel` and `Match User nidhi-tunnel` drop-ins on `colorcode-vm` (reaping dead sessions in ~30s), lowered `multiapps-oci-tunnel.service` to `ServerAliveInterval=15` / `ServerAliveCountMax=2`, reloaded `sshd` and `systemd --user`, and killed the stale `sshd-session` processes.
- **Prevention / Verification:** Confirm `sudo sshd -T -C user=apps-tunnel` on `colorcode-vm` reports `clientaliveinterval 15` and `clientalivecountmax 2`, verify `systemctl --user status multiapps-oci-tunnel.service` is `active (running)`, and verify `curl -sS -o /dev/null -w "%{http_code}\n" https://taranga.siritech.cc/` returns `200`.

## Mobile Quick Settings Drawer Immediately Closes When Schedule List Is Scrolled

- **Symptoms:** On mobile, after scrolling down the schedule list, tapping `☰` (`#mobile-toolbar-toggle`) starts opening Quick Settings (`#app-toolbar`) and immediately snaps shut without staying open.
- **Root Cause:** `.toolbar` was previously an in-flow collapsible child inside the sticky `.app-header` animating `max-height` from `0` to `40rem`. Expanding an in-flow sticky header while `window.scrollY > 0` caused browser scroll-anchoring/reflow (and residual momentum scroll) to shift `window.scrollY` by `> 16px`, triggering `bindAnimatedDrawer()`'s `closeOnScroll` listener (`setOpen(false)`) before the drawer finished opening.
- **Fix (`static/css/mobile.css`, `static/js/core/uiMotion.js`):**
  - Converted mobile `.toolbar` to an absolute overlay sheet (`position: absolute; top: 100%; left: 0; right: 0; z-index: 30; max-height: calc(100dvh - 100%); overflow-y: auto; overscroll-behavior: contain`) anchored directly below the sticky `.app-header` so it always opens cleanly above the schedule list with zero layout shift.
  - Added a `350ms` open grace window in `bindAnimatedDrawer()` that re-anchors `openedScrollY` during residual momentum scroll and raised the intentional scroll-dismiss threshold to `40px`.
- **Prevention / Verification:** Scroll halfway down any station schedule on mobile, tap `☰`, confirm Quick Settings opens smoothly on top of the schedule list without shifting it, and verify tapping outside or scrolling `> 40px` afterwards dismisses the overlay cleanly.

## Sync From Web UI / Mobile Fails With `Colab CLI 'colab' not found on PATH`

- **Symptoms:** Triggering sync from the Web UI/mobile completes `prep` and then fails at `stage: colab` with `Error: Colab CLI 'colab' not found on PATH or in active venv. Install google-colab-cli and sign in before running colab --apply.`
- **Root Cause:** `google-colab-cli` is installed in `~/.local/bin/colab` (`→ ~/.local/share/google-colab-cli/venv/bin/colab`), not inside `.venv/bin/`. Because `taranga.service` (`systemd --user`) inherits systemd's minimal default `PATH` (omitting `~/.local/bin`), `resolve_colab_binary()` and `ColabCliUsageProvider` could not locate `colab`.
- **Fix ([`app/core/process.py`](app/core/process.py), [`app/modules/pipeline/colab/runner.py`](app/modules/pipeline/colab/runner.py), [`app/modules/sync_jobs/providers.py`](app/modules/sync_jobs/providers.py), `~/.config/systemd/user/taranga.service.d/10-path.conf`):**
  - Added shared `resolve_executable()` and `build_subprocess_env()` in `app/core/process.py` that automatically check explicit paths, active `.venv/bin`, `PATH`, `~/.local/bin`, and `~/.local/share/google-colab-cli/venv/bin`, and wired them into `resolve_colab_binary()`, `SubprocessSyncCommandRunner`, and `ColabCliUsageProvider`.
  - Added systemd user drop-in `~/.config/systemd/user/taranga.service.d/10-path.conf` setting `Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin`.
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/pipeline/test_colab_runner.py -q`, reload systemd (`systemctl --user daemon-reload && systemctl --user restart taranga.service`), and verify `colab` resolves even under `PATH=/usr/bin:/bin`.

## Android PWA Background Playback Is Inconsistent or Pauses on Screen Lock

- **Symptoms:** In the installed Android PWA, Live Radio or recorded archive audio pauses when locking the screen, fails to resume from the lock-screen notification, or stops at track boundaries while locked.
- **Root Cause:**
  1. `PlayerController.startLive()` checked `liveAudioEl.canPlayType("application/vnd.apple.mpegurl")` before `Hls.isSupported()`. On Android Chrome, `canPlayType` returns `"maybe"`, bypassing `hls.js` (`ANDROID_HLS_CONFIG` buffering and error recovery) in favor of Android's native HLS bridge, which lacked `stalled`/`error`/`pause` recovery.
  2. `MediaSessionSync.update()` re-created `MediaMetadata` and re-registered action handlers on every audio event, `pauseLive()` stripped `liveAudioEl.src` (tearing down Android's lock-screen media notification), and `loadQueue()` unconditionally called `stopLive()` during archive track transitions (transiently setting `mediaSession.playbackState = "none"`).
  3. `<audio>` elements carried `hidden` (`display: none !important`), `#archive-audio` used `preload="metadata"`, `manifest.webmanifest` used `"display": "fullscreen"` (immersive mode triggers harsher screen-lock transitions on Android), and neither live nor archive playback performed bounded recovery when Android fired an unintended `pause` right as `visibilitychange` transitioned to `hidden`.
- **Fix (`static/js/modules/player/playerController.js`, `static/js/modules/player/playerResilience.js`, `static/js/modules/player/playerSync.js`, `templates/base.html`, `static/manifest.webmanifest`, `static/sw.js`):**
  - Checked `Hls.isSupported()` before native `canPlayType` so Android Chrome uses `hls.js` + `ANDROID_HLS_CONFIG`, keeping native HLS fallback for iOS Safari.
  - Deduplicated `MediaSessionSync.update()` metadata/handler/state writes, kept `liveAudioEl` attached on `pauseLive()`, and avoided clearing Media Session during archive track transitions (`_transitioningArchive` guard + conditional `stopLive`).
  - Added `_intendedLivePlaying`, live `stalled`/`error`/`ended` recovery, foreground live resume, and bounded screen-lock unintended-`pause` recovery (max 2 retries within 4s of `visibilitychange` → `hidden`, aborting on `NotAllowedError` or explicit user pause).
  - Removed `hidden` from `<audio>` elements, set `preload="auto"` on `#archive-audio` and `playsinline` on both, switched `manifest.webmanifest` to `"display": "standalone"`, and bumped `CACHE_NAME` to `taranga-shell-v15`.
- **Prevention / Verification:** Reload the Android PWA (or reinstall once so the `"standalone"` manifest takes effect), test Live Radio and Archive playback across screen lock and lock-screen Pause → Play, and ensure Android OS Battery settings for Chrome / Taranga are set to **Unrestricted** (otherwise OEM Doze/battery savers can still kill background browser processes after several minutes).

## Telegram Sends Immediate Notifications Every Time the Player Switches Files

- **Symptoms:** Every time an archive player advances or switches to a different audio file, Telegram immediately sends a new `Taranga Active Listeners` message instead of respecting the configured reporting interval.
- **Root Cause:**
  1. `_telegram_loop()` in `app/main.py` read `getattr(result, "active_count", 0)` instead of `result.active_listeners`. Because `TelegramSendResult` has no `active_count` field, it always evaluated to `0` and immediately fell back to `await telegram_wake_event.wait()` instead of sleeping for `interval_seconds`.
  2. Track transitions briefly toggle `playing: false → true`, firing `PresenceService`'s `on_listener_active` wakeup, and `TelegramReporterService.send_update()` had no minimum-interval cooldown check — only digest deduplication.
- **Fix ([`app/main.py`](app/main.py), [`app/modules/telegram/service.py`](app/modules/telegram/service.py), [`app/modules/telegram/models.py`](app/modules/telegram/models.py), [`config/telegram.yaml`](config/telegram.yaml)):** Fixed `_telegram_loop()` to read `result.active_listeners` and sleep `telegram_service.get_next_send_delay_seconds()`, enforced `interval_seconds` as a minimum cooldown inside `send_update(force=False)` (`interval_suppressed`), and set the configurable YAML default `interval_seconds: 600` (10 minutes).
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/telegram/ tests/test_api_routes.py -q`, restart `taranga.service`, and verify switching files within `interval_seconds` does not send extra Telegram notifications.

## Editing a Reminder's Program Title Does Not Update the Displayed Title

- **Symptoms:** Editing a saved program reminder to change or replace its program title (e.g., typing an English title on a Kannada reminder, typing a Kannada title on an English reminder, or clearing the title) saves successfully, but the reminder list and edit dialog continue showing the old title.
- **Root Cause:** `RemindersView.readDialogForm()` in `static/js/modules/reminders/remindersView.js` preserved the hidden `existingKn` / `existingEn` / `existingRom` inputs whenever the user edited the single visible `#reminder-title` field in the opposite script, so `program_kn` or `program_en` retained the stale title and overrode the user's edit on re-render.
- **Fix (`static/js/modules/reminders/remindersView.js`, `static/js/modules/reminders/remindersController.js`):** Track `_initialDisplayTitle` in `populateDialog()`; when `readDialogForm()` detects the title was modified, write the new title to `program_kn` (Kannada) or `program_en` (non-Kannada) and clear stale counterpart fields (`program_kn`/`program_en`/`program_rom`) while preserving all fields untouched when only non-title fields (time/repeat/notes) are edited. Also repopulate `display_title` from `res.reminder` after save.
- **Prevention / Verification:** Edit an existing reminder's title in both Kannada and English UI modes (including cross-script edits), save, and confirm the updated title appears immediately in the dialog, reminders list, and `.ics` export.

## High CPU Usage / Long-Running `ffmpeg -af volumedetect` Processes During Hourly Sync

- **Symptoms:** Sustained high CPU usage on the host with repeated `ffmpeg -v info -i .../fm_archive/... -af volumedetect -f null -` processes, while an hourly `"Today Live Sync"` job remains stuck at `stage: extract` for hours.
- **Root Cause:**
  1. `PipelineService.run_extract()` invoked `run_archive_maintenance()` unconditionally after every `extract --apply` — including `date_mode="today"` hourly runs — without passing a date filter, looping once per station (11× full `archive_dir.rglob("*")` walks).
  2. `cleanup_bad_audio_files()` had no verified-file cache, and `config/audio_metadata.yaml` enabled `cleanup.check_silence: true` with no duration cap (`-t`), causing `ffmpeg -af volumedetect` to decode every historical 15–60 minute archive file from start to finish on every hourly sync.
- **Fix ([`config/audio_metadata.yaml`](config/audio_metadata.yaml), [`app/modules/schedules/audio_maintenance.py`](app/modules/schedules/audio_maintenance.py), [`app/modules/schedules/router.py`](app/modules/schedules/router.py), [`app/modules/pipeline/service.py`](app/modules/pipeline/service.py)):**
  - Disabled `cleanup.check_silence: false` by default (relying on fast `ffprobe` header checks) and added `cleanup.silence_sample_seconds: 30` (`-t 30`) so opt-in silence checks never decode full 15–60 minute files.
  - Added an atomic verified-file fingerprint cache (`web/state/audio_maintenance_state.json`, keyed by `rel_path -> [size, mtime_ns]`) so unchanged healthy files are never re-probed (overridable via `force_cleanup=true`).
  - Scoped post-extract maintenance in `PipelineService.run_extract()` by `date_mode`/`dates` (skipping historical sweeps on `date_mode="today"`, running once across the station set, and emitting progress lines to the job log).
- **Prevention / Verification:** Run `.venv/bin/pytest tests/modules/schedules/test_audio_maintenance.py tests/modules/pipeline/ -q`, restart `taranga.service`, and verify hourly `date_mode=today` sync jobs complete `stage: extract` in seconds with `maintenance: skipped for date_mode=today` and zero `ffmpeg volumedetect` spikes.

## Today Bulletin Audio Is Prepared but Its Transcript Is Missing

- **Symptoms:** A Today Live Sync pulls and prepares bulletin audio, but Colab provisioning fails. Later hourly runs report no new bulletin overlap and never transcribe the pending WAVs. The schedule shows configured slots without confirmed transcript sources.
- **Root Cause:** `PipelineService.run_sync()` gated Colab solely on newly pulled bulletin overlap, ignoring WAVs left in `web/pending_wavs/` by an earlier failed run. A saved schedule GPU value can also override a changed YAML default; the Dec 28 Mysuru job still requested L4 after the default changed to T4.
- **Fix ([`app/modules/pipeline/service.py`](app/modules/pipeline/service.py), [`app/modules/sync_jobs/service.py`](app/modules/sync_jobs/service.py)):** Keep the new-overlap gate for prep, but always let the Colab runner check its date-scoped pending WAV queue. It returns `no_pending_wavs` without provisioning when the queue is empty. New schedules persist a GPU only when explicitly selected; otherwise each run resolves the live default in `config/sync_jobs.yaml`. Remove an existing schedule's saved GPU override to make it follow YAML.
- **Prevention / Verification:** Run `.venv/bin/pytest -q tests/modules/pipeline/test_pipeline.py tests/modules/sync_jobs/test_service.py`, verify the next job targets T4 and logs a Colab retry for pending WAVs, then confirm a combined transcript and sourced bulletin slots appear for the date.

## Today’s Bulletin WAVs Wait Behind Older Pending Work

- **Symptoms:** A Colab drain starts with an old station/date even though today’s bulletin WAVs are queued, and the OCI batch diagram shows only generic stage states.
- **Root Cause:** The watcher previously selected stations from the whole backlog and let the Colab batcher choose dates chronologically. The OCI diagram displayed the live stage label without interpreting timestamped stage logs.
- **Fix (`app/modules/pipeline/watcher.py`, `frontend/src/modules/sync_jobs/OciPipelineDiagram.tsx`):** Restrict a drain to today-dated WAVs when any are queued, then resume round-robin older backlog after today’s WAVs are exhausted. Derive stage start time, elapsed wall time, and file progress from retained OCI run logs. The worker and results-handling logs include explicit markers for polish, verification, and WAV cleanup.
- **Prevention / Verification:** Run `PATH="/home/sptr/.local/bin:$PATH" .venv/bin/pytest -q tests/modules/pipeline tests/test_documentation.py` and `cd frontend && npm test -- --run src/tests/ociStageTelemetry.test.ts src/tests/OciActivitySection.test.tsx`. Verify today’s dates are passed to the Colab runner before older pending dates and that the UI shows per-stage start time, elapsed time, and available file counts.

## Zoom 150% and Above Has No Visible Effect on Mobile

- **Symptoms:** Increasing UI zoom on mobile (`<= 640px`) from `150%` to `175%` or `200%` updates `#zoom-label` and persists `font_size`, but text and UI elements stay the exact same size.
- **Root Cause:** `@media (max-width: 640px)` in `static/css/mobile.css` clamped `html { font-size: clamp(13px, calc(13px * var(--ui-zoom)), 19px); }`. Because `13px × 1.5 = 19.5px`, `150%`, `175%`, and `200%` all hit the `19px` ceiling identically.
- **Fix (`static/css/mobile.css`, `static/sw.js`):** Raised the mobile root font-size clamp to `clamp(12px, calc(13px * var(--ui-zoom)), 26px)` (matching `small` through `200%`) and bumped `CACHE_NAME` to `taranga-shell-v23`.
- **Prevention / Verification:** Reload on a mobile viewport (`<= 640px`), step zoom through `125% → 150% → 175% → 200%`, and confirm each step visibly scales the UI.
