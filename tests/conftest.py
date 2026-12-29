"""Shared pytest fixtures + helpers for the chronikon suite."""
from __future__ import annotations
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
# Make src/ importable as top-level packages (kanban_shared, kanban_core,
# kanban_mcp, kanban_backend, kanban_cli) without an editable install.
sys.path.insert(0, str(REPO_ROOT / "src"))


@dataclass
class HttpKanban:
    """An in-process kanban API (read + write routers over mongomock) wired to a
    migrated kanban MCP (HTTP client via ASGITransport).

    ``mcp``  — the FastMCP instance with the board's tools registered.
    ``repo`` — an AsyncRepository on the same mongomock collection (for tests
               that assert directly on the event stream).
    Call tools via :meth:`call`. The shared ``http_kanban_factory`` fixture
    closes the underlying httpx client at teardown.
    """

    mcp: object
    repo: object
    http: object

    async def call(self, tool_name: str, **kwargs):
        return await self.mcp._tool_manager.get_tool(tool_name).fn(**kwargs)


async def make_http_kanban(meta) -> HttpKanban:
    """Build the standalone kanban app over mongomock, register ``meta``, and
    wire a migrated kanban MCP at it over an httpx ASGITransport — exercising
    the real read + command routers in-process (no Docker, no Mongo daemon)."""
    import httpx
    from httpx import ASGITransport
    from mongomock_motor import AsyncMongoMockClient
    from mcp.server.fastmcp import FastMCP

    from kanban_shared import AsyncRepository
    from kanban_backend.main import create_app
    from kanban_mcp.client import KanbanApiClient
    from kanban_mcp.tools import register_tools

    db = AsyncMongoMockClient()["test_db"]
    app = create_app()
    app.state.db = db  # inject mongomock (lifespan does not run under ASGITransport)
    repo = AsyncRepository(db[meta.name])
    await repo.upsert_meta(meta)

    http = httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://kanban.test")
    client = KanbanApiClient("http://kanban.test", meta.name, actor="test", http=http)
    mcp = FastMCP(f"test-kanban-{meta.name}")
    register_tools(mcp, client, meta, actor="test")
    return HttpKanban(mcp=mcp, repo=repo, http=http)


@pytest.fixture
async def http_kanban_factory():
    """Yields ``await factory(meta) -> HttpKanban``; closes every built harness
    at teardown."""
    built: list[HttpKanban] = []

    async def _make(meta) -> HttpKanban:
        harness = await make_http_kanban(meta)
        built.append(harness)
        return harness

    yield _make

    for harness in built:
        await harness.http.aclose()
