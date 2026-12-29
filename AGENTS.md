# chronikon — navigation for agents and humans

A schema-driven, event-sourced work chronicle and kanban engine. **Append-only
events** are the system of record (`fold()` replays history into current state;
Kanban is one projection). **Storage protocols** (`BoardStore` /
`BoardRepository`) support both **local SQLite** (stdlib `sqlite3`, zero
Docker, ARM64 friendly) and **hosted MongoDB**, feeding **one application
core** (`CommandService` + `QueryService`), **one layered config resolver**
(CLI/SDK > env > CWD `.chronikon.toml` > `~/.config/chronikon/config.toml`),
and **four consumer surfaces** (Python SDK, Click CLI, FastAPI HTTP API,
stdio MCP server, plus the standalone/embeddable React dashboard).

## How other projects consume this

Four supported integration modes:

1. **Embedded Python SDK (`pip install chronikon`)** — base install needs only
   `pydantic`. Call `chronikon.open_local()` for a private local SQLite DB or
   `chronikon.connect_http(...)` (`chronikon[http]`) for remote HTTP servers.
2. **CLI / local or HTTP MCP** — `chronikon` (`[cli]`) and `chronikon-mcp`
   (`[mcp]`), configured via CLI flags, `CHRONIKON_*`/`KANBAN_*` env vars,
   project CWD `.chronikon.toml`, or global `~/.config/chronikon/config.toml`.
3. **Compose `include:` or external `kanban-data` network** — hosted Mongo +
   backend + React dashboard via `compose.yaml`. Override `KANBAN_DB_NAME` (or
   `CHRONIKON_DB_NAME`) explicitly if the parent fleet uses its own database.
4. **In-process FastAPI + React embedding** — mount
   `kanban_backend.router.build_kanban_router(deps)` with host DB/store, auth,
   and `check_board_access`; import `EmbeddedKanbanBoard` from
   `frontend/src/packageExports.ts`.

## Layout (top-level)

| path | what's there | own AGENTS.md |
|---|---|---|
| `src/chronikon/`     | Public Python SDK (`open_local`, `connect_http`, `from_store`, `from_config`) & top-level exports. | — |
| `src/kanban_shared/` | Pure models, `fold()`, `filters`, `config.py` (layered TOML/env), storage protocols, Mongo & SQLite adapters. | [src/kanban_shared/AGENTS.md](src/kanban_shared/AGENTS.md) |
| `src/kanban_core/`   | Single source of application logic: `CommandService`, `QueryService`, `CardResult`, `CommandError` hierarchy. | [src/kanban_core/AGENTS.md](src/kanban_core/AGENTS.md) |
| `src/kanban_backend/`| Composable FastAPI command + query API (`/api/*`), board-scoped auth, `build_kanban_router`, `provision_board`. | [src/kanban_backend/AGENTS.md](src/kanban_backend/AGENTS.md) |
| `src/kanban_mcp/`    | Per-board stdio MCP server (`chronikon-mcp` / `kanban-mcp`): HTTP default or explicit local SQLite via `CommandService`/`QueryService`. | [src/kanban_mcp/AGENTS.md](src/kanban_mcp/AGENTS.md) |
| `src/kanban_cli/`    | Click + Rich CLI (`chronikon` / `kanban`): `card`, `board`, `schema`, `inspect`, `probe`, stable exit codes. | [src/kanban_cli/AGENTS.md](src/kanban_cli/AGENTS.md) |
| `frontend/`          | React + Vite + Tailwind standalone SPA + embeddable package (`chronikon-frontend`). TS types generated from OpenAPI. | [frontend/AGENTS.md](frontend/AGENTS.md) |
| `tests/`             | pytest (Mongo + SQLite contract matrix, concurrency, SDK, CLI, MCP, auth, consumer validation) + Vitest (`.tsx`). | [tests/AGENTS.md](tests/AGENTS.md) |
| `examples/`          | Generic reference board schemas. | [examples/AGENTS.md](examples/AGENTS.md) |
| `e2e/`               | Self-contained Docker Compose end-to-end verification stack. | [e2e/README.md](e2e/README.md) |
| `tools/`             | Build/codegen scripts (`dump_openapi.py`). | [tools/AGENTS.md](tools/AGENTS.md) |
| `.github/workflows/` | CI matrix (`ci.yml`) and PyPI OIDC Trusted Publishing (`release.yml`). | — |

## Core invariants

- **Data shape & storage protocols live only in `src/kanban_shared/`.** Never
  write raw Mongo or SQLite queries in routers, CLI, or MCP handlers.
- **Base install stays lightweight.** `import chronikon` requires only
  `pydantic` + Python stdlib (`sqlite3`, `tomllib`). Keep `pymongo`/`motor`,
  `fastapi`/`uvicorn`, `httpx`, `mcp`, and `click`/`rich` strictly lazy or
  scoped to their optional extras.
- **Write & read rules live only in `src/kanban_core/`.** Validation,
  `dedupe_on`, FSM transitions, atomic card numbering, handle resolution,
  historical imports, and board-access checks belong in `CommandService` and
  `QueryService`.
- **Database drivers stay out of MCP tool handlers.** `kanban_mcp/tools.py`
  talks strictly through `BoardOperations` (`KanbanApiClient` for HTTP or
  `LocalBoardClient` wrapping `CommandService`/`QueryService`).
- **No silent storage mode switches.** Local SQLite and hosted Mongo are
  explicit modes. Ambiguous dual configuration fails fast with `ConfigError`.
- **Never commit inline secrets in project `.chronikon.toml`.** Local CWD
  config rejects raw tokens; use `token_env`, `token_file`, or env vars.
- **Keep OpenAPI and frontend TS types in lockstep.** After changing backend
  routes or response models, run `make gen-types` and `make test-frontend`.
- **Event-sourced deletion (no physical drops).** Emit `CardDeleted`; never
  delete underlying event rows/documents.

## Common commands

```bash
make install          # uv sync --extra test
make test             # full pytest suite (Mongo + SQLite contracts + concurrency)
make test-frontend    # tsc --noEmit + Vitest (.tsx specs)
make gen-types        # dump OpenAPI -> frontend/src/types/api.ts
make build-dist       # uv build (wheel + sdist into dist/)
make up               # docker compose up -d (mongo + backend + frontend)
```
