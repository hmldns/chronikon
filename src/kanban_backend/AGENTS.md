# `kanban_backend` — composable FastAPI command + query API

Serves `/api/*` via `CommandService` (writes) and `QueryService` (reads) over
any `AsyncBoardStore` (MongoDB or SQLite).

## Composable host embedding (`router.py`, `routes/commands.py`, `routes/queries.py`)

`KanbanRouterDeps` accepts:
- `get_store` (storage-agnostic `Request -> AsyncBoardStore`), or legacy `get_db` + `collection_for` (wrapped in `MongoAsyncBoardStore`).
- `authorize` (write auth -> actor) and optional `authorize_read` (read auth -> actor).
- `check_board_access(actor, board, "read"|"write") -> bool` enforced on writes, reads, and `GET /api/boards` discovery (`CHRONIKON_ALLOWED_BOARDS` / `KANBAN_ALLOWED_BOARDS` supported in standalone mode).

`provision_board(db_or_store, meta, ...)` accepts either an `AsyncBoardStore` or a Motor DB.

After changing response models or route signatures, run `make gen-types` and `make test-frontend`.
