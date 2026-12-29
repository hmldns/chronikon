"""MongoDB storage adapter implementing the shared board store & repository protocols.

Two parallel classes — same method names, same semantics — one for sync
clients (pymongo) and one for async (Motor). The parse+fold logic is shared
via ``_fold_event_docs`` so consumers cannot drift.

The collection layout each class expects:
  - one singleton ``_id == META_DOC_ID`` document carrying ``BoardMeta``
  - one singleton ``_id == COUNTER_DOC_ID`` document holding the atomic sequence
  - many event documents (``_doc_type == "event"``) — see ``kanban_shared.events``

Mongo queries sort by ``[("ts", 1), ("_id", 1)]`` for deterministic replay
when multiple events share the same timestamp.
"""
from __future__ import annotations
from collections import defaultdict
from contextlib import asynccontextmanager, contextmanager
from typing import Any, Callable, Iterable

from .aggregation import fold
from .card_state import CardState
from .events import _EventBase, event_to_doc, parse_event
from .meta import META_DOC_ID, BoardMeta, meta_to_doc, parse_meta
from .storage import BoardSummaryRecord, format_card_number


class BoardNotInitialized(Exception):
    """Raised when a Repository starts up but the board has no
    ``_meta`` document. Cure: ``kanban schema register`` or ``provision_board``."""


class CardNotFound(Exception):
    """Raised by ``get_card_state`` when no events exist for the card_id."""


COUNTER_DOC_ID = "_counter"
"""Singleton document id used inside each collection to hold the atomic
card-number sequence. Lives alongside ``_meta`` and the event documents,
discriminated by ``_doc_type``."""

_EVENT_SORT = [("ts", 1), ("_id", 1)]


# ─── Pure helpers (used by both sync and async classes) ──────────────────


def _fold_event_docs(docs: Iterable[dict]) -> list[CardState]:
    """Parse a stream of event docs, group by card_id, fold each."""
    by_card: dict[str, list[_EventBase]] = defaultdict(list)
    for doc in docs:
        ev = parse_event(doc)
        by_card[ev.card_id].append(ev)
    out: list[CardState] = []
    for events in by_card.values():
        try:
            out.append(fold(events))
        except ValueError:
            continue
    return out


def _fold_one_card(docs: Iterable[dict], card_id: str) -> CardState:
    events = [parse_event(d) for d in docs]
    if not events:
        raise CardNotFound(f"card {card_id!r} has no events")
    return fold(events)


# ─── Sync repository (pymongo) ───────────────────────────────────────────


class SyncRepository:
    """pymongo-backed per-board repository implementing ``SyncBoardRepository``."""

    def __init__(self, collection: Any, *, board_name: str | None = None) -> None:
        self.collection: Any = collection
        self._board_name = board_name

    @property
    def board_name(self) -> str:
        return self._board_name or getattr(self.collection, "name", "")

    @contextmanager
    def write_transaction(self):
        yield

    # ─── Meta ───────────────────────────────────────────────────────────

    def get_meta(self) -> BoardMeta:
        doc = self.collection.find_one({"_id": META_DOC_ID})
        if doc is None:
            raise BoardNotInitialized(
                f"collection {self.board_name!r} has no _meta document; "
                f"run `kanban schema register <file.py> --collection "
                f"{self.board_name}` first"
            )
        return parse_meta(doc)

    def upsert_meta(self, meta: BoardMeta) -> None:
        self.collection.replace_one(
            {"_id": META_DOC_ID}, meta_to_doc(meta), upsert=True
        )

    # ─── Events ─────────────────────────────────────────────────────────

    def append_event(self, event: _EventBase) -> None:
        self.collection.insert_one(event_to_doc(event))

    def append_events(self, events: Iterable[_EventBase]) -> None:
        docs = [event_to_doc(e) for e in events]
        if docs:
            self.collection.insert_many(docs)

    def get_card_events(self, card_id: str) -> list[_EventBase]:
        cursor = self.collection.find(
            {"_doc_type": "event", "card_id": card_id}
        ).sort(_EVENT_SORT)
        return [parse_event(doc) for doc in cursor]

    def list_events(
        self,
        *,
        card_id: str | None = None,
        limit: int | None = None,
    ) -> list[_EventBase]:
        q: dict[str, Any] = {"_doc_type": "event"}
        if card_id is not None:
            q["card_id"] = card_id
        cursor = self.collection.find(q).sort(_EVENT_SORT)
        if limit is not None:
            cursor = cursor.limit(limit)
        return [parse_event(doc) for doc in cursor]

    def get_card_state(self, card_id: str) -> CardState:
        cursor = self.collection.find(
            {"_doc_type": "event", "card_id": card_id}
        ).sort(_EVENT_SORT)
        return _fold_one_card(list(cursor), card_id)

    def resolve_card_id(self, handle: str) -> str | None:
        if self.collection.find_one({"_doc_type": "event", "card_id": handle}) is not None:
            return handle
        doc = self.collection.find_one(
            {"_doc_type": "event", "type": "created", "card_number": handle}
        )
        if doc is not None:
            return str(doc["card_id"])
        return None

    def list_all_card_states(self) -> list[CardState]:
        cursor = self.collection.find({"_doc_type": "event"}).sort(_EVENT_SORT)
        return _fold_event_docs(cursor)

    # ─── Atomic card-number counter ─────────────────────────────────────

    def allocate_card_number(self, namespace: str, padding: int = 3) -> str:
        from pymongo import ReturnDocument
        doc = self.collection.find_one_and_update(
            {"_id": COUNTER_DOC_ID},
            {
                "$inc": {"current": 1},
                "$setOnInsert": {
                    "_doc_type": "counter",
                    "namespace": namespace,
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return format_card_number(namespace, int(doc["current"]), padding)

    def ensure_counter_at_least(self, namespace: str, minimum: int) -> int:
        from pymongo import ReturnDocument
        self.collection.update_one(
            {"_id": COUNTER_DOC_ID},
            {
                "$setOnInsert": {
                    "_doc_type": "counter",
                    "namespace": namespace,
                    "current": 0,
                }
            },
            upsert=True,
        )
        if minimum > 0:
            doc = self.collection.find_one_and_update(
                {"_id": COUNTER_DOC_ID},
                {"$max": {"current": int(minimum)}},
                return_document=ReturnDocument.AFTER,
            )
            return int(doc["current"])
        doc = self.collection.find_one({"_id": COUNTER_DOC_ID})
        return int(doc["current"]) if doc else 0


# ─── Async repository (Motor) ────────────────────────────────────────────


class AsyncRepository:
    """Motor-backed per-board repository implementing ``AsyncBoardRepository``."""

    def __init__(
        self, collection_or_factory: Any, *, board_name: str | None = None
    ) -> None:
        self._board_name = board_name
        if callable(collection_or_factory) and not _looks_like_collection(
            collection_or_factory
        ):
            self._factory: Callable | None = collection_or_factory
            self._collection: Any = None
        else:
            self._factory = None
            self._collection = collection_or_factory

    @property
    def collection(self) -> Any:
        if self._collection is None:
            assert self._factory is not None
            self._collection = self._factory()
        return self._collection

    @property
    def board_name(self) -> str:
        return self._board_name or getattr(self.collection, "name", "")

    @asynccontextmanager
    async def write_transaction(self):
        yield

    # ─── Meta ───────────────────────────────────────────────────────────

    async def get_meta(self) -> BoardMeta:
        doc = await self.collection.find_one({"_id": META_DOC_ID})
        if doc is None:
            raise BoardNotInitialized(
                f"collection {self.board_name!r} has no _meta document; "
                f"run `kanban schema register <file.py> --collection "
                f"{self.board_name}` first"
            )
        return parse_meta(doc)

    async def upsert_meta(self, meta: BoardMeta) -> None:
        await self.collection.replace_one(
            {"_id": META_DOC_ID}, meta_to_doc(meta), upsert=True
        )

    # ─── Events ─────────────────────────────────────────────────────────

    async def append_event(self, event: _EventBase) -> None:
        await self.collection.insert_one(event_to_doc(event))

    async def append_events(self, events: Iterable[_EventBase]) -> None:
        docs = [event_to_doc(e) for e in events]
        if docs:
            await self.collection.insert_many(docs)

    async def get_card_events(self, card_id: str) -> list[_EventBase]:
        cursor = self.collection.find(
            {"_doc_type": "event", "card_id": card_id}
        ).sort(_EVENT_SORT)
        return [parse_event(doc) async for doc in cursor]

    async def list_events(
        self,
        *,
        card_id: str | None = None,
        limit: int | None = None,
    ) -> list[_EventBase]:
        q: dict[str, Any] = {"_doc_type": "event"}
        if card_id is not None:
            q["card_id"] = card_id
        cursor = self.collection.find(q).sort(_EVENT_SORT)
        if limit is not None:
            cursor = cursor.limit(limit)
        return [parse_event(doc) async for doc in cursor]

    async def get_card_state(self, card_id: str) -> CardState:
        cursor = self.collection.find(
            {"_doc_type": "event", "card_id": card_id}
        ).sort(_EVENT_SORT)
        docs = [doc async for doc in cursor]
        return _fold_one_card(docs, card_id)

    async def resolve_card_id(self, handle: str) -> str | None:
        if (
            await self.collection.find_one({"_doc_type": "event", "card_id": handle})
            is not None
        ):
            return handle
        doc = await self.collection.find_one(
            {"_doc_type": "event", "type": "created", "card_number": handle}
        )
        if doc is not None:
            return str(doc["card_id"])
        return None

    async def list_all_card_states(self) -> list[CardState]:
        cursor = self.collection.find({"_doc_type": "event"}).sort(_EVENT_SORT)
        docs = [doc async for doc in cursor]
        return _fold_event_docs(docs)

    # ─── Atomic card-number counter ─────────────────────────────────────

    async def allocate_card_number(self, namespace: str, padding: int = 3) -> str:
        from pymongo import ReturnDocument
        doc = await self.collection.find_one_and_update(
            {"_id": COUNTER_DOC_ID},
            {
                "$inc": {"current": 1},
                "$setOnInsert": {
                    "_doc_type": "counter",
                    "namespace": namespace,
                },
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return format_card_number(namespace, int(doc["current"]), padding)

    async def ensure_counter_at_least(self, namespace: str, minimum: int) -> int:
        from pymongo import ReturnDocument
        await self.collection.update_one(
            {"_id": COUNTER_DOC_ID},
            {
                "$setOnInsert": {
                    "_doc_type": "counter",
                    "namespace": namespace,
                    "current": 0,
                }
            },
            upsert=True,
        )
        if minimum > 0:
            doc = await self.collection.find_one_and_update(
                {"_id": COUNTER_DOC_ID},
                {"$max": {"current": int(minimum)}},
                return_document=ReturnDocument.AFTER,
            )
            return int(doc["current"])
        doc = await self.collection.find_one({"_id": COUNTER_DOC_ID})
        return int(doc["current"]) if doc else 0


# ─── Mongo BoardStore adapters (discovery + provisioning) ────────────────


def _identity_collection(board: str) -> str:
    return board


class MongoSyncBoardStore:
    """Sync multi-board MongoDB store implementing ``SyncBoardStore``."""

    def __init__(
        self,
        db: Any,
        *,
        collection_for: Callable[[str], str] = _identity_collection,
        client: Any | None = None,
    ) -> None:
        self.db = db
        self._collection_for = collection_for
        self._client = client

    def board(self, name: str) -> SyncRepository:
        return SyncRepository(self.db[self._collection_for(name)], board_name=name)

    def board_exists(self, board: str) -> bool:
        coll = self.db[self._collection_for(board)]
        return coll.find_one({"_id": META_DOC_ID}) is not None

    def list_boards(self) -> list[BoardSummaryRecord]:
        out: list[BoardSummaryRecord] = []
        for cname in sorted(self.db.list_collection_names()):
            coll = self.db[cname]
            meta_doc = coll.find_one({"_id": META_DOC_ID})
            if meta_doc is None:
                continue
            try:
                meta = parse_meta(meta_doc)
            except Exception:
                continue
            if self._collection_for(meta.name) != cname:
                continue
            event_count = coll.count_documents({"_doc_type": "event"})
            card_ids = coll.distinct("card_id", {"_doc_type": "event"})
            out.append(
                BoardSummaryRecord(
                    name=meta.name,
                    version=meta.version,
                    card_count=len(card_ids),
                    event_count=event_count,
                    statuses=meta.statuses,
                    preview_fields=meta.preview_fields,
                    registered_at=meta.registered_at,
                )
            )
        out.sort(key=lambda b: b.name)
        return out

    def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta:
        repo = self.board(meta.name)
        repo.upsert_meta(meta)
        repo.ensure_counter_at_least(meta.card_number_prefix, counter_floor)
        return meta

    def close(self) -> None:
        if self._client is not None:
            self._client.close()


class MongoAsyncBoardStore:
    """Async multi-board MongoDB store implementing ``AsyncBoardStore``."""

    def __init__(
        self,
        db: Any,
        *,
        collection_for: Callable[[str], str] = _identity_collection,
        client: Any | None = None,
    ) -> None:
        self.db = db
        self._collection_for = collection_for
        self._client = client

    def board(self, name: str) -> AsyncRepository:
        return AsyncRepository(self.db[self._collection_for(name)], board_name=name)

    async def board_exists(self, board: str) -> bool:
        coll = self.db[self._collection_for(board)]
        return await coll.find_one({"_id": META_DOC_ID}) is not None

    async def list_boards(self) -> list[BoardSummaryRecord]:
        out: list[BoardSummaryRecord] = []
        for cname in await self.db.list_collection_names():
            coll = self.db[cname]
            meta_doc = await coll.find_one({"_id": META_DOC_ID})
            if meta_doc is None:
                continue
            try:
                meta = parse_meta(meta_doc)
            except Exception:
                continue
            if self._collection_for(meta.name) != cname:
                continue
            event_count = await coll.count_documents({"_doc_type": "event"})
            card_ids = await coll.distinct("card_id", {"_doc_type": "event"})
            out.append(
                BoardSummaryRecord(
                    name=meta.name,
                    version=meta.version,
                    card_count=len(card_ids),
                    event_count=event_count,
                    statuses=meta.statuses,
                    preview_fields=meta.preview_fields,
                    registered_at=meta.registered_at,
                )
            )
        out.sort(key=lambda b: b.name)
        return out

    async def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta:
        repo = self.board(meta.name)
        await repo.upsert_meta(meta)
        await repo.ensure_counter_at_least(meta.card_number_prefix, counter_floor)
        return meta

    async def close(self) -> None:
        if self._client is not None:
            self._client.close()


def _looks_like_collection(obj: Any) -> bool:
    """Heuristic: a collection-like object has ``.find`` and ``.find_one``."""
    return hasattr(obj, "find") and hasattr(obj, "find_one")
