# `frontend/` — React + Vite + Tailwind dashboard & embeddable package

Consumed in two ways:
1. **Standalone SPA** (`src/App.tsx` + React Router + SWR) served via Vite.
2. **Embeddable source package** (`src/packageExports.ts` + `tailwind.config.ts`)
   imported directly by host React apps and re-themed via the `k*` Tailwind
   color tokens.

## TS types are generated from the backend's OpenAPI

Source of truth: FastAPI routes + response models in
`src/kanban_backend/responses.py`, `src/kanban_core/schemas.py`, and
`src/kanban_shared/`.

```bash
# Repo root
make gen-types
# = uv run python tools/dump_openapi.py
#   cd frontend && npm run gen:types
# -> frontend/src/types/openapi.json  (committed; reproducible)
# -> frontend/src/types/api.ts        (generated; committed)
```

`frontend/src/types/index.ts` re-exports ergonomic aliases over `api.ts`. Run
`make gen-types` after any backend response/schema change — `npm run lint`
(`tsc --noEmit`) catches drift.

## Files

| path | role |
|---|---|
| `src/main.tsx` | React root + `BrowserRouter`. |
| `src/App.tsx` | Standalone router shell (`/`, `/board/:name`, `/board/:name/card/:handle`). |
| `src/api/client.ts` | Typed fetch wrappers. Paginates `listCards` across pages. Uses `VITE_BACKEND_URL`. |
| `src/types/api.ts` | **Generated. Do not edit.** Run `make gen-types`. |
| `src/types/index.ts` | Handwritten aliases over `api.ts` + handwritten `KanbanEvent` union. |
| `src/packageExports.ts` | **Public barrel for embedding hosts.** Guarded by `tests/test_frontend_package_exports.tsx`. |
| `src/embed/EmbeddedKanbanBoard.tsx` | Props-driven, Router-free Kanban board shared by standalone `BoardView` and embedding hosts. |
| `src/embed/KanbanExtensionSlots.ts` | Optional host render slots (`cardHeader`, `cardBadges`, `cardFooter`, `columnHeader`). |
| `src/embed/boardSchemaAdapters.ts` | Adapters mapping loose host board/card objects onto `BoardMeta` / `CardView`. |
| `src/embed/boardViews.ts` | Pure sorting and per-column grouping projections for code-defined views. |
| `src/embed/useBoardView.ts` | Per-namespace + board local-storage persistence for active view and collapsed groups. |
| `src/embed/useKanbanCommandClient.ts` | Injectable read-only command/query client hook for embedding hosts. |
| `src/components/BoardSwitcher.tsx` | Collapsible left sidebar listing boards. |
| `src/components/BoardView.tsx` | Thin standalone adapter wrapping `EmbeddedKanbanBoard` with React Router + SWR. |
| `src/components/StatusColumn.tsx` | One status column with optional subgroup headers and distinct-card counts. |
| `src/components/CardSummary.tsx` | Uniform-height card preview using `FitText` + fixed preview-field rows. |
| `src/components/FitText.tsx` | Binary-search title fitter inside a fixed 2-line slot. |
| `src/components/CardDetail.tsx` | Responsive docked/drawer detail panel with resizable width, fields, comments, and timeline. |
| `src/components/EventTimeline.tsx` | Collapsible chronological event history. |
| `src/components/FieldValue.tsx` | URL linkification + hover copy button. |
| `src/components/XPostEmbed.tsx` | Bounded native X post embed widget with retry and fallback link. |
| `src/lib/xEmbed.ts` | Strict HTTPS `x.com`/`twitter.com` status URL / numeric ID validation + `widgets.js` loader. |
| `src/lib/cn.ts` | `clsx + tailwind-merge` utility. |
| `src/index.css` | Tailwind directives + dark-theme scrollbar/native control styles. |
| `tailwind.config.ts` | Themeable `k*` color token vocabulary (`kbg`, `ksurface`, `kborder`, `kfg`, `kaccent`, ...). |

## How to run & test

| mode | command | port |
|---|---|---|
| Dev (host, HMR) | `make dev-frontend` (or `cd frontend && npm run dev`) | 4321 |
| Prod-shaped (host) | `npm run build && npm run preview` | 4321 |
| Prod-shaped (compose) | `make up` | 4321 |
| Type-check | `cd frontend && npm run lint` | — |
| Vitest specs | `cd frontend && npm test` (runs `../tests/**/*.tsx`) | — |

In dev mode, Vite proxies `/api/*` to the backend on `:8765` (`vite.config.ts`).
In prod (`vite preview`), `VITE_BACKEND_URL` is baked into the bundle at build time.

## Board presentation

`BoardMeta.presentation` comes from the Python schema's `KANBAN_PRESENTATION`.
`EmbeddedKanbanBoard` owns the shared view switcher; `useBoardView` persists
local view/collapse preferences per `preferenceNamespace` + board. `boardViews`
creates sorted/grouped projections without changing card identity.
`StatusColumn` counts distinct cards even when an array-valued group shows one
card in multiple subgroups.

`CardDetail` receives field renderers and view-specific visibility. `XPostEmbed`
uses X's native SDK only for a selected valid source property, retaining a
source link on failure. Keep URL validation, fixed script origin, timeout/retry
and selection cleanup. Do not inject provider HTML or enable arbitrary iframe
URLs. See the root `README.md` for supported Python options and the embed
library notes.

## When to change what

| change | edit |
|---|---|
| Backend response shape | edit backend → `make gen-types` → `npm run lint && npm test` |
| Shared board/card behavior | `src/embed/*` or leaf `src/components/*` (benefits both standalone and hosts) |
| Theme colors | use `k*` tokens in `tailwind.config.ts` — never hardcode hex in components |
| Public host export surface | `src/packageExports.ts` + update `tests/test_frontend_package_exports.tsx` |

See [`../src/kanban_backend/AGENTS.md`](../src/kanban_backend/AGENTS.md) for
the API this frontend consumes.
