# `kanban_cli` — Click + Rich CLI (`chronikon` / `kanban`)

First-class CLI for local SQLite, remote HTTP, and hosted MongoDB. Shares the
layered config resolver (`CLI flags > env > CWD .chronikon.toml > ~/.config/chronikon/config.toml`).

## Command groups

- `card {list, search, get, create, update, move, comment, archive, delete, history}` — works identically across local SQLite, HTTP, and Mongo via `ChronikonClient`.
- `board {list, show}` — discovery and schema viewing.
- `schema {register, show, diff}` — Pydantic schema registration/diffing (supports `KANBAN_*` and `CHRONIKON_*` constants including `NUMBER_PREFIX` / `NUMBER_PADDING`).
- `inspect {collections, cards, events}` — storage-agnostic inspection via `SyncBoardStore`.
- `probe <board> <tool> [args...]` — spawns stdio MCP (HTTP or local mode) and invokes one tool (`mcp` lazily imported).

## Exit codes

| code | meaning |
|---|---|
| `0` | success |
| `2` | usage or configuration error (`ConfigError`) |
| `3` | board or card not found |
| `4` | validation / unknown field / invalid status error |
| `5` | FSM transition conflict |
| `6` | permission / auth denied |
