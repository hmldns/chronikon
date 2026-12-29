# chronikon

A schema-driven, event-sourced work chronicle and kanban engine for AI agents and host applications.

The **append-only event log** is the system of record — `fold()` replays history into current state, and Kanban is one projection alongside timelines, audit trails, and reporting.

- **Lightweight local SQLite OR hosted MongoDB** — run locally on a private SQLite database (stdlib `sqlite3`, zero Docker, ARM64 Linux friendly) or hosted on MongoDB + FastAPI. Both adapters pass the same storage contract suite; local and hosted are explicit modes with no silent switching.
- **Schemas as Pydantic models** — declare card fields, statuses, FSM transitions, custom card numbering (`INVOICE-001` or unpadded `I-7`), preview fields, and named views in Python.
- **Single application core (`CommandService` + `QueryService`)** — validation, `dedupe_on` idempotency, FSM enforcement, atomic numbering, actor attribution, repeatable historical imports, and board-scoped read/write/discovery access controls live in one layer.
- **Three first-class surfaces sharing one layered config (`lib`, `cli`, `mcp`)** — Python SDK (embedded or remote HTTP), `chronikon` Click CLI with stable JSON and exit codes, and `chronikon-mcp` stdio MCP server (HTTP default or explicit local SQLite). All three support global defaults (`~/.config/chronikon/config.toml`) with local CWD overrides (`.chronikon.toml`).
- **Standalone & embeddable React dashboard** — React + Vite + Tailwind UI (`chronikon-frontend`) with code-defined views, grouping, custom property renderers, and extension slots (`EmbeddedKanbanBoard`, `k*` Tailwind design tokens).

## Install

The base package installs only `pydantic` (SQLite store, `fold()`, `CommandService`/`QueryService`, layered config, and embedded Python SDK work out of the box):

```bash
pip install chronikon                 # base: SQLite + Python SDK (pydantic only)
pip install "chronikon[cli]"          # + chronikon CLI
pip install "chronikon[mcp]"          # + chronikon-mcp stdio MCP server
pip install "chronikon[http]"         # + remote HTTP SDK client (httpx)
pip install "chronikon[mongo]"        # + MongoDB adapter (motor + pymongo)
pip install "chronikon[web]"          # + FastAPI command/query server
pip install "chronikon[all]"          # everything
```

## Quick start (local SQLite — no Docker)

### Python SDK

```python
from typing import Annotated
from pydantic import BaseModel, Field
import chronikon


class Issue(BaseModel):
    title: Annotated[str, Field(min_length=1)]
    area: str = "general"


with chronikon.open_local() as client:
    client.provision_board(
        Issue,
        name="issues",
        statuses=["open", "in_progress", "closed"],
        transitions={"open": ["in_progress", "closed"], "in_progress": ["closed"], "closed": []},
        number_prefix="I",
        number_padding=0,
    )
    created = client.create_card("issues", {"title": "Ship local SQLite store"})
    print(created.card_number)  # -> I-1
    client.move_card("issues", "I-1", "in_progress", reason="started")
    state, history = client.get_card("issues", "I-1", include_history=True)
```

For remote servers, swap only the constructor: `chronikon.connect_http("http://127.0.0.1:8765", token=...)` — identical models and `CommandError` exceptions.

### CLI

```bash
chronikon --sqlite ~/.local/share/chronikon/chronikon.db schema register examples/invoice.py --board invoice
chronikon --sqlite ~/.local/share/chronikon/chronikon.db card create -b invoice -f client=acme -f lane=W -f contractor=taylor -f month=2026-04 -f hours=80 --json
chronikon --sqlite ~/.local/share/chronikon/chronikon.db card list -b invoice --json
chronikon --sqlite ~/.local/share/chronikon/chronikon.db card move -b invoice INVOICE-001 in_progress
chronikon --sqlite ~/.local/share/chronikon/chronikon.db card history -b invoice INVOICE-001 --json
```

Stable CLI exit codes: `0` OK, `2` usage/config error, `3` not found, `4` validation error, `5` FSM transition conflict, `6` permission/auth denied.

## Layered configuration (CLI, MCP, and SDK)

Resolution precedence (highest wins):

1. Explicit CLI flags / SDK arguments (`--config`, `--mode`, `--sqlite`, `--api-base-url`, `--api-token`, `--mongo-url`, `--db`, `--actor`)
2. Environment variables (`CHRONIKON_*`, with backward-compatible `KANBAN_*` fallbacks)
3. Project-local CWD config (`.chronikon.toml` or `chronikon.toml`, walking up to `.git`; disable with `--no-local-config` or `CHRONIKON_NO_LOCAL_CONFIG=1`)
4. Global user default (`~/.config/chronikon/config.toml` or `$XDG_CONFIG_HOME/chronikon/config.toml`)
5. Safe defaults (never silently switches an existing Mongo deployment to an empty SQLite file)

```toml
# ~/.config/chronikon/config.toml (global default)
mode = "local"
actor = "human"

[local]
sqlite_path = "~/.local/share/chronikon/chronikon.db"
```

```toml
# <project>/.chronikon.toml (local CWD override — inline secrets are rejected)
default_board = "issues"
allowed_boards = ["issues"]
# Or target a hosted API:
# mode = "http"
# [http]
# base_url = "http://127.0.0.1:8765"
# token_env = "CHRONIKON_API_TOKEN"
```

## Quick start (hosted Docker Compose + React dashboard)

Docker Compose bundles MongoDB 7, the FastAPI command/query API, and the React dashboard:

```bash
make install     # installs uv venv with all extras + test deps
make up          # mongo + backend (:8765) + frontend (:4321)
make cli ARGS="schema register examples/invoice.py --collection invoice"
make cli ARGS="inspect collections"
make dashboard
```

For UI hot reload: `make up-dev`.

## Using from an MCP client

`chronikon-mcp` (and compat alias `kanban-mcp`) supports **HTTP mode** (hosted default) and **explicit local SQLite mode** (via `--mode local --sqlite ...` or CWD/global `.chronikon.toml`). Both enforce `allowed_boards` on reads and writes and keep database drivers out of MCP tool handlers.

```yaml
# Hosted HTTP MCP
mcp_servers:
  chronikon-invoice:
    command: chronikon-mcp
    args: [--board, invoice]
    env:
      CHRONIKON_API_BASE_URL: http://backend:8765
      CHRONIKON_API_TOKEN: ${CHRONIKON_API_TOKEN}
```

```yaml
# Local offline MCP (uses CWD .chronikon.toml / global config, or explicit --sqlite)
mcp_servers:
  chronikon-issues:
    command: chronikon-mcp
    args: [--board, issues, --mode, local]
```

Tools exposed per board: `create_card`, `update_card`, `change_status`, `add_comment`, `archive_card`, `delete_card`, `list_cards`, `find_cards`, `get_card`, and `get_board_schema`.

## Code-defined views and property renderers

Add `KANBAN_PRESENTATION` (or `CHRONIKON_PRESENTATION`) beside the card model and register the Python file as usual. The CLI validates references to statuses/fields, view IDs, supported layouts and renderers before writing metadata. `schema diff` includes presentation changes. This is shared configuration; the UI selects a declared view without editing it.

```python
# For a source schema containing title: str, labels: list[str], source_url: str
KANBAN_PRESENTATION = {
    "default_view": "by-label",
    "views": [
        {"id": "board", "label": "Board"},
        {
            "id": "by-label",
            "label": "Done by label",
            "columns": {"done": {"group_by": "labels", "empty_label": "Unlabeled"}},
            "sort_by": "updated_at",
            "sort_direction": "desc",
        },
    ],
    "fields": {"source_url": {"renderer": "x_post", "label": "X post", "theme": "dark"}},
}
```

- Views currently use the `kanban` layout. Only explicitly configured columns gain subgroups; others remain flat. Scalar or scalar-array fields can group cards; array values show the same card under each distinct group without duplicating events. Empty values remain visible in a last group.
- Totals count unique cards, not appearances. Local storage keeps active view and collapsed groups per namespace + board (`kanban.views.v1:<namespace>:<board>`), with `Use board default` reset.
- `presentation.fields` supports `auto` and `x_post`. Native X embeds use `https://platform.twitter.com/widgets.js` (`twttr.widgets.createTweet`) only for selected cards with valid HTTPS `x.com`/`twitter.com` status URLs or numeric IDs, requesting `dnt: true` and falling back to an ordinary link + Retry control on timeout/failure. No arbitrary HTML or iframe URLs are accepted from card data.
- `EmbeddedKanbanBoard` exposes these same capabilities to every embedding host.

## Embedding in a host application

- **FastAPI (in-process):** mount `kanban_backend.router.build_kanban_router(KanbanRouterDeps(get_store=..., authorize=..., authorize_read=..., check_board_access=...))` (or legacy Mongo `get_db` + `collection_for`) and call `await provision_board(store, meta)`.
- **React (`chronikon-frontend`):** import `EmbeddedKanbanBoard`, `KanbanExtensionSlots`, `toBoardMeta`, `toCardView`, and `useKanbanCommandClient` from `frontend/src/packageExports.ts` and re-theme via the `k*` Tailwind tokens in `frontend/tailwind.config.ts`.

## Local development & testing

```bash
make test             # full pytest suite (Mongo + SQLite contract tests)
make test-frontend    # TypeScript check + Vitest specs
make gen-types        # dump FastAPI OpenAPI -> frontend/src/types/api.ts
make build-dist       # build wheel + sdist into dist/
```

## License

MIT — see [LICENSE](LICENSE).
