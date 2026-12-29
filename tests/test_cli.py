"""CLI tests — schema register/show + inspect, exercised via CliRunner.

Uses mongomock for the sync pymongo client (the CLI uses sync), patched
in via monkeypatch.
"""
from __future__ import annotations
import json
from pathlib import Path

import pytest
from click.testing import CliRunner
import mongomock

from kanban_cli.main import main
from kanban_shared import db as shared_db


REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = REPO_ROOT / "examples" / "invoice.py"


@pytest.fixture
def mock_db(monkeypatch):
    """Replace MongoDB with mongomock everywhere the CLI touches it.

    The CLI sub-commands import the connection helpers directly (``from
    kanban_shared.db import sync_db as get_db``), so the name is bound at
    each consumer module's level. We have to patch each consumer too —
    patching ``shared_db.sync_db`` alone wouldn't affect the already-imported
    references.
    """
    from kanban_cli import schema_cmd, inspect_cmd
    client = mongomock.MongoClient()
    db = client["test_db"]
    monkeypatch.setattr(shared_db, "sync_client", lambda url=None: client)
    monkeypatch.setattr(shared_db, "sync_db", lambda c=None, n=None: db)
    monkeypatch.setattr(schema_cmd, "get_db", lambda c=None, n=None: db)
    monkeypatch.setattr(inspect_cmd, "get_db", lambda c=None, n=None: db)
    return db


@pytest.fixture
def runner():
    return CliRunner()


class TestSchemaRegister:
    def test_register_example_invoice_json_output(self, runner, mock_db):
        r = runner.invoke(
            main,
            ["schema", "register", str(EXAMPLE), "--collection", "invoice", "--json"],
        )
        assert r.exit_code == 0, r.output
        payload = json.loads(r.output)
        assert payload["collection"] == "invoice"
        assert payload["version"] == 1
        assert payload["class"] == "InvoiceCardSchema"
        assert "client" in payload["fields"]
        assert "lane" in payload["fields"]
        assert payload["statuses"] == [
            "todo", "in_progress", "awaiting_customer", "done", "archived"
        ]
        assert payload["registered_from"].endswith("invoice.py")

    def test_register_bumps_version(self, runner, mock_db):
        runner.invoke(main, ["schema", "register", str(EXAMPLE), "--collection", "invoice"])
        r = runner.invoke(
            main,
            ["schema", "register", str(EXAMPLE), "--collection", "invoice", "--json"],
        )
        assert r.exit_code == 0
        assert json.loads(r.output)["version"] == 2

    def test_register_missing_file(self, runner, mock_db):
        r = runner.invoke(
            main,
            ["schema", "register", "/nonexistent.py", "--collection", "x"],
        )
        assert r.exit_code != 0

    def test_register_module_without_basemodel_errors(self, runner, mock_db, tmp_path):
        bad = tmp_path / "bad.py"
        bad.write_text("X = 1\n")
        r = runner.invoke(
            main,
            ["schema", "register", str(bad), "--collection", "x"],
        )
        assert r.exit_code != 0
        assert "no pydantic.BaseModel" in r.output


class TestSchemaShow:
    def test_show_missing_collection(self, runner, mock_db):
        r = runner.invoke(
            main, ["schema", "show", "doesnt-exist", "--json"]
        )
        assert r.exit_code != 0
        assert "no _meta" in r.output

    def test_show_after_register(self, runner, mock_db):
        runner.invoke(main, ["schema", "register", str(EXAMPLE), "--collection", "invoice"])
        r = runner.invoke(main, ["schema", "show", "invoice", "--json"])
        assert r.exit_code == 0
        payload = json.loads(r.output)
        assert payload["name"] == "invoice"
        assert payload["version"] == 1
        assert "json_schema" in payload


class TestInspect:
    def test_collections_empty_db(self, runner, mock_db):
        r = runner.invoke(main, ["inspect", "collections", "--json"])
        assert r.exit_code == 0
        assert json.loads(r.output) == []

    def test_collections_after_register(self, runner, mock_db):
        runner.invoke(main, ["schema", "register", str(EXAMPLE), "--collection", "invoice"])
        r = runner.invoke(main, ["inspect", "collections", "--json"])
        assert r.exit_code == 0
        rows = json.loads(r.output)
        assert len(rows) == 1
        assert rows[0]["collection"] == "invoice"
        assert rows[0]["version"] == 1
        assert rows[0]["card_count"] == 0
        assert rows[0]["event_count"] == 0

    def test_cards_empty(self, runner, mock_db):
        runner.invoke(main, ["schema", "register", str(EXAMPLE), "--collection", "invoice"])
        r = runner.invoke(main, ["inspect", "cards", "invoice", "--json"])
        assert r.exit_code == 0
        assert json.loads(r.output) == []


class TestProbe:
    def test_probe_passes_http_api_options(self, runner, monkeypatch):
        from kanban_cli import probe_cmd

        captured: dict = {}

        async def _fake_probe(collection, tool, kwargs, api_base_url, api_token, actor):
            captured.update(
                collection=collection,
                tool=tool,
                kwargs=kwargs,
                api_base_url=api_base_url,
                api_token=api_token,
                actor=actor,
            )
            return {"ok": True}

        monkeypatch.setattr(probe_cmd, "_probe", _fake_probe)
        r = runner.invoke(
            main,
            [
                "probe", "invoice", "create_card",
                "-f", "client=acme", "-f", "hours=12",
                "--api-base-url", "http://127.0.0.1:8765",
                "--api-token", "tok",
                "--actor", "cli-test",
                "--json",
            ],
        )
        assert r.exit_code == 0, r.output
        assert json.loads(r.output) == {"ok": True}
        assert captured == {
            "collection": "invoice",
            "tool": "create_card",
            "kwargs": {"fields": {"client": "acme", "hours": 12}},
            "api_base_url": "http://127.0.0.1:8765",
            "api_token": "tok",
            "actor": "cli-test",
        }
