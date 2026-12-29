# `tests/` — pytest + Vitest

This directory holds both the Python test suite (`*.py`, run by `pytest`) and
the frontend component/package tests (`*.tsx`, run by Vitest from `frontend/`).

## Python suite (pytest)

| file | what | needs |
|---|---|---|
| `test_aggregation.py` | `fold(events) → CardState`. Pure. | nothing |
| `test_events.py` | Event serialization round-trip. Pure. | nothing |
| `test_meta.py` | `BoardMeta` validation, FSM helper, doc round-trip. Pure. | nothing |
| `test_presentation.py` | `BoardPresentation` validation, CLI registration/diff of `KANBAN_PRESENTATION`. | mongomock |
| `test_filters.py` | Filter language (`__contains`, `__gte`, `__in`, ...). Pure. | nothing |
| `test_schema_loader.py` | JSON Schema → Pydantic model reconstruction (`kanban_shared.schema_model`). Pure. | nothing |
| `test_repository.py` | `SyncRepository` / `AsyncRepository` against in-memory Mongo. | mongomock / mongomock-motor |
| `test_card_number.py` | Atomic `<BOARD>-NNN` counter, `card_url`, `dedupe_on`, `find_cards`. | mongomock-motor |
| `test_deletion.py` | Event-sourced `CardDeleted` fold, filter flags, idempotent `delete_card`. | mongomock-motor |
| `test_mcp_tools.py` | FastMCP tool handlers over in-process ASGI HTTP client. | mongomock-motor |
| `test_backend_api.py` | FastAPI read/root routes via httpx `ASGITransport`. | mongomock-motor |
| `test_command_boundary.py` | Full MCP → HTTP API → `CommandService` → Mongo parity, bearer auth, idempotency, standalone vs embedded namespacing, optional live-Mongo `@integration`. | mongomock-motor (+ optional live Mongo) |
| `test_storage_contracts.py` | Parametrized Mongo + SQLite contract suite: discovery, isolation, equal-timestamp ordering, `I-7` prefix/gaps, `QueryService` board scoping, SQLite `0600` perms, migrations, async + multi-thread + multi-process concurrent writers. | mongomock-motor + stdlib sqlite3 |
| `test_config_and_sdk.py` | Layered config precedence (global/CWD/env/CLI), CWD raw-token rejection, ambiguity fail-fast, 4-mode SDK parity (`sqlite`, `mongo`, `http_sqlite`, `http_mongo`). | mongomock-motor + stdlib sqlite3 |
| `test_cli_mcp_auth.py` | First-class CLI `card`/`board` commands, stable exit codes (`0,2,3,4,5,6`), HTTP board-scoped read/write/discovery auth, local CWD-configured MCP, 4-surface lifecycle parity. | stdlib sqlite3 |
| `test_consumer_issue_inbox.py` | External local issue-inbox consumer validation (`I-7` numbers, reserved gaps, legacy ID lookup, historical timestamps/notes, dry-run/backup/repeatable import, JSON CLI). | stdlib sqlite3 |
| `test_cli.py` | Click `schema`, `inspect`, and `probe` commands via `CliRunner`. | mongomock |

## Frontend suite (Vitest)

Configured by `frontend/vitest.config.ts` (`include: ["../tests/**/*.tsx"]`).

| file | what |
|---|---|
| `test_frontend_package_exports.tsx` | Public barrel exports, `<EmbeddedKanbanBoard>` smoke render, and `package.json` `exports` surface guard. |
| `test_card_summary.tsx` | Equal-height card summary invariants (`FitText` title + reserved preview rows). |
| `test_board_views.tsx` | Code-defined views, grouping, localStorage persistence, and paginated `api.listCards`. |
| `test_x_embed.tsx` | Native X post embed URL validation, DNT options, retry fallback, and stale-selection cleanup. |

## Conventions

- **Unit vs integration.** Tests requiring a real MongoDB are marked with
  `@pytest.mark.integration` and skip automatically when `KANBAN_MONGO_URL` is
  unset.
- **One assertion focus per test.** Prefer small, focused tests over giant
  multi-behavior tests.
- **Async by default.** `asyncio_mode = "auto"` in `pyproject.toml`, so
  `async def test_*` works without explicit decorators.

## Running

```bash
# Python
make test            # full pytest suite (integration skips without KANBAN_MONGO_URL)
make test-unit       # skips @integration explicitly
make test-cli        # CLI tests only
uv run --extra test pytest -v tests/test_command_boundary.py

# Real-Mongo integration test
KANBAN_MONGO_URL=mongodb://127.0.0.1:27017 \
  uv run --extra test pytest -v -m integration

# Frontend
cd frontend && npm run lint && npm test
```

## When to add what

| change | add a test |
|---|---|
| New event type | `test_aggregation.py` + `test_events.py` |
| New presentation option | `test_presentation.py` + `test_board_views.tsx` |
| New repository method | `test_repository.py` |
| Command logic / auth / embedding router | `test_command_boundary.py` |
| New MCP tool | `test_mcp_tools.py` |
| New FastAPI read route | `test_backend_api.py` |
| New CLI command or flag | `test_cli.py` |
| Frontend barrel / embed / UI invariant | `test_*.tsx` |
