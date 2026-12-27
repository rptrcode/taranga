# ADR 005: Migrate Web/PWA Frontend to React + TypeScript + Vite PWA (Zustand + Reused CSS)

- **Status:** Accepted
- **Date:** 2026-12-27

## Context
The Vanilla ES Modules frontend (`templates/base.html` + `static/js/`) grew to ~15,000 lines across 12 feature modules (`app.js`, `schedulesController.js`, and `playerController.js` each exceeded 1,200 lines) with extensive manual DOM patching and cross-panel state synchronization. Upcoming UI work (offline episode pinning `#35`, admin insights dashboard `#41`, iOS Safari audio polish `#21b`) benefits from strict compile-time typing, declarative rendering, and isolated high-frequency audio state subscriptions.

## Decision
1. **React + TypeScript + Vite PWA (`frontend/`):** Replace `templates/base.html` and `static/js/` with a strict-TypeScript React 19 + Vite 6 application using `vite-plugin-pwa` (`injectManifest` via `frontend/src/sw.ts`) and Vitest + Testing Library.
2. **Zustand + Singleton Audio Engine:** Use domain-scoped Zustand stores (`authStore`, `settingsStore`, `playerStore`, `schedulesStore`, `favoritesStore`, `onNowStore`, `regularProgramsStore`, `tagsStore`, `remindersStore`, `transcriptSearchStore`, `syncJobsStore`). Keep `<audio>` elements and `hls.js` outside React component lifecycles so view switches never interrupt playback and 250 ms progress ticks only re-render `InlineCardPlayer`.
3. **Reuse Existing CSS & Icons:** Port `base.css`, `carousel.css`, and `mobile.css` into `frontend/src/styles/` to preserve 8-theme and mobile carousel parity; keep `static/icons/` mounted at `/static/icons/` so YAML configs (`config/stations.yaml`, `config/carousel_topics.yaml`) and RSS feeds require zero changes.
4. **FastAPI Production Serving:** Serve `frontend/dist/index.html`, `/assets/*`, `/sw.js`, and `/manifest.webmanifest` directly from `app/main.py` while strictly bypassing `/api/*`, `/archive/*`, `/data/*`, `/feeds/*`, and HTTP `Range` requests in `sw.ts`.

## Trade-offs
- **Pros:** Strict TypeScript safety, declarative component tree, zero re-render storms during audio playback, fast Vitest unit/component tests, zero backend API changes.
- **Cons:** Introduces a Node.js/npm/Vite build step (`cd frontend && npm run build`) for production serving and OCI deploys.
