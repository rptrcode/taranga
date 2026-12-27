# Project Rules: taranga-rewrite

> Extends global defaults in `~/.ai-rules/AGENTS.md`. Project-specific rules below take precedence.

## Tech Stack & Project Layout
- **Backend:** Python + FastAPI (Pydantic v2, type hints, `typing.Annotated` with `Depends()`).
- **Web UI:** React + TypeScript + Vite PWA (`frontend/`, Zustand state stores, reused CSS themes under `frontend/src/styles/`, `vite-plugin-pwa` with `frontend/src/sw.ts`). Keep `static/icons/` mounted at `/static/icons/`.
- **HTTP-Only CLI Frontend:** Mirror feature names under `app/cli/modules/<feature>/` with `__init__.py`, `api.py`, `view.py`, and `commands.py`. Keep shared CLI code in `app/cli/core/`.
  - Treat the CLI strictly as an HTTP frontend over the FastAPI API (never import backend repositories or SQLite directly).
  - Route all HTTP requests through `app/cli/core/api_client.py` (`httpx` + cookie persistence).
  - Keep `view.py` strictly for terminal/JSON output, `api.py` for HTTP calls, and `commands.py` for Click argument wiring (`commands -> api / view`).

## Project Workflow & Documentation
- **Development Stage:** Active pre-release development (no backward-compatibility shims or legacy SQLite migrations until published).
- Consult and update [TROUBLESHOOTING.md](TROUBLESHOOTING.md) for bugs.
- Follow the [documentation ownership table](README.md#documentation-ownership). Update the owning source in the same change, link to it from related docs, and run `.venv/bin/pytest -q tests/test_documentation.py`. Keep `docs/rewrite.md` read-only as the archived historical log.
- Wire every feature into both the live Web UI shell (`frontend/src/App.tsx` + `frontend/src/modules/`) and the HTTP-only CLI frontend (`app/cli/`) so the user can verify it before starting the next feature.

## Workspace & Runtime Constraints
- **Never modify `/home/sptr/code/scraper/kannada_translate_schedule/`:** Treat the legacy repository as strictly read-only. Only reference/copy relevant formats and API contracts, and implement all changes exclusively inside `/home/sptr/code/scraper/taranga-rewrite/`.
- **Application Port:** Use port **`8069`** as the default port for this application (live hosted port).
- **Cross-project backend reload and restart workflow:** Follow the global [Automatic backend reloads rule](/home/sptr/.ai-rules/AGENTS.md). For this project, the local development command is `.venv/bin/python -m app.cli serve --reload`. Use `scripts/deploy_oci.sh` for OCI releases so backend and frontend assets deploy together, the service restarts, and `/api/health` is checked.
- **No Credentials Inside the Project Directory:** Never store passwords, API keys, tokens, or secrets anywhere inside `/home/sptr/code/scraper/taranga-rewrite/` (including `config/*.yaml` and source files). Supply all secrets strictly via environment variables (e.g., `TARANGA_ADMIN_PASSWORD`) or external host-level files outside the repository.
- **YAML Only for User-Configurable Data:** All user-configurable files in `taranga-rewrite` MUST use **YAML (`.yaml`)** exclusively with no legacy `.json` config compatibility. Create each YAML config file incrementally as required by each feature. (Machine-generated runtime/API outputs such as `web/data/*.json`, `static/manifest.json`, and REST payloads remain JSON.)
  - Store all user-configurable YAML files under `config/` (`config/app.yaml`, `config/ui_settings.yaml`, `config/stations.yaml`, `config/<feature>.yaml`) to keep the project root clean.
  - Keep every YAML file focused on **one responsibility** and manageable (~100–200 lines max); if per-station or per-feature data grows larger, split it into a subfolder (e.g., `config/regular_programs/<station_id>.yaml`).
  - Include concise comments documenting allowed values, and read YAML live (`mtime`-cached) so edits take effect without restarting the server.
  - **No Hardcoded User-Configurable Parameters:** Never hardcode user-configurable values in Python or JS source files (e.g., station stream URLs, program heading lists, sleep timer/audio/chime presets, or server/data paths). Always source them from `config/*.yaml` (exposed via API endpoints to the frontend) with minimal safe fallbacks only when a YAML file is absent.
