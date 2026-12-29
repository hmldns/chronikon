"""Repository tests against an in-memory Mongo (mongomock-motor).

Covers the full read/write loop: upsert meta, append events, fetch state
back, list all card states.
"""
from __future__ import annotations
from datetime import datetime, timezone

import pytest
from mongomock_motor import AsyncMongoMockClient

from kanban_shared import (
    BoardMeta,
    CardCreated,
    CardFieldUpdated,
    CardStatusChanged,
)
from kanban_shared import (
    AsyncRepository as Repository,
    BoardNotInitialized,
    CardNotFound,
)


@pytest.fixture
def collection():
    client = AsyncMongoMockClient()
    return client["test_db"]["invoice"]


@pytest.fixture
def repo(collection):
    return Repository(collection)


@pytest.fixture
def invoice_meta() -> BoardMeta:
    return BoardMeta(
        name="invoice",
        json_schema={"type": "object", "properties": {}, "required": []},
        statuses=["todo", "in_progress", "done"],
    )


class TestMeta:
    async def test_missing_meta_raises(self, repo):
        with pytest.raises(BoardNotInitialized, match="no _meta"):
            await repo.get_meta()

    async def test_upsert_and_read_back(self, repo, invoice_meta):
        await repo.upsert_meta(invoice_meta)
        got = await repo.get_meta()
        assert got.name == "invoice"
        assert got.statuses == ["todo", "in_progress", "done"]
        assert got.version == 1

    async def test_re_upsert_overwrites(self, repo, invoice_meta):
        await repo.upsert_meta(invoice_meta)
        bumped = invoice_meta.model_copy(update={"version": 5})
        await repo.upsert_meta(bumped)
        got = await repo.get_meta()
        assert got.version == 5


class TestEvents:
    async def test_card_not_found(self, repo):
        with pytest.raises(CardNotFound):
            await repo.get_card_state("does-not-exist")

    async def test_append_then_fetch(self, repo):
        ts = datetime(2026, 6, 1, tzinfo=timezone.utc)
        ev = CardCreated(
            card_id="c1",
            fields={"client": "acme", "hours": 10},
            initial_status="todo",
            actor="test",
            ts=ts,
        )
        await repo.append_event(ev)
        state = await repo.get_card_state("c1")
        assert state.card_id == "c1"
        assert state.fields == {"client": "acme", "hours": 10}
        assert state.status == "todo"

    async def test_multi_event_lifecycle(self, repo):
        ts0 = datetime(2026, 6, 1, 0, 0, 0, tzinfo=timezone.utc)
        ts1 = datetime(2026, 6, 1, 0, 1, 0, tzinfo=timezone.utc)
        ts2 = datetime(2026, 6, 1, 0, 2, 0, tzinfo=timezone.utc)
        await repo.append_events([
            CardCreated(card_id="c1", fields={"a": 1}, initial_status="todo", ts=ts0),
            CardFieldUpdated(card_id="c1", fields={"b": 2}, ts=ts1),
            CardStatusChanged(
                card_id="c1", from_status="todo", to_status="done", ts=ts2
            ),
        ])
        state = await repo.get_card_state("c1")
        assert state.fields == {"a": 1, "b": 2}
        assert state.status == "done"
        assert state.created_at == ts0
        assert state.updated_at == ts2

    async def test_list_all_card_states_groups_by_card_id(self, repo):
        ts = datetime(2026, 6, 1, tzinfo=timezone.utc)
        await repo.append_events([
            CardCreated(card_id="c1", fields={"x": 1}, ts=ts),
            CardCreated(card_id="c2", fields={"x": 2}, ts=ts),
            CardFieldUpdated(card_id="c1", fields={"y": 10}, ts=ts),
        ])
        states = await repo.list_all_card_states()
        assert {s.card_id for s in states} == {"c1", "c2"}
        c1 = next(s for s in states if s.card_id == "c1")
        assert c1.fields == {"x": 1, "y": 10}
