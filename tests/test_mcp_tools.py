"""End-to-end test for MCP tools against an in-memory Mongo.

We exercise the actual tool handlers (not the FastMCP stdio layer — that's
covered by integration tests). The handler functions are nested inside
register_tools(); we test by introspecting the FastMCP instance after
registration.
"""
from __future__ import annotations
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, Field

from kanban_shared import BoardMeta


class InvoiceCardSchema(BaseModel):
    client:     Annotated[str, Field(min_length=1)]
    lane:       Literal["W", "E", "P"]
    contractor: Annotated[str, Field(min_length=1)]
    hours:      Annotated[int, Field(ge=0)]
    invoice_number: Annotated[
        str | None, Field(default=None, pattern=r"^[A-Z]{2}-\d{4}-\d{3}$")
    ]


@pytest.fixture
def meta() -> BoardMeta:
    return BoardMeta(
        name="invoice",
        json_schema=InvoiceCardSchema.model_json_schema(),
        statuses=["todo", "in_progress", "awaiting_customer", "done", "archived"],
        transitions={
            "todo":              ["in_progress", "archived"],
            "in_progress":       ["awaiting_customer", "done", "archived"],
            "awaiting_customer": ["in_progress", "done", "archived"],
            "done":              ["archived"],
            "archived":          [],
        },
        preview_fields=["invoice_number", "client", "lane", "contractor"],
    )


@pytest.fixture
async def mcp(meta, http_kanban_factory):
    harness = await http_kanban_factory(meta)
    return harness.mcp


async def _call(mcp, tool_name: str, **kwargs):
    """Reach into FastMCP's internal tool manager to invoke a registered handler
    directly (in production the MCP protocol invokes them over stdio)."""
    tool = mcp._tool_manager.get_tool(tool_name)
    return await tool.fn(**kwargs)


async def test_get_board_schema(mcp, meta):
    result = await _call(mcp, "get_board_schema")
    assert result["name"] == "invoice"
    assert result["statuses"] == meta.statuses
    assert "properties" in result["json_schema"]


async def test_create_card_happy_path(mcp):
    result = await _call(
        mcp,
        "create_card",
        fields={
            "client": "acme",
            "lane": "W",
            "contractor": "taylor",
            "hours": 120,
        },
    )
    assert "card_id" in result
    assert result["state"]["status"] == "todo"
    assert result["state"]["fields"]["client"] == "acme"


async def test_create_card_validation_error(mcp):
    result = await _call(
        mcp,
        "create_card",
        fields={
            "client": "",                  # min_length=1 → fails
            "lane": "W",
            "contractor": "taylor",
            "hours": 120,
        },
    )
    assert "error" in result
    assert "validation failed" in result["error"]


async def test_create_card_bad_initial_status(mcp):
    result = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 1},
        initial_status="BOGUS",
    )
    assert "error" in result
    assert "not in" in result["error"]


async def test_update_card(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    card_id = create["card_id"]
    upd = await _call(
        mcp,
        "update_card",
        card_id=card_id,
        fields={"invoice_number": "AC-2026-013"},
    )
    assert upd["state"]["fields"]["invoice_number"] == "AC-2026-013"


async def test_update_card_unknown_field_rejected(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    upd = await _call(
        mcp, "update_card", card_id=create["card_id"], fields={"nope": 1}
    )
    assert "error" in upd
    assert "unknown field" in upd["error"]


async def test_change_status_legal(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    res = await _call(
        mcp, "change_status", card_id=create["card_id"], status="in_progress"
    )
    assert res["state"]["status"] == "in_progress"


async def test_change_status_illegal_transition_rejected(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    # todo → done is not in the FSM (must go through in_progress first)
    res = await _call(
        mcp, "change_status", card_id=create["card_id"], status="done"
    )
    assert "error" in res
    assert "not allowed by FSM" in res["error"]


async def test_add_comment(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    res = await _call(
        mcp,
        "add_comment",
        card_id=create["card_id"],
        comment="ping the customer",
        author="alice",
    )
    assert len(res["state"]["comments"]) == 1
    assert res["state"]["comments"][0]["comment"] == "ping the customer"
    assert res["state"]["comments"][0]["author"] == "alice"


async def test_archive_hides_from_default_list(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    await _call(mcp, "archive_card", card_id=create["card_id"])

    default_list = await _call(mcp, "list_cards")
    assert default_list == []

    with_archived = await _call(mcp, "list_cards", include_archived=True)
    assert len(with_archived) == 1
    assert with_archived[0]["archived"] is True


async def test_list_cards_filter_by_status_and_field(mcp):
    cards = []
    for lane in ("W", "E", "P"):
        c = await _call(
            mcp,
            "create_card",
            fields={
                "client": "acme",
                "lane": lane,
                "contractor": f"contractor-{lane}",
                "hours": 100,
            },
        )
        cards.append(c["card_id"])

    # Move one to in_progress
    await _call(mcp, "change_status", card_id=cards[0], status="in_progress")

    # status filter
    todo_only = await _call(mcp, "list_cards", status="todo")
    assert {c["card_id"] for c in todo_only} == {cards[1], cards[2]}

    # field filter
    w_only = await _call(
        mcp, "list_cards", field_filters={"lane": "W"}
    )
    assert {c["card_id"] for c in w_only} == {cards[0]}


async def test_get_card_with_history(mcp):
    create = await _call(
        mcp,
        "create_card",
        fields={"client": "a", "lane": "W", "contractor": "b", "hours": 10},
    )
    await _call(
        mcp, "update_card", card_id=create["card_id"],
        fields={"invoice_number": "AC-2026-001"},
    )
    res = await _call(
        mcp, "get_card", card_id=create["card_id"], include_history=True
    )
    assert res["state"]["fields"]["invoice_number"] == "AC-2026-001"
    assert "events" in res
    assert len(res["events"]) == 2
    assert res["events"][0]["type"] == "created"
    assert res["events"][1]["type"] == "field_updated"
