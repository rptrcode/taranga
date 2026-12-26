# ತರಂಗ (Taranga) — Rewrite

Modular FastAPI + Vanilla ES Modules PWA + HTTP-only CLI rewrite of the **Taranga** Akashvani Kannada radio schedule, live streaming, and archive web application.

## Architecture Overview & Status

- **Backend (`app/modules/`):** Modular FastAPI monolith (`router -> service -> repository`) with Pydantic v2 schemas, `Protocol` interfaces, SQLite (`web/tags.db`), and live `mtime`-cached YAML configs under `config/`.
- **Web UI (`templates/base.html`, `static/js/`):** Carousel-first Vanilla ES Modules PWA with Kannada/English i18n, inline card player, Android background playback, and RFC 5545 `.ics` / `webcal://` program reminders.
- **CLI (`app/cli/`):** Strict HTTP-only Click frontend over the FastAPI API.
- **Development Status:** Active pre-release development (Phases 0–3 completed; Phases 4–5 in progress — see [docs/roadmap.md](docs/roadmap.md) and [docs/features.md](docs/features.md)).

## Documentation

| Document | Purpose |
| --- | --- |
| [AGENTS.md](AGENTS.md) | Project-specific agent rules, architecture boundaries, YAML config conventions, and runtime constraints |
| [docs/roadmap.md](docs/roadmap.md) | Target architecture components, numbered delivery phases (`0`–`6`), and exit checks |
| [docs/features.md](docs/features.md) | Master committed feature catalog (`#1`–`#48`) with difficulty, priority, and status |
| [docs/ideas.md](docs/ideas.md) | Uncommitted / parking-lot ideas (`Capture → Commit → Ship`) and open implementation decisions |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Known issues, root causes, fixes, and prevention steps |
| [docs/adr/](docs/adr/) | Architecture Decision Records |
| [docs/rewrite.md](docs/rewrite.md) | Archived historical core rewrite parity log (read-only) |

## Quick Start

```bash
# Run the web server (default port 8069 — live hosted)
.venv/bin/python -m app.cli serve

# Run the test suite
.venv/bin/pytest -q
```

## Colab & OCI Pipeline Workflow

Local runs and OCI overnight runs (`colorcode-vm`, 00:00–05:00 IST) execute the exact same `app.pipeline sync` runner (`ColabCliStageRunner` + `colab/daily_merged_pipeline.py`):

```bash
# Local run (example: transcribe latest day on L4 and extract schedules)
.venv/bin/python -m app.pipeline sync -v --stages colab,extract --apply --date-mode last_days --last-days 1 --gpu L4

# Sync code, YAML configs, Colab worker, and scripts -> OCI (preserves OCI .venv/, web/, logs/)
./scripts/deploy_oci.sh
```

- **OCI Overnight Runner:** [`scripts/run_oci_overnight.sh`](scripts/run_oci_overnight.sh) runs `python -m app.pipeline sync --stages prep,colab --apply` under a `flock` lock during the 00:00–05:00 IST window.
- **Colab Batch Bundles (`pack_batch_bundle`):** Each uploaded `batch_N.tar.gz` synthesizes Colab-compatible metadata directly from `config/*.yaml` (single source of truth, zero duplicate config files):
  - `glossary.json` — combines `manual_words` from [`config/program_headings.yaml`](config/program_headings.yaml) + [`config/stations.yaml`](config/stations.yaml) with auto-learned Kannada word frequencies (`glossary`, `stopwords`, `files_scanned`) computed incrementally from local `transcripts/*/*_combined_clean_kannada.txt`.
  - `station_config.json` — station metadata and headings from `config/stations.yaml` and `config/program_headings.yaml`.
  - `schedule.yaml` — bulletin windows, `includes_next_day`, and `covers` derived from [`config/pipeline.yaml`](config/pipeline.yaml).
  - `regular_programs.yaml` — flat `{station_id: [entries...]}` merged from `config/regular_programs/*.yaml` to populate Whisper prompts and Gemma-2 `<known_slots>`.
- **Glossary & Regular Program Updates:**
  - **Incremental per-host cache (`web/state/glossary_cache.json`):** Updated automatically whenever `pack_batch_bundle()` runs — only new or modified `*_combined_clean_kannada.txt` files (by `mtime_ns` + `size`) are tokenized and deleted files are pruned, so unchanged transcripts are never rescanned. Because `web/` is preserved per host by `deploy_oci.sh`, local and OCI each maintain their own fast cache with zero sync conflicts.
  - Tune auto-glossary thresholds (`min_frequency`, `min_length`, `stopwords`) under `glossary_auto` in [`config/program_headings.yaml`](config/program_headings.yaml).
  - Colab only downloads back `*.txt` transcripts and `.combined_manifest.json` — the in-VM `/content/work/glossary.json` is not downloaded back.
  - To update manual glossary terms or recurring shows, edit [`config/program_headings.yaml`](config/program_headings.yaml) or `config/regular_programs/*.yaml` (use `.venv/bin/python -m app.pipeline learn-slots` to discover recurring slot candidates), then run `./scripts/deploy_oci.sh` so OCI picks up the updated YAML configs.
