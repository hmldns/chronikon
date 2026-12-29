"""Tests for layered TOML/env/CLI configuration and the public Python SDK
(embedded SQLite, embedded Mongo, and remote HTTP parity)."""
from __future__ import annotations
from typing import Annotated

import httpx
from httpx import ASGITransport
from mongomock_motor import AsyncMongoMockClient
from pydantic import BaseModel, Field
import pytest

import chronikon
from chronikon import (
    BoardNotInitialized,
    CardNotFoundError,
    ConfigError,
    FieldValidationError,
    PermissionDeniedError,
    TransitionNotAllowedError,
    load_config,
)
from kanban_backend.main import create_app
from kanban_shared import MongoAsyncBoardStore, SqliteAsyncBoardStore


class IssueModel(BaseModel):
    title: Annotated[str, Field(min_length=1)]
    legacy_id: str | None = None


# ─── Layered configuration precedence & security ─────────────────────────────


def test_config_precedence_global_local_env_override(tmp_path, monkeypatch):
    for var in (
        "CHRONIKON_CONFIG",
        "CHRONIKON_NO_LOCAL_CONFIG",
        "CHRONIKON_MODE",
        "CHRONIKON_STORAGE",
        "CHRONIKON_SQLITE_PATH",
        "CHRONIKON_API_BASE_URL",
        "KANBAN_API_BASE_URL",
        "CHRONIKON_API_TOKEN",
        "KANBAN_API_TOKEN",
        "CHRONIKON_MONGO_URL",
        "KANBAN_MONGO_URL",
        "CHRONIKON_ACTOR",
        "CHRONIKON_BOARD",
    ):
        monkeypatch.delenv(var, raising=False)

    xdg = tmp_path / "xdg"
    gfile = xdg / "chronikon" / "config.toml"
    gfile.parent.mkdir(parents=True)
    gfile.write_text(
        'mode = "local"\n'
        'actor = "global-actor"\n'
        'default_board = "global-board"\n'
        '[local]\n'
        f'sqlite_path = "{tmp_path / "global.db"}"\n'
    )
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))

    # 1. Global config applies in a directory without local override
    other_dir = tmp_path / "other"
    other_dir.mkdir()
    c1 = load_config(cwd=other_dir)
    assert c1.mode == "local"
    assert c1.actor == "global-actor"
    assert c1.default_board == "global-board"
    assert c1.sqlite_path == str(tmp_path / "global.db")

    # 2. Local CWD .chronikon.toml overrides global (walks up to .git boundary)
    proj = tmp_path / "proj"
    (proj / ".git").mkdir(parents=True)
    nested = proj / "sub" / "deep"
    nested.mkdir(parents=True)
    (proj / ".chronikon.toml").write_text(
        'default_board = "issues"\n'
        'actor = "proj-actor"\n'
    )
    c2 = load_config(cwd=nested)
    assert c2.mode == "local"  # inherited from global
    assert c2.actor == "proj-actor"  # overridden locally
    assert c2.default_board == "issues"

    # 3. --no-local-config / allow_local_config=False ignores CWD config
    c3 = load_config(cwd=nested, allow_local_config=False)
    assert c3.actor == "global-actor"
    assert c3.default_board == "global-board"

    # 4. Env overrides local & global
    monkeypatch.setenv("CHRONIKON_ACTOR", "env-actor")
    monkeypatch.setenv("CHRONIKON_API_BASE_URL", "http://127.0.0.1:8765")
    monkeypatch.setenv("CHRONIKON_MODE", "http")
    c4 = load_config(cwd=nested)
    assert c4.mode == "http"
    assert c4.actor == "env-actor"
    assert c4.api_base_url == "http://127.0.0.1:8765"

    # 5. Explicit overrides beat env
    c5 = load_config(cwd=nested, mode="local", actor="cli-actor", sqlite_path=tmp_path / "cli.db")
    assert c5.mode == "local"
    assert c5.actor == "cli-actor"
    assert c5.sqlite_path == str(tmp_path / "cli.db")


def test_local_cwd_config_rejects_inline_token(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty_xdg"))
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / ".chronikon.toml").write_text(
        'mode = "http"\n[http]\nbase_url = "http://127.0.0.1:8765"\ntoken = "secret"\n'
    )
    with pytest.raises(ConfigError, match="refusing inline http.token"):
        load_config(cwd=proj)


def test_ambiguous_env_targets_fail_fast(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "empty_xdg"))
    monkeypatch.delenv("CHRONIKON_MODE", raising=False)
    monkeypatch.delenv("CHRONIKON_STORAGE", raising=False)
    monkeypatch.setenv("CHRONIKON_SQLITE_PATH", str(tmp_path / "a.db"))
    monkeypatch.setenv("KANBAN_MONGO_URL", "mongodb://127.0.0.1:27017")
    with pytest.raises(ConfigError, match="ambiguous storage configuration"):
        load_config(cwd=tmp_path)


# ─── Python SDK parity: embedded SQLite vs embedded Mongo vs remote HTTP ────


@pytest.fixture(params=["sqlite", "mongo", "http_sqlite", "http_mongo"])
async def sdk_client(request, tmp_path, monkeypatch):
    monkeypatch.delenv("KANBAN_API_TOKEN", raising=False)
    monkeypatch.delenv("CHRONIKON_API_TOKEN", raising=False)
    monkeypatch.delenv("KANBAN_ALLOWED_BOARDS", raising=False)
    monkeypatch.delenv("CHRONIKON_ALLOWED_BOARDS", raising=False)

    kind = request.param
    if kind == "sqlite":
        c = chronikon.open_local_async(tmp_path / "sdk.db", actor="sdk-user")
        await c.provision_board(
            IssueModel,
            name="issues",
            statuses=["open", "in_progress", "closed"],
            transitions={"open": ["in_progress"], "in_progress": ["closed"], "closed": []},
            preview_fields=["title"],
            number_prefix="I",
            number_padding=0,
        )
        yield c
        await c.aclose()
    elif kind == "mongo":
        mc = AsyncMongoMockClient()
        store = MongoAsyncBoardStore(mc["sdk_mongo"], client=mc)
        c = chronikon.from_store(store, actor="sdk-user", owns_store=True)
        await c.provision_board(
            IssueModel,
            name="issues",
            statuses=["open", "in_progress", "closed"],
            transitions={"open": ["in_progress"], "in_progress": ["closed"], "closed": []},
            preview_fields=["title"],
            number_prefix="I",
            number_padding=0,
        )
        yield c
        await c.aclose()
    else:
        if kind == "http_sqlite":
            store = SqliteAsyncBoardStore(tmp_path / "http_sdk.db")
        else:
            mc = AsyncMongoMockClient()
            store = MongoAsyncBoardStore(mc["http_sdk_mongo"], client=mc)
        meta = chronikon.BoardMeta(
            name="issues",
            json_schema=IssueModel.model_json_schema(),
            statuses=["open", "in_progress", "closed"],
            transitions={"open": ["in_progress"], "in_progress": ["closed"], "closed": []},
            preview_fields=["title"],
            number_prefix="I",
            number_padding=0,
        )
        await store.provision_board(meta)
        app = create_app()
        app.state.store = store
        http = httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://chronikon.test")
        c = chronikon.connect_http_async("http://chronikon.test", actor="sdk-user", http=http)
        yield c
        await http.aclose()
        await store.close()


async def test_sdk_full_lifecycle_and_error_parity(sdk_client):
    boards = await sdk_client.list_boards()
    assert [b.name for b in boards] == ["issues"]

    schema = await sdk_client.get_board_schema("issues")
    assert schema.number_prefix == "I"
    assert schema.number_padding == 0

    created = await sdk_client.create_card(
        "issues", {"title": "Ship SQLite", "legacy_id": "L-1"}, dedupe_on=["legacy_id"]
    )
    assert created.card_number == "I-1"
    assert created.already_existed is False

    # Idempotent dedupe
    dup = await sdk_client.create_card(
        "issues", {"title": "Ship SQLite", "legacy_id": "L-1"}, dedupe_on=["legacy_id"]
    )
    assert dup.already_existed is True
    assert dup.card_id == created.card_id

    # Update, move, comment by display number I-1
    upd = await sdk_client.update_card("issues", "I-1", {"title": "Ship SQLite v1"})
    assert upd.state.fields["title"] == "Ship SQLite v1"

    moved = await sdk_client.move_card("issues", "I-1", "in_progress", reason="started")
    assert moved.state.status == "in_progress"

    commented = await sdk_client.add_comment("issues", "I-1", "tests green", author="dev")
    assert commented.state.comments[0].comment == "tests green"

    # List, find, get with history, events
    listed = await sdk_client.list_cards("issues", search="SQLite")
    assert len(listed) == 1 and listed[0].card_number == "I-1"

    found = await sdk_client.find_cards("issues", {"legacy_id": "L-1"})
    assert len(found) == 1

    state, history = await sdk_client.get_card("issues", "I-1", include_history=True)
    assert state.status == "in_progress"
    assert history is not None and len(history) == 4

    events = await sdk_client.list_events("issues", card_id="I-1")
    assert len(events) == 4

    # Equivalent typed errors across local & HTTP
    with pytest.raises(FieldValidationError):
        await sdk_client.create_card("issues", {"title": ""})
    with pytest.raises(TransitionNotAllowedError):
        await sdk_client.move_card("issues", "I-1", "open")
    with pytest.raises(CardNotFoundError):
        await sdk_client.get_card("issues", "I-999")
    with pytest.raises(BoardNotInitialized):
        await sdk_client.get_board_schema("nope")


def test_sync_sdk_open_local_context_manager(tmp_path):
    with chronikon.open_local(tmp_path / "sync.db", actor="script") as client:
        client.provision_board(IssueModel, name="tasks", number_prefix="T", number_padding=0)
        res = client.create_card("tasks", {"title": "Sync create"})
        assert res.card_number == "T-1"
        state, hist = client.get_card("tasks", "T-1", include_history=True)
        assert state.fields["title"] == "Sync create"
        assert hist is not None and len(hist) == 1


async def test_local_sdk_board_access_scoping(tmp_path):
    store = SqliteAsyncBoardStore(tmp_path / "scoped.db")
    try:
        admin = chronikon.from_store(store, actor="admin")
        await admin.provision_board(IssueModel, name="allowed")
        await admin.provision_board(IssueModel, name="restricted")

        scoped = chronikon.from_store(store, actor="bot", allowed_boards=["allowed"])
        assert [b.name for b in await scoped.list_boards()] == ["allowed"]
        with pytest.raises(PermissionDeniedError):
            await scoped.list_cards("restricted")
        with pytest.raises(PermissionDeniedError):
            await scoped.create_card("restricted", {"title": "nope"})
    finally:
        await store.close()
