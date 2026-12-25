#!/usr/bin/env bash
set -euo pipefail

MODULE="${1:-example}"

echo "Scaffolding modular FastAPI + Vanilla JS structure (initial module: ${MODULE})..."

# 1. Create directories
mkdir -p \
  .antigravity \
  app/core \
  "app/modules/${MODULE}" \
  static/css/modules \
  static/js/core \
  "static/js/modules/${MODULE}" \
  templates \
  "tests/modules/${MODULE}"

# 2. Create backend core & entry point files
touch \
  app/__init__.py \
  app/main.py \
  app/core/__init__.py \
  app/core/config.py \
  app/core/database.py \
  app/core/exceptions.py \
  app/core/interfaces.py

# 3. Create backend feature module files
touch \
  "app/modules/__init__.py" \
  "app/modules/${MODULE}/__init__.py" \
  "app/modules/${MODULE}/schemas.py" \
  "app/modules/${MODULE}/models.py" \
  "app/modules/${MODULE}/interfaces.py" \
  "app/modules/${MODULE}/repository.py" \
  "app/modules/${MODULE}/service.py" \
  "app/modules/${MODULE}/router.py" \
  "app/modules/${MODULE}/dependencies.py"

# 4. Create frontend files
touch \
  static/css/base.css \
  "static/css/modules/${MODULE}.css" \
  static/js/core/apiClient.js \
  "static/js/modules/${MODULE}/${MODULE}Api.js" \
  "static/js/modules/${MODULE}/${MODULE}View.js" \
  "static/js/modules/${MODULE}/${MODULE}Controller.js" \
  templates/base.html \
  "templates/${MODULE}.html"

# 5. Create test stub
touch "tests/modules/${MODULE}/test_service.py"

# 6. Write AGENTS.md (single source of truth)
cat <<'EOF' > AGENTS.md
# Project Architecture & Coding Standards

## Tech Stack
- **Backend:** Python + FastAPI (Pydantic v2, type hints, `typing.Annotated` with `Depends()`)
- **Frontend:** Vanilla HTML, CSS, ES Modules (`<script type="module">`)

## 1. Module-Based Organization
- Organize backend features under `app/modules/<feature>/` with:
  `__init__.py`, `schemas.py`, `models.py`, `interfaces.py`, `repository.py`, `service.py`, `router.py`, and `dependencies.py`.
- Mirror the same feature names on the frontend under `static/js/modules/<feature>/` with:
  `<feature>Api.js`, `<feature>View.js`, and `<feature>Controller.js`.
- **Strict module boundaries:** Other modules may only import from a module's public entry point (`__init__.py`). Never reach into another module's internal files.
- Keep shared, domain-agnostic code in `app/core/` and `static/js/core/`.

## 2. Backend Rules (FastAPI)
- **Thin routers:** `router.py` only validates input with Pydantic, calls an injected service, and returns responses. No business logic or DB queries.
- **Pure services:** `service.py` must not import FastAPI (`Request`, `HTTPException`) or DB sessions. Inject dependencies using `typing.Protocol` interfaces defined in `interfaces.py`.
- **Domain exceptions:** Raise custom exceptions from `app/core/exceptions.py` inside services and map them to HTTP status codes in `app/main.py`.
- **Wiring:** Wire concrete repositories to services in `dependencies.py` using FastAPI `Depends()` and `typing.Annotated`. Register routers in `app/main.py`.

## 3. Frontend Rules (Vanilla HTML/CSS/JS)
- Use native ES Modules (`<script type="module">`). No inline `onclick` handlers or global `window` state.
- Route all `fetch()` calls through `static/js/core/apiClient.js`.
- Keep `<feature>View.js` strictly for DOM updates, `<feature>Api.js` for network calls, and `<feature>Controller.js` for event wiring.

## 4. Design Principles (SOLID + Pragmatic Guardrails)
- **One-way dependency flow:** Strictly enforce `router -> service -> repository -> database` (backend) and `controller -> api / view` (frontend).
- **Single Responsibility:** One file/class/function should have one reason to change.
- **Open/Closed & Liskov:** Extend behavior via new classes implementing an existing `Protocol` rather than growing `if/else` chains; all implementations must honor the same return types and exceptions.
- **Interface Segregation:** Keep `Protocol` interfaces small and focused on what the consumer actually calls.
- **KISS / YAGNI:** Do not introduce generic `BaseRepository` classes or empty abstractions unless a component crosses an I/O boundary or has multiple foreseeable implementations.
- **Composition over inheritance:** Prefer small, composable functions and explicit dependency injection over deep class hierarchies or global state.

## 5. Agent Workflow
- Before writing or modifying code, state which module and file it belongs to.
- If a requested change violates module boundaries or single responsibility, refactor the boundary cleanly rather than appending to a monolithic file.
EOF

# 7. Symlink .antigravity/rules.md -> ../AGENTS.md
ln -sfn ../AGENTS.md .antigravity/rules.md

echo "Done! AGENTS.md created and linked at .antigravity/rules.md"