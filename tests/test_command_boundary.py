"""Kanban command-boundary regression and hosting-mode tests.

Proves the command stack — ``kanban_core.CommandService`` → composable write
router → HTTP MCP client — preserves the event wire format and folded states,
and exercises the surfaces the unit suite doesn't:

  * host-parameterized auth (bearer enforced when KANBAN_API_TOKEN is set),
  * Idempotency-Key acceptance on mutations,
  * schema-init ordering (commands 404 until the board _meta is registered),
  * BOTH hosting modes — standalone (identity collection) and embedded /
    shared-Mongo (collection_for namespacing → separate board collections),
  * an agentic-flow e2e: a card walked through the invoice lifecycle via the
    MCP tools (the same flow invoices use).

Fast by default (in-process ASGI over mongomock). A lifecycle variant runs
against a REAL Mongo (separate test DB + a unique collection per run, no drops)
when ``KANBAN_MONGO_URL`` is set — otherwise it skips.
"""
from __future__ import annotations
import os
import uuid

import httpx
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from mcp.server.fastmcp import FastMCP
from mongomock_motor import AsyncMongoMockClient

from kanban_shared import AsyncRepository, BoardMeta, fold
from kanban_backend.main import create_app
from kanban_backend.router import build_kanban_router, provision_board
from kanban_backend.routes.commands import KanbanRouterDeps, build_command_router
from kanban_mcp.client import KanbanApiClient
from kanban_mcp.tools import register_tools


# ─── board fixtures (plain objects, not pytest fixtures) ─────────────────────
def _generic_board(name: str = "board") -> BoardMeta:
    return BoardMeta(
        name=name,
        json_schema={
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 1},
                "amount": {"type": "integer", "minimum": 0, "default": 0},
            },
            "required": ["title"],
        },
        statuses=["todo", "in_progress", "done", "archived"],
        transitions={
            "todo": ["in_progress", "archived"],
            "in_progress": ["done", "archived"],
            "done": ["archived"],
            "archived": [],
        },
    )


def _invoice_board() -> BoardMeta:
    """Example invoice board (statuses + transitions) for lifecycle e2e tests."""
    return BoardMeta(
        name="invoice",
        json_schema={
            "type": "object",
            "properties": {
                "client": {"type": "string", "minLength": 1},
                "lane": {"type": "string"},
                "contractor": {"type": "string", "minLength": 1},
                "month": {"type": "string", "pattern": r"^\d{4}-\d{2}$"},
                "hours": {"type": "integer", "minimum": 0},
                "invoice_number": {"type": "string"},
                "po_number": {"type": "string"},
            },
            "required": ["client", "lane", "contractor", "month", "hours"],
        },
        statuses=["todo", "in_progress", "sent", "done", "archived"],
        transitions={
            "todo": ["in_progress", "archived"],
            "in_progress": ["sent", "done", "archived"],
            "sent": ["in_progress", "done", "archived"],
            "done": ["archived"],
            "archived": [],
        },
        preview_fields=["invoice_number", "client", "lane"],
    )


# ─── helpers ─────────────────────────────────────────────────────────────────
async def _mcp_over(app, meta: BoardMeta, *, token=None, actor="test"):
    """Wire a migrated kanban MCP at ``app`` (ASGITransport) for ``meta``."""
    http = httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://kanban.test")
    client = KanbanApiClient("http://kanban.test", meta.name, token=token, actor=actor, http=http)
    mcp = FastMCP(f"t-{meta.name}")
    register_tools(mcp, client, meta, actor=actor)
    return mcp, http


async def _call(mcp, name, **kwargs):
    return await mcp._tool_manager.get_tool(name).fn(**kwargs)


# ─── 1. wire-format + folded-state equivalence ───────────────────────────────
async def test_new_path_preserves_event_wire_format_and_folded_state(http_kanban_factory):
    """Run a full command sequence through MCP→API→CommandService and assert the
    persisted events match the historical wire format and re-fold to the same
    state the API reports."""
    h = await http_kanban_factory(_generic_board("board"))
    created = await _call(h.mcp, "create_card", fields={"title": "A", "amount": 3})
    cid = created["card_id"]
    await _call(h.mcp, "update_card", card_id=cid, fields={"amount": 7})
    await _call(h.mcp, "change_status", card_id=cid, status="in_progress")
    await _call(h.mcp, "add_comment", card_id=cid, comment="note", author="alice")
    await _call(h.mcp, "delete_card", card_id=cid, reason="done with it")

    # Raw docs straight from Mongo (the contract): discriminator + ordering.
    docs = [d async for d in h.repo.collection.find({"_doc_type": "event", "card_id": cid}).sort("ts", 1)]
    assert [d["type"] for d in docs] == [
        "created", "field_updated", "status_changed", "commented", "deleted",
    ]
    for d in docs:
        assert d["_doc_type"] == "event"
        assert d["card_id"] == cid and d["event_id"] and d["actor"] == "test"
    assert docs[0]["card_number"] == "BOARD-001"
    assert docs[0]["initial_status"] == "todo"

    # Atomic counter doc present and allocated exactly once.
    counter = await h.repo.collection.find_one({"_id": "_counter"})
    assert counter["_doc_type"] == "counter" and counter["current"] == 1

    # Re-fold the raw stream and compare to the API/MCP-reported state.
    refolded = fold(await h.repo.get_card_events(cid))
    reported = (await _call(h.mcp, "get_card", card_id=cid))["state"]
    assert refolded.status == reported["status"] == "in_progress"
    assert refolded.fields == reported["fields"] == {"title": "A", "amount": 7}
    assert refolded.deleted is True and reported["deleted"] is True
    assert refolded.comments[0].comment == "note"


# ─── 2. host-parameterized auth ──────────────────────────────────────────────
async def test_write_api_enforces_bearer_when_token_set(monkeypatch):
    monkeypatch.setenv("KANBAN_API_TOKEN", "s3cret")
    meta = _generic_board("secure")
    db = AsyncMongoMockClient()["e2e"]
    app = create_app()
    app.state.db = db
    await AsyncRepository(db["secure"]).upsert_meta(meta)

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        body = {"fields": {"title": "x"}}
        assert (await c.post("/api/boards/secure/cards", json=body)).status_code == 401
        assert (await c.post("/api/boards/secure/cards", json=body,
                             headers={"Authorization": "Bearer wrong"})).status_code == 401
        ok = await c.post("/api/boards/secure/cards", json=body,
                          headers={"Authorization": "Bearer s3cret"})
        assert ok.status_code == 201, ok.text
        # the authenticated actor is stamped on the event
        events = [d async for d in db["secure"].find({"_doc_type": "event"})]
        assert events[0]["actor"] == "api"  # default actor when no X-Kanban-Actor


async def test_write_api_open_when_no_token(monkeypatch):
    monkeypatch.delenv("KANBAN_API_TOKEN", raising=False)
    h_app = create_app()
    db = AsyncMongoMockClient()["e2e"]
    h_app.state.db = db
    await AsyncRepository(db["open"]).upsert_meta(_generic_board("open"))
    async with httpx.AsyncClient(transport=ASGITransport(app=h_app), base_url="http://t") as c:
        r = await c.post("/api/boards/open/cards", json={"fields": {"title": "x"}})
        assert r.status_code == 201, r.text


# ─── 3. idempotency-key acceptance ───────────────────────────────────────────
async def test_idempotency_key_header_accepted(http_kanban_factory):
    """The MCP client sends a fresh Idempotency-Key on every mutation; the
    router must accept it (storage is the host middleware's concern). Native
    idempotency is dedupe_on, exercised here too."""
    h = await http_kanban_factory(_generic_board("idem"))
    first = await _call(h.mcp, "create_card", fields={"title": "dup"}, dedupe_on=["title"])
    second = await _call(h.mcp, "create_card", fields={"title": "dup"}, dedupe_on=["title"])
    assert first["already_existed"] is False
    assert second["already_existed"] is True and second["card_id"] == first["card_id"]


# ─── 4. schema-init ordering ─────────────────────────────────────────────────
async def test_commands_404_until_board_registered():
    db = AsyncMongoMockClient()["e2e"]
    app = create_app()
    app.state.db = db
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        # Board not initialized yet → 404
        r = await c.post("/api/boards/late/cards", json={"fields": {"title": "x"}})
        assert r.status_code == 404
        # Register schema, then the same command works.
        await AsyncRepository(db["late"]).upsert_meta(_generic_board("late"))
        r = await c.post("/api/boards/late/cards", json={"fields": {"title": "x"}})
        assert r.status_code == 201, r.text


# ─── 5. hosting modes: standalone vs embedded/shared-Mongo ───────────────────
async def test_embedded_shared_mongo_uses_separate_kanban_collections():
    """Simulate an embedding host: ONE Mongo shared with the host's own
    collections; the kanban router namespaces board collections via
    collection_for so they never collide."""
    db = AsyncMongoMockClient()["host_app"]
    # the host's own (non-kanban) data
    await db["article_events"].insert_one({"_doc_type": "event", "object_type": "article"})

    app = FastAPI()
    app.state.db = db
    deps = KanbanRouterDeps(
        get_db=lambda r: r.app.state.db,
        collection_for=lambda b: f"kanban_{b}",
    )
    app.include_router(build_command_router(deps))

    # register two boards in their NAMESPACED collections
    for name in ("ideas", "invoice"):
        await AsyncRepository(db[f"kanban_{name}"]).upsert_meta(_generic_board(name))

    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r1 = await c.post("/api/boards/ideas/cards", json={"fields": {"title": "i"}})
        r2 = await c.post("/api/boards/invoice/cards", json={"fields": {"title": "v"}})
        assert r1.status_code == 201 and r2.status_code == 201

    names = set(await db.list_collection_names())
    # kanban boards live under kanban_*; the host's article_events is untouched;
    # no bare board-name collections leaked into the shared DB.
    assert {"kanban_ideas", "kanban_invoice", "article_events"} <= names
    assert "ideas" not in names and "invoice" not in names
    assert await db["kanban_ideas"].count_documents({"_doc_type": "event"}) == 1
    assert await db["article_events"].count_documents({}) == 1  # host data intact


async def test_embedded_router_serves_reads_for_mcp_over_namespaced_collections():
    """Regression: the embedding facade must expose the READ surface
    too, namespace-aware — else an agent's MCP can WRITE cards but not LIST/READ
    them. Wire the MCP over an embedded host (collection_for → kanban_<board>)
    and exercise its read tools end-to-end."""
    db = AsyncMongoMockClient()["host_app"]
    app = FastAPI()
    app.state.db = db
    ns = lambda b: f"kanban_{b}"
    deps = KanbanRouterDeps(get_db=lambda r: r.app.state.db, collection_for=ns)
    app.include_router(build_kanban_router(deps))

    meta = _generic_board("ideas")
    await provision_board(db, meta, collection_for=ns)  # seeds _meta + _counter

    mcp, http = await _mcp_over(app, meta)
    try:
        created = await _call(mcp, "create_card", fields={"title": "embed", "amount": 2})
        cid = created["card_id"]
        await _call(mcp, "change_status", card_id=cid, status="in_progress")

        # READ tools now resolve against the namespaced collection
        listed = await _call(mcp, "list_cards")
        assert [c["card_number"] for c in listed] == ["IDEAS-001"]
        assert listed[0]["status"] == "in_progress"

        one = await _call(mcp, "get_card", card_id=cid, include_history=True)
        assert one["state"]["fields"] == {"title": "embed", "amount": 2}
        assert [e["type"] for e in one["events"]] == ["created", "status_changed"]

        found = await _call(mcp, "find_cards", match={"title": "embed"})
        assert [c["card_id"] for c in found] == [cid]

        # raw HTTP read surface is present + reads from kanban_ideas (not bare 'ideas')
        async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
            assert (await c.get("/api/boards/ideas/cards")).status_code == 200
            assert (await c.get(f"/api/boards/ideas/cards/{cid}")).status_code == 200
            assert (await c.get("/api/boards/ideas/events")).status_code == 200
            assert (await c.get("/api/boards/ideas/schema")).json()["name"] == "ideas"
            assert [b["name"] for b in (await c.get("/api/boards")).json()] == ["ideas"]
    finally:
        await http.aclose()


async def test_provision_board_accepts_store_and_dynamic_motor_db(tmp_path):
    """Regression (Python 3.11): provision_board must treat __getattr__-based
    Motor/pymongo databases as raw DB handles rather than AsyncBoardStore, while
    still routing real AsyncBoardStore instances (e.g. SQLite) directly."""
    from kanban_shared import SqliteAsyncBoardStore

    class _FakeMotorCollection:
        def __call__(self, *args, **kwargs):
            raise TypeError("'AsyncIOMotorCollection' object is not callable")

    class _DynamicMotorLikeDb:
        def __init__(self, inner):
            self._inner = inner

        def __getitem__(self, name):
            return self._inner[name]

        def __getattr__(self, name):
            return _FakeMotorCollection()

    raw_db = AsyncMongoMockClient()["host_py311"]
    wrapped = _DynamicMotorLikeDb(raw_db)
    meta = _generic_board("ideas")
    await provision_board(wrapped, meta, collection_for=lambda b: f"kanban_{b}")
    assert await raw_db["kanban_ideas"].find_one({"_id": "_meta"}) is not None

    sqlite_store = SqliteAsyncBoardStore(tmp_path / "board.db")
    try:
        await provision_board(sqlite_store, meta)
        assert await sqlite_store.board_exists("ideas")
    finally:
        await sqlite_store.close()


async def test_standalone_uses_board_name_collection(http_kanban_factory):
    h = await http_kanban_factory(_generic_board("plain"))
    await _call(h.mcp, "create_card", fields={"title": "x"})
    # identity collection mapping → board name == collection name
    assert await h.repo.collection.count_documents({"_doc_type": "event"}) == 1


# ─── 6. agentic invoice lifecycle e2e (via the MCP tools) ────────────────────
async def _walk_invoice_lifecycle(mcp) -> dict:
    """Create an invoice card and move it todo→in_progress→sent→done.
    Returns the final get_card(include_history)."""
    created = await _call(mcp, "create_card", fields={
        "client": "acme", "lane": "W", "contractor": "taylor",
        "month": "2026-04", "hours": 120,
    })
    assert created["already_existed"] is False
    assert created["card_number"] == "INVOICE-001"
    cid = created["card_id"]
    assert created["state"]["status"] == "todo"

    await _call(mcp, "update_card", card_id=cid, fields={"invoice_number": "AC-2026-013"})
    assert (await _call(mcp, "change_status", card_id=cid, status="in_progress"))["state"]["status"] == "in_progress"
    await _call(mcp, "add_comment", card_id=cid, comment="draft prepared for review", author="alice")
    assert (await _call(mcp, "change_status", card_id=cid, status="sent"))["state"]["status"] == "sent"
    await _call(mcp, "update_card", card_id=cid, fields={"po_number": "PO-77"})
    assert (await _call(mcp, "change_status", card_id=cid, status="done"))["state"]["status"] == "done"

    return await _call(mcp, "get_card", card_id=cid, include_history=True)


async def test_invoice_lifecycle_e2e(http_kanban_factory):
    h = await http_kanban_factory(_invoice_board())
    final = await _walk_invoice_lifecycle(h.mcp)
    assert final["state"]["status"] == "done"
    assert final["state"]["fields"]["invoice_number"] == "AC-2026-013"
    assert final["state"]["fields"]["po_number"] == "PO-77"
    assert final["state"]["card_number"] == "INVOICE-001"
    assert [e["type"] for e in final["events"]] == [
        "created", "field_updated", "status_changed",
        "commented", "status_changed", "field_updated", "status_changed",
    ]
    # illegal jump still rejected end-to-end
    bad = await _call(h.mcp, "change_status", card_id=final["state"]["card_id"], status="todo")
    assert "error" in bad


# ─── 7. real-Mongo lifecycle (separate test DB, unique collection, no drops) ──
@pytest.mark.integration
async def test_invoice_lifecycle_against_real_mongo():
    """Same agentic lifecycle, but against a REAL Mongo on $KANBAN_MONGO_URL,
    using a UNIQUE collection per run so no database drop is needed. Skipped
    unless KANBAN_MONGO_URL is set."""
    url = os.environ.get("KANBAN_MONGO_URL")
    if not url:
        pytest.skip("KANBAN_MONGO_URL not set — real-Mongo e2e skipped")

    from motor.motor_asyncio import AsyncIOMotorClient

    board = f"e2e_invoice_{uuid.uuid4().hex[:8]}"
    meta = _invoice_board().model_copy(update={"name": board})
    client = AsyncIOMotorClient(url, uuidRepresentation="standard", tz_aware=True)
    try:
        db = client[os.environ.get("KANBAN_DB_NAME", "chronikon")]
        await AsyncRepository(db[board]).upsert_meta(meta)

        app = create_app()
        app.state.db = db
        mcp, http = await _mcp_over(app, meta, actor="e2e")
        try:
            final = await _walk_invoice_lifecycle(mcp)
            assert final["state"]["status"] == "done"
            assert final["state"]["card_number"] == f"{board.upper()}-001"
        finally:
            await http.aclose()
    finally:
        client.close()
