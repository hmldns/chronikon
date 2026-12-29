"""Backend HTTP tests against in-memory Motor (mongomock-motor)."""
from __future__ import annotations
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from mongomock_motor import AsyncMongoMockClient

from kanban_shared import (
    BoardMeta,
    CardCreated,
    CardFieldUpdated,
    CardStatusChanged,
    event_to_doc,
    meta_to_doc,
)
from kanban_backend.main import create_app
from kanban_backend import db as backend_db


@pytest.fixture
def mock_client():
    return AsyncMongoMockClient()


@pytest.fixture
async def app(monkeypatch, mock_client) -> FastAPI:
    """Create the FastAPI app with the lifespan-allocated Motor client
    replaced by mongomock-motor.

    httpx's ASGITransport doesn't fire lifespan events by default, so we
    skip the lifespan path entirely and seed app.state.db ourselves.
    """
    monkeypatch.setattr(backend_db, "get_client", lambda url=None: mock_client)
    monkeypatch.setattr(
        backend_db, "get_db", lambda c=None, n=None: mock_client["test_db"]
    )
    app = create_app()
    app.state.client = mock_client
    app.state.db = mock_client["test_db"]
    return app


async def _seed_invoice_board(client, with_card: bool = True):
    db = client["test_db"]
    coll = db["invoice"]
    meta = BoardMeta(
        name="invoice",
        json_schema={"type": "object", "properties": {"client": {"type": "string"}}},
        statuses=["todo", "in_progress", "done"],
        preview_fields=["client"],
    )
    await coll.replace_one({"_id": "_meta"}, meta_to_doc(meta), upsert=True)
    if with_card:
        t0 = datetime(2026, 6, 1, tzinfo=timezone.utc)
        await coll.insert_many([
            event_to_doc(CardCreated(
                card_id="c1",
                fields={"client": "acme"},
                initial_status="todo",
                ts=t0,
            )),
            event_to_doc(CardFieldUpdated(
                card_id="c1", fields={"client": "acme-updated"},
                ts=datetime(2026, 6, 1, 0, 1, tzinfo=timezone.utc),
            )),
            event_to_doc(CardStatusChanged(
                card_id="c1", from_status="todo", to_status="in_progress",
                ts=datetime(2026, 6, 1, 0, 2, tzinfo=timezone.utc),
            )),
        ])


class TestBoards:
    async def test_list_boards_empty(self, app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards")
            assert r.status_code == 200
            assert r.json() == []

    async def test_list_boards_after_seed(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards")
            assert r.status_code == 200
            boards = r.json()
            assert len(boards) == 1
            assert boards[0]["name"] == "invoice"
            assert boards[0]["card_count"] == 1
            assert boards[0]["event_count"] == 3

    async def test_board_schema(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=False)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/invoice/schema")
            assert r.status_code == 200
            data = r.json()
            assert data["name"] == "invoice"
            assert data["statuses"] == ["todo", "in_progress", "done"]

    async def test_board_schema_404(self, app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/doesnt-exist/schema")
            assert r.status_code == 404


class TestCards:
    async def test_list_cards(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/invoice/cards")
            assert r.status_code == 200
            cards = r.json()
            assert len(cards) == 1
            assert cards[0]["card_id"] == "c1"
            assert cards[0]["fields"]["client"] == "acme-updated"
            assert cards[0]["status"] == "in_progress"

    async def test_get_card_with_history(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/invoice/cards/c1?include_history=true")
            assert r.status_code == 200
            data = r.json()
            assert data["state"]["card_id"] == "c1"
            assert len(data["events"]) == 3

    async def test_get_card_404(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/invoice/cards/wat")
            assert r.status_code == 404

    async def test_list_cards_status_filter(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/invoice/cards?status=todo")
            assert r.status_code == 200
            assert r.json() == []   # card is in_progress, not todo
            r2 = await ac.get("/api/boards/invoice/cards?status=in_progress")
            assert len(r2.json()) == 1


class TestEvents:
    async def test_list_events_for_card(self, app, mock_client):
        await _seed_invoice_board(mock_client, with_card=True)
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/boards/invoice/events?card_id=c1")
            assert r.status_code == 200
            events = r.json()
            assert len(events) == 3
            assert events[0]["type"] == "created"


class TestRoot:
    async def test_root_returns_service_info(self, app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/")
            assert r.status_code == 200
            data = r.json()
            assert data["service"] == "chronikon backend"
            assert data["api"] == "/api/boards"
