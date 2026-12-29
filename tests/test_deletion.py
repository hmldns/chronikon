"""Tests for event-sourced deletion.

Deletion is a CardDeleted event appended to the stream, NOT a Mongo
document drop. Default queries exclude deleted cards; include_deleted=True
surfaces them for audit / restore flows.
"""
from __future__ import annotations
import pytest
from mongomock_motor import AsyncMongoMockClient

from kanban_shared import (
    CardCreated,
    CardDeleted,
    CardStatusChanged,
    fold,
)


def _created(card_id="c1", number="INVOICE-001"):
    return CardCreated(
        card_id=card_id,
        card_number=number,
        fields={"client": "acme", "lane": "W"},
        initial_status="todo",
    )


# ─── fold semantics ──────────────────────────────────────────────────────


def test_fold_marks_deleted_after_deletion_event():
    ev_create = _created()
    ev_delete = CardDeleted(card_id="c1", reason="duplicate")
    state = fold([ev_create, ev_delete])
    assert state.deleted is True
    assert state.deleted_reason == "duplicate"
    assert state.deleted_at == ev_delete.ts


def test_fold_state_without_deletion_event_is_not_deleted():
    state = fold([_created()])
    assert state.deleted is False
    assert state.deleted_reason is None
    assert state.deleted_at is None


def test_fold_preserves_history_after_deletion():
    """Status before deletion is preserved; deletion is a separate flag."""
    ev_create = _created()
    ev_status = CardStatusChanged(
        card_id="c1", from_status="todo", to_status="in_progress"
    )
    ev_delete = CardDeleted(card_id="c1", reason=None)
    state = fold([ev_create, ev_status, ev_delete])
    assert state.status == "in_progress"  # last status is preserved
    assert state.deleted is True


def test_fold_deletion_is_idempotent_for_state():
    """A duplicate CardDeleted event just re-stamps deleted_at."""
    ev_create = _created()
    ev_delete1 = CardDeleted(card_id="c1", reason="oops")
    ev_delete2 = CardDeleted(card_id="c1", reason="really gone")
    state = fold([ev_create, ev_delete1, ev_delete2])
    assert state.deleted is True
    # Last-write-wins on reason/timestamp (consistent with other event types).
    assert state.deleted_reason == "really gone"
    assert state.deleted_at == ev_delete2.ts


# ─── filter integration ─────────────────────────────────────────────────


@pytest.fixture
async def mcp_with_deleted_and_live(http_kanban_factory):
    from typing import Annotated, Literal
    from pydantic import BaseModel, Field

    from kanban_shared import BoardMeta

    class S(BaseModel):
        client: Annotated[str, Field(min_length=1)]
        lane: Literal["W", "E", "P"]

    meta = BoardMeta(
        name="invoice",
        json_schema=S.model_json_schema(),
        statuses=["todo", "in_progress", "done", "archived"],
    )
    harness = await http_kanban_factory(meta)
    return harness.mcp, harness.repo


async def _call(mcp, name, **kwargs):
    return await mcp._tool_manager.get_tool(name).fn(**kwargs)


async def test_delete_card_hides_from_list(mcp_with_deleted_and_live):
    mcp, _ = mcp_with_deleted_and_live
    a = await _call(mcp, "create_card", fields={"client": "acme", "lane": "W"})
    b = await _call(mcp, "create_card", fields={"client": "acme", "lane": "E"})

    listed_before = await _call(mcp, "list_cards")
    assert len(listed_before) == 2

    res = await _call(mcp, "delete_card", card_id=a["card_id"], reason="dup")
    assert res["already_deleted"] is False
    assert res["state"]["deleted"] is True

    listed_after = await _call(mcp, "list_cards")
    # The deleted card is gone from defaults.
    assert len(listed_after) == 1
    assert listed_after[0]["card_id"] == b["card_id"]


async def test_delete_card_visible_with_include_deleted(mcp_with_deleted_and_live):
    mcp, _ = mcp_with_deleted_and_live
    a = await _call(mcp, "create_card", fields={"client": "acme", "lane": "W"})
    await _call(mcp, "delete_card", card_id=a["card_id"])
    listed = await _call(mcp, "list_cards", include_deleted=True)
    assert len(listed) == 1
    assert listed[0]["deleted"] is True


async def test_delete_card_by_card_number(mcp_with_deleted_and_live):
    mcp, _ = mcp_with_deleted_and_live
    a = await _call(mcp, "create_card", fields={"client": "acme", "lane": "W"})
    # Use the human card_number as handle.
    res = await _call(mcp, "delete_card", card_id=a["card_number"])
    assert res["already_deleted"] is False
    assert res["card_id"] == a["card_id"]


async def test_delete_card_is_idempotent_at_tool_level(mcp_with_deleted_and_live):
    """Second delete returns already_deleted=True without appending a duplicate."""
    mcp, repo = mcp_with_deleted_and_live
    a = await _call(mcp, "create_card", fields={"client": "acme", "lane": "W"})
    await _call(mcp, "delete_card", card_id=a["card_id"], reason="first")
    events_after_first = await repo.get_card_events(a["card_id"])
    res2 = await _call(mcp, "delete_card", card_id=a["card_id"], reason="second")
    events_after_second = await repo.get_card_events(a["card_id"])
    assert res2["already_deleted"] is True
    assert len(events_after_first) == len(events_after_second)  # no new event


async def test_deleted_card_doesnt_block_dedupe(mcp_with_deleted_and_live):
    """A deleted card with the same business keys is NOT a dedup hit —
    deletion means logically gone, so a re-create should mint fresh."""
    mcp, _ = mcp_with_deleted_and_live
    fields = {"client": "acme", "lane": "W"}
    a = await _call(mcp, "create_card", fields=fields, dedupe_on=["client", "lane"])
    await _call(mcp, "delete_card", card_id=a["card_id"])
    b = await _call(mcp, "create_card", fields=fields, dedupe_on=["client", "lane"])
    assert b["already_existed"] is False
    assert b["card_id"] != a["card_id"]
    assert b["card_number"] != a["card_number"]


async def test_delete_card_not_found(mcp_with_deleted_and_live):
    mcp, _ = mcp_with_deleted_and_live
    res = await _call(mcp, "delete_card", card_id="not-a-real-card")
    assert "error" in res


async def test_find_cards_excludes_deleted_by_default(mcp_with_deleted_and_live):
    mcp, _ = mcp_with_deleted_and_live
    a = await _call(mcp, "create_card", fields={"client": "acme", "lane": "W"})
    await _call(mcp, "create_card", fields={"client": "acme", "lane": "E"})
    await _call(mcp, "delete_card", card_id=a["card_id"])
    found = await _call(mcp, "find_cards", match={"client": "acme"})
    assert len(found) == 1
    assert found[0]["fields"]["lane"] == "E"


async def test_delete_event_persists_in_mongo(mcp_with_deleted_and_live):
    """Deletion is an event, not a doc-drop — events for the deleted card
    are still in the collection so audits / restores can read them."""
    mcp, repo = mcp_with_deleted_and_live
    a = await _call(mcp, "create_card", fields={"client": "acme", "lane": "W"})
    await _call(mcp, "delete_card", card_id=a["card_id"], reason="test")
    events = await repo.get_card_events(a["card_id"])
    types = [e.type for e in events]
    assert "created" in types
    assert "deleted" in types
