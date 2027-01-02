# ತರಂಗ (Taranga) — Rewrite

Modular FastAPI + React/TypeScript Vite PWA + HTTP-only CLI rewrite of the **Taranga** Akashvani Kannada radio schedule, live streaming, and archive web application.

## Architecture Overview & Status

- **Backend (`app/modules/`):** Modular FastAPI monolith (`router -> service -> repository`) with Pydantic v2 schemas, `Protocol` interfaces, SQLite for relational data (tags, favorites, and reminders), atomic JSON for small runtime state (`web/state/`), and live `mtime`-cached YAML configs under `config/`.
- **Web UI (`frontend/`):** Carousel-first React + TypeScript + Vite PWA with Zustand domain/audio stores, reused CSS themes (`frontend/src/styles/`), Kannada/English i18n, inline card player, background playback, and RFC 5545 `.ics` / `webcal://` program reminders.
- **CLI (`app/cli/`):** Strict HTTP-only Click frontend over the FastAPI API.
- **Development Status:** Active pre-release development with system design in the [architecture blueprint](docs/architecture.md), delivery status in the [roadmap](docs/roadmap.md), and feature status in the [feature catalog](docs/features.md).

## Documentation ownership

| Source | Owns |
| --- | --- |
| [README.md](README.md) | Project overview, setup, and pipeline and OCI workflows |
| [AGENTS.md](AGENTS.md) | Project-specific agent rules, architecture boundaries, YAML config conventions, and runtime constraints |
| [docs/architecture.md](docs/architecture.md) | Living system design and architecture blueprint (topology, module contracts, persistence, security, clients, data flows, and ADR index) |
| [docs/roadmap.md](docs/roadmap.md) | Delivery phases, milestone status, scope, and exit checks |
| [docs/features.md](docs/features.md) | Committed feature IDs, scope, priority, and implementation status |
| [docs/ideas.md](docs/ideas.md) | Uncommitted / parking-lot ideas (`Capture → Commit → Ship`) and open implementation decisions |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Known issues, root causes, fixes, and prevention steps |
| [docs/adr/](docs/adr/) | Accepted architecture decisions, context, and trade-offs |
| FastAPI `/docs` and `/openapi.json` | HTTP schema generated from the running server. Route implementations and tests cover behavior outside the schema. |
| `python -m app.cli --help` and `python -m app.pipeline --help` | Current commands and options, with details in subcommand help |
| [config/](config/) | Checked-in defaults and allowed settings. See [app.yaml](config/app.yaml) for server and path overrides. |
| [tests/](tests/) | Repeatable verification for implemented behavior. Use the roadmap for live acceptance criteria. |
| [docs/rewrite.md](docs/rewrite.md) | Archived historical core rewrite parity log (read-only) |

Update the owning source in the same change and link to it from related docs. Run the documentation checks and report any acceptance checks that still require a live environment.

## Quick Start

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# Build the React + TypeScript + Vite PWA frontend
(cd frontend && npm install && npm run build)

# Run the web server (default port 8069 — live hosted)
.venv/bin/python -m app.cli serve

# Automatically restart the local development server after Python changes
.venv/bin/python -m app.cli serve --reload

# Run frontend tests, documentation checks, or the full Python test suite
(cd frontend && npm run typecheck && npm test)
.venv/bin/pytest -q tests/test_documentation.py
.venv/bin/pytest -q
```

## Colab & OCI Pipeline Workflow

The OCI watcher owns all WAV preparation and Colab transcription. The host pulls completed transcripts and extracts schedule data. It may mirror source `.m4a` / `.mp3` recordings for archive playback, but it never pulls WAV work files or starts Colab.

```bash
# Host run (pull completed transcripts and refresh extracted schedules)
.venv/bin/python -m app.pipeline sync -v --stages pull_transcripts,extract --apply --date-mode last_days --last-days 1

# Explicit historical backfill for newly configured bulletin timings (dry-run unless --apply is set)
.venv/bin/python -m app.pipeline backfill-wavs --backfill-new-bulletins --station AIR_Mysuru

# Sync code, YAML configs, Colab worker, and scripts -> OCI (preserves OCI .venv/, web/, logs/)
./scripts/deploy_oci.sh
```

- **Host-facing Taranga service:** The live Web UI/API runs on this host from `/home/sptr/code/scraper/taranga-rewrite`. Its user unit is `/home/sptr/.config/systemd/user/taranga.service`, running `.venv/bin/python -m app.cli serve --port 8069`. After host backend changes, run `systemctl --user restart taranga.service`, confirm `systemctl --user is-active taranga.service`, and check `curl --fail http://127.0.0.1:8069/api/health`. Use `.venv/bin/python -m app.cli serve --reload` for local development only.
- **OCI pipeline deployment:** `scripts/deploy_oci.sh` builds and syncs backend code, YAML, Colab worker, scripts, dependency manifests, and `frontend/dist/` to `colorcode-vm:/data/hdd/code/scraper/taranga`. The current OCI service is the system unit `/etc/systemd/system/taranga-oci-watcher.service`, which runs the pipeline watcher. The script restarts that watcher when enabled. Check it with `ssh colorcode-vm 'systemctl is-active taranga-oci-watcher.service'`. `--dry-run` previews transfers. `--no-restart` leaves the OCI watcher restart to the operator.
- **Separate health checks:** OCI is the pipeline worker and has no Taranga API listener on port `8069` in the current setup. `deploy_oci.sh` does not restart the host's user service. When shared backend files change, deploy/restart the OCI watcher and then restart the host service and verify the host `/api/health` endpoint separately.
- **OCI Event-Driven Watcher:** [`scripts/taranga-oci-watcher.service`](scripts/taranga-oci-watcher.service) runs `python -m app.pipeline watch --apply` on OCI (`colorcode-vm`), listening for completed source recordings under `fm_archive/`. OCI checks station bulletin windows and trims matching audio to WAVs under `/data/hdd/code/scraper/bulletin_wavs/`. When WAV work exists, the watcher waits 10 minutes before a run and waits another 10 minutes after each run finishes before selecting the next batch. Each run handles up to 10 WAVs across two dates from one station, and stations rotate round-robin. Recombine-only work stays queued until WAV work exists. Each Colab session has a 2-hour-50-minute ceiling, and the runner verifies that the session disappears after stopping it. The Colab worker checkpoints one daily transcript through all stages at a time while keeping its models loaded. Completed cleaned and romanized outputs are downloaded before their source WAVs are deleted. If a later daily transcript fails, completed outputs are retained and unfinished WAVs remain queued for retry. The host pulls completed `.txt` transcripts and runs `extract` locally.
- **Historical Bulletin Backfill:** Use `app.pipeline backfill-wavs --backfill-new-bulletins` as an explicit host-side exception after adding bulletin timings. It scans the local source archive, checks raw transcripts and combined manifests to skip bulletins already processed, crops missing bulletin WAVs, and hands them to OCI. It is a dry run unless `--apply` is supplied. Colab still runs only on OCI.
- **Today Live Sync:** [config/sync_jobs.yaml](config/sync_jobs.yaml) sets a 20-minute wait for same-day source recordings. Files modified less than 20 minutes ago are skipped. The host pulls source audio for local archive playback and completed transcripts, while OCI independently prepares and transcribes bulletin WAVs. The host pull filter excludes all `.wav` work files.
- **Colab Batch Bundles (`pack_batch_bundle`):** Each uploaded `batch_N.tar.gz` contains up to 10 WAVs and two date targets per station-bounded run (`max_batch_wavs` and `batch_days` in [config/oci.yaml](config/oci.yaml)) and synthesizes Colab-compatible metadata directly from `config/*.yaml` (single source of truth, zero duplicate config files):
  - `glossary.json` — combines `manual_words` from [`config/program_headings.yaml`](config/program_headings.yaml) + [`config/stations.yaml`](config/stations.yaml) with auto-learned Kannada word frequencies (`glossary`, `stopwords`, `files_scanned`) computed incrementally from local `transcripts/*/*_combined_clean_kannada.txt`.
  - `station_config.json` — station metadata and headings from `config/stations.yaml` and `config/program_headings.yaml`.
  - `schedule.yaml` — bulletin windows, `includes_next_day`, and `covers` derived from [`config/pipeline.yaml`](config/pipeline.yaml).
  - `regular_programs.yaml` — flat `{station_id: [entries...]}` merged from `config/regular_programs/*.yaml` to populate Whisper prompts and Gemma-2 `<known_slots>`.
- **Glossary & Regular Program Updates:**
  - **Incremental per-host cache (`web/state/glossary_cache.json`):** Updated automatically whenever `pack_batch_bundle()` runs — only new or modified `*_combined_clean_kannada.txt` files (by `mtime_ns` + `size`) are tokenized and deleted files are pruned, so unchanged transcripts are never rescanned. Because `web/` is preserved per host by `deploy_oci.sh`, local and OCI each maintain their own fast cache with zero sync conflicts.
  - Tune auto-glossary thresholds (`min_frequency`, `min_length`, `stopwords`) under `glossary_auto` in [`config/program_headings.yaml`](config/program_headings.yaml).
  - Colab only downloads back `*.txt` transcripts and `.combined_manifest.json` — the in-VM `/content/work/glossary.json` is not downloaded back.
  - To update manual glossary terms or recurring shows, edit [`config/program_headings.yaml`](config/program_headings.yaml) or `config/regular_programs/*.yaml` (use `.venv/bin/python -m app.pipeline learn-slots` to discover recurring slot candidates), then run `./scripts/deploy_oci.sh` so OCI picks up the updated YAML configs.
