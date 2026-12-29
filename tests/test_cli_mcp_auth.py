"""Tests for first-class CLI card/board commands, stable exit codes, CWD/global
config-driven MCP (HTTP & local SQLite), board-scoped HTTP auth (including
discovery), and 4-surface lifecycle parity (Python SDK, CLI, MCP, HTTP)."""
from __future__ import annotations
import json
from typing import Annotated

from click.testing import CliRunner
from fastapi import FastAPI, HTTPException, Request
import httpx
from httpx import ASGITransport
from pydantic import BaseModel, Field
import pytest

import chronikon
from kanban_backend.router import KanbanRouterDeps, build_kanban_router
from kanban_cli.main import main
from kanban_mcp.server import build_mcp_server
from kanban_shared import SqliteAsyncBoardStore
from kanban_shared.config import load_config


class TaskCard(BaseModel):
    title: Annotated[str, Field(min_length=1)]
    tag: str | None = None


def _write_schema(path):
    path.write_text(
        "from typing import Annotated\n"
        "from pydantic import BaseModel, Field\n\n"
        "class TaskCard(BaseModel):\n"
        "    title: Annotated[str, Field(min_length=1)]\n"
        "    tag: str | None = None\n\n"
        'CHRONIKON_STATUSES = ("open", "in_progress", "closed")\n'
        'CHRONIKON_TRANSITIONS = {"open": ("in_progress",), "in_progress": ("closed",), "closed": ()}\n'
        'CHRONIKON_PREVIEW_FIELDS = ("title", "tag")\n'
        'CHRONIKON_NUMBER_PREFIX = "T"\n'
        "CHRONIKON_NUMBER_PADDING = 0\n"
    )


def test_cli_first_class_card_workflow_and_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    schema_py = tmp_path / "task_schema.py"
    _write_schema(schema_py)
    db_path = tmp_path / "local.db"

    # Put a CWD .chronikon.toml pointing at local SQLite + default_board=tasks
    work_dir = tmp_path / "repo"
    (work_dir / ".git").mkdir(parents=True)
    (work_dir / ".chronikon.toml").write_text(
        'mode = "local"\n'
        'default_board = "tasks"\n'
        'actor = "cli-dev"\n'
        "[local]\n"
        f'sqlite_path = "{db_path}"\n'
    )
    monkeypatch.chdir(work_dir)

    runner = CliRunner()

    # 1. Register schema via CLI against local SQLite
    r = runner.invoke(main, ["schema", "register", str(schema_py), "--board", "tasks", "--json"])
    assert r.exit_code == 0, r.output
    reg = json.loads(r.output)
    assert reg["number_prefix"] == "T" and reg["number_padding"] == 0

    # 2. Board discovery via `board list`
    r = runner.invoke(main, ["board", "list", "--json"])
    assert r.exit_code == 0, r.output
    assert [b["name"] for b in json.loads(r.output)] == ["tasks"]

    # 3. Create card using default_board from CWD .chronikon.toml
    r = runner.invoke(main, ["card", "create", "-f", "title=Wire SQLite", "-f", "tag=core", "--json"])
    assert r.exit_code == 0, r.output
    created = json.loads(r.output)
    assert created["state"]["card_number"] == "T-1"

    # 4. Update, move, comment, get, search, history by display number T-1
    assert runner.invoke(main, ["card", "update", "T-1", "-f", "tag=storage", "--json"]).exit_code == 0
    assert runner.invoke(main, ["card", "move", "T-1", "in_progress", "--reason", "go", "--json"]).exit_code == 0
    assert runner.invoke(main, ["card", "comment", "T-1", "working nicely", "--json"]).exit_code == 0

    r_get = runner.invoke(main, ["card", "get", "T-1", "--history", "--json"])
    assert r_get.exit_code == 0
    payload = json.loads(r_get.output)
    assert payload["state"]["status"] == "in_progress"
    assert payload["state"]["fields"]["tag"] == "storage"
    assert len(payload["events"]) == 4

    r_search = runner.invoke(main, ["card", "search", "nicely", "--json"])
    assert r_search.exit_code == 0
    assert len(json.loads(r_search.output)) == 1

    r_hist = runner.invoke(main, ["card", "history", "T-1", "--json"])
    assert r_hist.exit_code == 0
    assert [e["type"] for e in json.loads(r_hist.output)] == [
        "created", "field_updated", "status_changed", "commented"
    ]

    # 5. Stable exit codes:
    # 3 = not found
    r_nf = runner.invoke(main, ["card", "get", "T-999", "--json"])
    assert r_nf.exit_code == 3
    # 4 = validation error (empty title)
    r_val = runner.invoke(main, ["card", "create", "-f", "title=", "--json"])
    assert r_val.exit_code == 4
    # 5 = FSM transition conflict (in_progress -> open disallowed)
    r_fsm = runner.invoke(main, ["card", "move", "T-1", "open", "--json"])
    assert r_fsm.exit_code == 5
    # 6 = permission denied via allowed_boards
    monkeypatch.setenv("CHRONIKON_ALLOWED_BOARDS", "other_board")
    r_perm = runner.invoke(main, ["card", "list", "--json"])
    assert r_perm.exit_code == 6


async def test_http_board_access_enforcement_on_reads_writes_and_discovery(tmp_path):
    store = SqliteAsyncBoardStore(tmp_path / "auth.db")
    try:
        admin = chronikon.from_store(store, actor="admin")
        await admin.provision_board(TaskCard, name="public")
        await admin.provision_board(TaskCard, name="private")
        await admin.create_card("public", {"title": "Public card"})
        await admin.create_card("private", {"title": "Secret card"})

        async def auth(request: Request) -> str:
            tok = request.headers.get("authorization", "")
            if tok == "Bearer reader-token":
                return "reader"
            if tok == "Bearer admin-token":
                return "admin"
            raise HTTPException(401, "missing bearer token")

        def can_access(actor: str, board: str, op: str) -> bool:
            if actor == "admin":
                return True
            return board == "public" and op == "read"

        app = FastAPI()
        deps = KanbanRouterDeps(
            get_store=lambda _: store,
            authorize=auth,
            authorize_read=auth,
            check_board_access=can_access,
        )
        app.include_router(build_kanban_router(deps))

        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://auth.test"
        ) as c:
            # Unauthenticated reads rejected when authorize_read is configured
            assert (await c.get("/api/boards")).status_code == 401

            # Reader sees ONLY public on discovery, blocked from private read & public write
            rh = {"Authorization": "Bearer reader-token"}
            boards = await c.get("/api/boards", headers=rh)
            assert boards.status_code == 200
            assert [b["name"] for b in boards.json()] == ["public"]
            assert (await c.get("/api/boards/public/cards", headers=rh)).status_code == 200
            assert (await c.get("/api/boards/private/cards", headers=rh)).status_code == 403
            assert (await c.get("/api/boards/private/schema", headers=rh)).status_code == 403
            assert (await c.get("/api/boards/private/events", headers=rh)).status_code == 403
            assert (
                await c.post("/api/boards/public/cards", headers=rh, json={"fields": {"title": "x"}})
            ).status_code == 403

            # Admin sees both and can write
            ah = {"Authorization": "Bearer admin-token"}
            assert sorted(b["name"] for b in (await c.get("/api/boards", headers=ah)).json()) == [
                "private", "public"
            ]
            assert (
                await c.post("/api/boards/private/cards", headers=ah, json={"fields": {"title": "ok"}})
            ).status_code == 201
    finally:
        await store.close()


async def test_mcp_local_mode_via_cwd_config_and_board_scoping(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    db_path = tmp_path / "mcp_local.db"

    with chronikon.open_local(db_path, actor="setup") as client:
        client.provision_board(
            TaskCard,
            name="issues",
            statuses=["open", "in_progress", "closed"],
            transitions={"open": ["in_progress"], "in_progress": ["closed"], "closed": []},
            number_prefix="I",
            number_padding=0,
        )
        client.provision_board(TaskCard, name="other")

    proj = tmp_path / "project"
    proj.mkdir()
    (proj / ".chronikon.toml").write_text(
        'mode = "local"\n'
        'default_board = "issues"\n'
        'allowed_boards = ["issues"]\n'
        "[local]\n"
        f'sqlite_path = "{db_path}"\n'
    )

    cfg = load_config(cwd=proj)
    assert cfg.mode == "local" and cfg.default_board == "issues"

    # Disallowed board rejected at MCP startup
    with pytest.raises(PermissionError):
        build_mcp_server(cfg, "other")

    mcp, board_client = build_mcp_server(cfg, cfg.default_board)
    try:
        async def call(tool_name: str, **kwargs):
            return await mcp._tool_manager.get_tool(tool_name).fn(**kwargs)

        created = await call("create_card", fields={"title": "Offline MCP task"})
        assert created["card_number"] == "I-1"
        moved = await call("change_status", card_id="I-1", status="in_progress")
        assert moved["state"]["status"] == "in_progress"
        bad = await call("change_status", card_id="I-1", status="open")
        assert "error" in bad
        got = await call("get_card", card_id="I-1", include_history=True)
        assert len(got["events"]) == 2
    finally:
        await board_client.aclose()


async def test_four_surface_lifecycle_parity_shared_sqlite(tmp_path, monkeypatch):
    """Drive one shared SQLite DB across Python SDK, CLI, MCP, and HTTP API."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    db_path = tmp_path / "shared.db"

    # 1. Python SDK provisions board & creates I-1
    with chronikon.open_local(db_path, actor="sdk") as sdk:
        sdk.provision_board(
            TaskCard,
            name="issues",
            statuses=["open", "in_progress", "closed"],
            transitions={"open": ["in_progress", "closed"], "in_progress": ["closed"], "closed": []},
            number_prefix="I",
            number_padding=0,
        )
        c1 = sdk.create_card("issues", {"title": "Created by SDK"})
        assert c1.card_number == "I-1"

    # 2. CLI updates & comments on I-1
    runner = CliRunner()
    r = runner.invoke(
        main,
        ["--sqlite", str(db_path), "--actor", "cli", "card", "comment", "-b", "issues", "I-1", "CLI note", "--json"],
    )
    assert r.exit_code == 0, r.output

    # 3. Local MCP moves I-1 to in_progress
    cfg = load_config(mode="local", sqlite_path=db_path, actor="mcp-agent")
    mcp, mcp_client = build_mcp_server(cfg, "issues")
    try:
        moved = await mcp._tool_manager.get_tool("change_status").fn(
            card_id="I-1", status="in_progress", reason="picked up by MCP"
        )
        assert moved["state"]["status"] == "in_progress"
    finally:
        await mcp_client.aclose()

    # 4. HTTP API closes I-1 and verifies full 4-event cross-surface history
    store = SqliteAsyncBoardStore(db_path)
    try:
        app = FastAPI()
        app.include_router(
            build_kanban_router(KanbanRouterDeps(get_store=lambda _: store))
        )
        async with httpx.AsyncClient(
            transport=ASGITransport(app=app), base_url="http://parity.test"
        ) as http:
            closed = await http.post(
                "/api/boards/issues/cards/I-1/status",
                json={"status": "closed", "reason": "done via HTTP"},
                headers={"X-Chronikon-Actor": "http-user"},
            )
            assert closed.status_code == 200
            detail = (
                await http.get("/api/boards/issues/cards/I-1?include_history=true")
            ).json()
            assert detail["state"]["status"] == "closed"
            assert [e["type"] for e in detail["events"]] == [
                "created", "commented", "status_changed", "status_changed"
            ]
            assert [e["actor"] for e in detail["events"]] == [
                "sdk", "cli", "mcp-agent", "http-user"
            ]
    finally:
        await store.close()
