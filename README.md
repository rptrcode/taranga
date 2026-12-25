# ತರಂಗ (Taranga) — Rewrite

Modular FastAPI + Vanilla ES Modules + HTTP-only CLI rewrite of the **Taranga** Akashvani Kannada radio schedule & archive web application.

- **Architecture & Standards:** See [AGENTS.md](AGENTS.md)
- **Future Roadmap:** See [ROADMAP.md](ROADMAP.md) (historical rewrite log archived at [docs/rewrite.md](docs/rewrite.md))
- **Known Issues & Fixes:** See [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for known issues, root causes, and fixes.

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
