# `kanban_shared` — models, config, storage protocols & adapters

Single point of truth for domain data shapes, pure event replay/filtering,
layered configuration, storage protocols, and the MongoDB & SQLite adapters.

## Module roles

| file | role |
|---|---|
| `events.py` | Pydantic discriminated union of all event types (`CardCreated`, `CardFieldUpdated`, `CardStatusChanged`, `CardCommented`, `CardLinked`, `CardArchived`, `CardDeleted`). |
| `meta.py` | `BoardMeta` (schema, statuses, transitions, preview fields, presentation, `number_prefix`, `number_padding`). |
| `presentation.py` | `BoardPresentation`, `BoardView`, `ColumnView`, `FieldPresentation`. |
| `card_state.py` | `CardState`, `CardComment`, `CardLink`. |
| `aggregation.py` | `fold(events) -> CardState`. Pure and deterministic. |
| `filters.py` | `card_matches`, `filter_cards` (field operators + text `search`). Shared across SDK, CLI, HTTP, and MCP. |
| `schema_model.py` | Runtime Pydantic model reconstruction from stored JSON Schema. |
| `links.py` | Public dashboard card URL helpers (`KANBAN_PUBLIC_URL` / `CHRONIKON_PUBLIC_URL`). |
| `storage.py` | Pure storage protocols (`SyncBoardStore`, `AsyncBoardStore`, `SyncBoardRepository`, `AsyncBoardRepository`, `BoardSummaryRecord`) and number format/parse helpers. |
| `sqlite_store.py` | Stdlib `sqlite3` adapter: private multi-board DB (`0700`/`0600`), WAL + `BEGIN IMMEDIATE` retry, migrations, deterministic `(ts, seq)` ordering. |
| `repository.py` | MongoDB adapter (`MongoSyncBoardStore`, `MongoAsyncBoardStore`, `SyncRepository`, `AsyncRepository`) with `[("ts", 1), ("_id", 1)]` ordering. |
| `db.py` | MongoDB connection helpers + Docker container autodiscovery (lazy-imports pymongo/motor). |
| `config.py` | Layered stdlib `tomllib` config resolver (`CLI/SDK > env > CWD .chronikon.toml > ~/.config/chronikon/config.toml`). |

## Don't

- Don't add top-level imports of `pymongo`, `motor`, `fastapi`, `httpx`, `mcp`,
  or `click` here — base `chronikon` must import cleanly with only `pydantic`.
- Don't query Mongo or SQLite directly outside `repository.py` / `sqlite_store.py`.
