"""Tests for the card_number counter + card_url helper + dedup path."""
from __future__ import annotations
import pytest
from mongomock_motor import AsyncMongoMockClient

from kanban_shared import (
    AsyncRepository,
    COUNTER_DOC_ID,
    BoardMeta,
    SyncRepository,
    card_url,
    get_public_url,
)


# ─── Counter (sync) ──────────────────────────────────────────────────────


def test_sync_counter_starts_at_one():
    import mongomock
    coll = mongomock.MongoClient()["test"]["invoice"]
    repo = SyncRepository(coll)
    assert repo.allocate_card_number("INVOICE") == "INVOICE-001"
    assert repo.allocate_card_number("INVOICE") == "INVOICE-002"
    assert repo.allocate_card_number("INVOICE") == "INVOICE-003"


def test_sync_counter_doc_carries_metadata():
    import mongomock
    coll = mongomock.MongoClient()["test"]["invoice"]
    repo = SyncRepository(coll)
    repo.allocate_card_number("INVOICE")
    doc = coll.find_one({"_id": COUNTER_DOC_ID})
    assert doc["namespace"] == "INVOICE"
    assert doc["_doc_type"] == "counter"
    assert doc["current"] == 1


def test_sync_counter_namespace_per_board():
    import mongomock
    db = mongomock.MongoClient()["test"]
    repo_a = SyncRepository(db["invoice"])
    repo_b = SyncRepository(db["other"])
    assert repo_a.allocate_card_number("INVOICE") == "INVOICE-001"
    assert repo_b.allocate_card_number("OTHER") == "OTHER-001"
    assert repo_a.allocate_card_number("INVOICE") == "INVOICE-002"


def test_sync_counter_padding_param():
    import mongomock
    coll = mongomock.MongoClient()["test"]["invoice"]
    repo = SyncRepository(coll)
    assert repo.allocate_card_number("X", padding=5) == "X-00001"


# ─── Counter (async) ─────────────────────────────────────────────────────


async def test_async_counter_starts_at_one():
    client = AsyncMongoMockClient()
    repo = AsyncRepository(client["test"]["invoice"])
    assert await repo.allocate_card_number("INVOICE") == "INVOICE-001"
    assert await repo.allocate_card_number("INVOICE") == "INVOICE-002"


# ─── card_url helper ─────────────────────────────────────────────────────


def test_get_public_url_default(monkeypatch):
    monkeypatch.delenv("KANBAN_PUBLIC_URL", raising=False)
    assert get_public_url() == "http://localhost:4321"


def test_get_public_url_env_override(monkeypatch):
    monkeypatch.setenv("KANBAN_PUBLIC_URL", "https://kanban.example.com")
    assert get_public_url() == "https://kanban.example.com"


def test_get_public_url_strips_trailing_slash(monkeypatch):
    monkeypatch.setenv("KANBAN_PUBLIC_URL", "https://example.com/")
    assert get_public_url() == "https://example.com"


def test_card_url_prefers_card_number(monkeypatch):
    monkeypatch.setenv("KANBAN_PUBLIC_URL", "http://x")
    assert (
        card_url("invoice", "INVOICE-042", "abc123")
        == "http://x/board/invoice/card/INVOICE-042"
    )


def test_card_url_falls_back_to_card_id(monkeypatch):
    monkeypatch.setenv("KANBAN_PUBLIC_URL", "http://x")
    assert (
        card_url("invoice", None, "abc123")
        == "http://x/board/invoice/card/abc123"
    )


# ─── MCP create_card dedup behaviour ─────────────────────────────────────


@pytest.fixture
async def mcp_with_invoice_board(http_kanban_factory):
    """In-process kanban MCP (HTTP client) with the invoice schema registered."""
    from typing import Annotated, Literal
    from pydantic import BaseModel, Field

    from kanban_shared import BoardMeta

    class InvoiceCardSchema(BaseModel):
        client: Annotated[str, Field(min_length=1)]
        lane: Literal["W", "E", "P"]
        contractor: Annotated[str, Field(min_length=1)]
        month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$")]
        hours: Annotated[int, Field(ge=0)]

    meta = BoardMeta(
        name="invoice",
        json_schema=InvoiceCardSchema.model_json_schema(),
        statuses=["todo", "in_progress", "done", "archived"],
    )
    harness = await http_kanban_factory(meta)
    return harness.mcp, harness.repo


async def _call(mcp, name, **kwargs):
    return await mcp._tool_manager.get_tool(name).fn(**kwargs)


async def test_create_card_assigns_monotonic_number(mcp_with_invoice_board):
    mcp, _ = mcp_with_invoice_board
    base = {
        "client": "acme",
        "lane": "W",
        "contractor": "taylor",
        "month": "2026-04",
        "hours": 100,
    }
    r1 = await _call(mcp, "create_card", fields={**base, "lane": "W"})
    r2 = await _call(mcp, "create_card", fields={**base, "lane": "E"})
    r3 = await _call(mcp, "create_card", fields={**base, "lane": "P"})
    assert r1["card_number"] == "INVOICE-001"
    assert r2["card_number"] == "INVOICE-002"
    assert r3["card_number"] == "INVOICE-003"
    assert r1["already_existed"] is False
    assert r2["already_existed"] is False
    assert r3["already_existed"] is False


async def test_create_card_includes_card_url(mcp_with_invoice_board, monkeypatch):
    monkeypatch.setenv("KANBAN_PUBLIC_URL", "http://localhost:4321")
    mcp, _ = mcp_with_invoice_board
    r = await _call(mcp, "create_card", fields={
        "client": "acme", "lane": "W", "contractor": "taylor",
        "month": "2026-04", "hours": 100,
    })
    assert r["card_url"] == "http://localhost:4321/board/invoice/card/INVOICE-001"


async def test_create_card_dedupe_returns_existing(mcp_with_invoice_board):
    mcp, _ = mcp_with_invoice_board
    base = {
        "client": "acme",
        "lane": "W",
        "contractor": "taylor",
        "month": "2026-04",
        "hours": 100,
    }
    first = await _call(mcp, "create_card", fields=base)
    assert first["already_existed"] is False
    second = await _call(
        mcp, "create_card",
        fields=base,
        dedupe_on=["client", "lane", "contractor", "month"],
    )
    assert second["already_existed"] is True
    assert second["card_id"] == first["card_id"]
    assert second["card_number"] == first["card_number"]
    assert second["matched_on"] == ["client", "lane", "contractor", "month"]


async def test_create_card_dedupe_on_unknown_field_errors(mcp_with_invoice_board):
    mcp, _ = mcp_with_invoice_board
    r = await _call(
        mcp, "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "month": "2026-04", "hours": 1},
        dedupe_on=["nope_does_not_exist"],
    )
    assert "error" in r
    assert "unknown" in r["error"]


async def test_create_card_dedupe_ignores_archived(mcp_with_invoice_board):
    mcp, _ = mcp_with_invoice_board
    base = {
        "client": "acme",
        "lane": "W",
        "contractor": "taylor",
        "month": "2026-04",
        "hours": 100,
    }
    first = await _call(mcp, "create_card", fields=base)
    await _call(mcp, "archive_card", card_id=first["card_id"])
    # After archive, dedupe should NOT find the archived card
    second = await _call(
        mcp, "create_card",
        fields=base,
        dedupe_on=["client", "lane", "contractor", "month"],
    )
    assert second["already_existed"] is False
    assert second["card_number"] == "INVOICE-002"


async def test_find_cards_matches_exact_field_values(mcp_with_invoice_board):
    mcp, _ = mcp_with_invoice_board
    for lane in ("W", "E", "P"):
        await _call(mcp, "create_card", fields={
            "client": "acme", "lane": lane, "contractor": "x",
            "month": "2026-04", "hours": 1,
        })
    w_only = await _call(mcp, "find_cards", match={"lane": "W"})
    assert len(w_only) == 1
    assert w_only[0]["fields"]["lane"] == "W"

    nothing = await _call(mcp, "find_cards", match={"lane": "X"})
    assert nothing == []
