# `kanban_mcp` — per-board stdio MCP server (`chronikon-mcp` / `kanban-mcp`)

Spawned by any MCP-compatible client via stdio. Supports two explicit modes
resolved through the shared layered config (`CLI flags > env > CWD .chronikon.toml > global ~/.config/chronikon/config.toml`):

1. **HTTP mode** (hosted default): talks to the backend HTTP API via
   `KanbanApiClient` (`CHRONIKON_API_BASE_URL` / `KANBAN_API_BASE_URL` + optional bearer).
2. **Local SQLite mode** (explicit opt-in via `--mode local` / `--sqlite` /
   config file): talks in-process to `CommandService` + `QueryService` via
   `LocalBoardClient` over a private SQLite store.

Both modes enforce `allowed_boards` on startup and on every read/write call.
**Database drivers stay strictly out of `tools.py` and `client.py`.**

## Files

| file | role |
|---|---|
| `server.py` | CLI args, layered config loading, `build_mcp_server(cfg, board)`, stdio FastMCP runner. |
| `client.py` | `BoardOperations` protocol, `KanbanApiClient` (HTTP), `LocalBoardClient` (in-process `CommandService`/`QueryService`), `KanbanApiError`. |
| `tools.py` | `register_tools(mcp, client, meta, actor)` — registers all 10 tools over `BoardOperations`. |
| `filters.py` | Compat re-export of `kanban_shared.filters`. |
