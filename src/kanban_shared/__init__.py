"""kanban_shared — THE shared package. Every consumer talks to MongoDB
through this and only this.

One bus, one device:
    All apps use this package's connection helpers (``db``) and
    repositories (``SyncRepository`` / ``AsyncRepository``) to reach the
    single MongoDB instance configured via env vars. No app opens its
    own connection, no app writes its own event-walk + fold loop. The
    consequence is that a change to event shape, schema validation,
    aggregation rules, or query semantics happens in exactly one place.

Consumer packages:
    kanban_core     — async command service (validation, dedupe, FSM,
                      atomic card numbering) built on AsyncRepository.
    kanban_backend  — FastAPI command + query HTTP API (standalone or
                      mounted into a host app via KanbanRouterDeps).
    kanban_mcp      — per-board stdio MCP server; thin HTTP client of
                      kanban_backend (no direct Mongo access).
    kanban_cli      — Click + Rich CLI for schema registration, Mongo
                      inspection, and MCP probing (SyncRepository).
    (tests)         — unit tests against mongomock; optional integration
                      tests against a live MongoDB.

What lives here:
    events.py       — Pydantic discriminated event union (CardCreated,
                      CardFieldUpdated, etc.) + serialization helpers.
    meta.py         — BoardMeta (the per-board _meta document shape).
    presentation.py — Code-defined views, column grouping, and field
                      renderers validated against BoardMeta.
    card_state.py   — CardState + CardComment + CardLink (the
                      aggregated read model).
    aggregation.py  — fold(events) -> CardState. Pure, deterministic.
    schema_model.py — Runtime Pydantic model reconstruction from stored
                      JSON Schema.
    links.py        — Public dashboard card URL helpers.
    db.py           — Mongo connection helpers (sync + async). Reads
                      KANBAN_MONGO_URL / KANBAN_DB_NAME from env.
    repository.py   — SyncRepository + AsyncRepository. Same surface,
                      different sync/async forms. Both fold via the
                      private ``_fold_event_docs`` helper.

What doesn't live here:
    Mongo schemas for specific boards (those are user-authored
    Pydantic classes registered via the CLI), MCP tool wiring, FastAPI
    routes, the React dashboard, the Click commands. Anything
    consumer-specific.
"""
from .aggregation import fold
from .card_state import CardComment, CardLink, CardState
from .events import (
    CardArchived,
    CardCommented,
    CardCreated,
    CardDeleted,
    CardFieldUpdated,
    CardLinked,
    CardStatusChanged,
    Event,
    event_to_doc,
    parse_event,
)
from .filters import card_matches, filter_cards
from .links import card_url, get_public_url
from .meta import META_DOC_ID, BoardMeta, meta_to_doc, parse_meta
from .presentation import BoardPresentation, BoardView, ColumnView, FieldPresentation
from .repository import (
    COUNTER_DOC_ID,
    AsyncRepository,
    BoardNotInitialized,
    CardNotFound,
    MongoAsyncBoardStore,
    MongoSyncBoardStore,
    SyncRepository,
)
from .schema_model import build_model_from_schema, status_literal
from .sqlite_store import (
    SqliteAsyncBoardRepository,
    SqliteAsyncBoardStore,
    SqliteSyncBoardRepository,
    SqliteSyncBoardStore,
    default_sqlite_path,
)
from .storage import (
    AsyncBoardRepository,
    AsyncBoardStore,
    BoardSummaryRecord,
    SyncBoardRepository,
    SyncBoardStore,
    format_card_number,
    parse_card_number_sequence,
)

__all__ = [
    # models
    "Event",
    "CardCreated",
    "CardFieldUpdated",
    "CardStatusChanged",
    "CardCommented",
    "CardLinked",
    "CardArchived",
    "CardDeleted",
    "BoardMeta",
    "BoardPresentation",
    "BoardView",
    "ColumnView",
    "FieldPresentation",
    "BoardSummaryRecord",
    "CardState",
    "CardComment",
    "CardLink",
    # constants
    "META_DOC_ID",
    "COUNTER_DOC_ID",
    # serialization
    "parse_event",
    "event_to_doc",
    "parse_meta",
    "meta_to_doc",
    # aggregation & filtering
    "fold",
    "card_matches",
    "filter_cards",
    # storage protocols & Mongo adapters
    "SyncBoardRepository",
    "AsyncBoardRepository",
    "SyncBoardStore",
    "AsyncBoardStore",
    "SyncRepository",
    "AsyncRepository",
    "MongoSyncBoardStore",
    "MongoAsyncBoardStore",
    "SqliteSyncBoardStore",
    "SqliteAsyncBoardStore",
    "SqliteSyncBoardRepository",
    "SqliteAsyncBoardRepository",
    "default_sqlite_path",
    "BoardNotInitialized",
    "CardNotFound",
    "format_card_number",
    "parse_card_number_sequence",
    # public-URL helpers (external links to cards)
    "get_public_url",
    "card_url",
    # runtime schema → model reconstruction
    "build_model_from_schema",
    "status_literal",
]
