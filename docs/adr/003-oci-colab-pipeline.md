# ADR 003: Native Colab GPU Batch Runner & Standalone OCI Automation (Step 13)

## Context
Steps 10–11 implemented `sync_jobs` and the standalone `app.pipeline` CLI (`pull`, `prep`, `extract`), leaving the `colab` transcription stage as a `NoOpColabStageRunner` stub. Meanwhile, `taranga-rewrite` must remain completely self-contained (zero runtime dependency on the read-only legacy `kannada_translate_schedule/` repo) and store zero secrets inside the project directory (`AGENTS.md` §6).

## Decision
1. **YAML-only runtime config (`config/oci.yaml`):** All Colab GPU preferences (`L4`, optional `T4` fallback, `provision_retries`, `batch_days`, `keep_wav`, `pipeline_script`) are read from `config/oci.yaml` with `mtime` caching. The shell wrappers have their own host, window, and invocation defaults. See the [operations workflow](../../README.md#colab--oci-pipeline-workflow). `HF_TOKEN` is resolved strictly from environment or `~/.cache/huggingface/token`, and Colab auth remains in `google-colab-cli`'s host keyring.
2. **Modular Colab subpackage (`app/modules/pipeline/colab/`):**
   - `models.py` (`OciColabConfig`, `ColabBatch`, `ColabRunSummary`, `YamlOciConfigProvider`)
   - `batcher.py` (pure WAV discovery, station-day batching bounded by `max_batch_wavs`, `.tar.gz` bundle synthesis from `config/*.yaml`, and path-traversal-safe transcript extraction)
   - `runner.py` (`ColabCliStageRunner` implementing `ColabStageRunnerProtocol` with dry-run support, GPU retry/fallback, and clean `colab stop` teardown)
3. **Self-contained GPU worker & OCI scripts:** Copy the battle-tested daily-merged Whisper + LLM GPU script to `colab/daily_merged_pipeline.py` and provide standalone `scripts/deploy_oci.sh`, `scripts/run_oci_overnight.sh`, and `scripts/systemd/taranga-overnight.{service,timer}` (preserving Oracle Linux 9 SELinux `/usr/bin/bash` invocation).

## Trade-offs
- **Pros:** Full end-to-end `pull → prep → colab → extract` pipeline inside `taranga-rewrite`; unit-testable with mocked `colab` CLI (zero GPU spend in CI/pytest); clean OCI cutover without touching legacy scripts.
- **Cons:** Keeps the ~200 KB remote GPU worker script in `colab/daily_merged_pipeline.py` outside `app/`, which must be validated on a live Colab GPU runtime during cutover.
