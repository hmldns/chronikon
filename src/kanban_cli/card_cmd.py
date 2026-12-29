"""First-class ``card`` and ``board`` CLI commands with stable JSON & exit codes.

Works identically against local SQLite, remote HTTP, or MongoDB via the shared
layered config resolver (CLI flags > env > CWD ``.chronikon.toml`` > global
``~/.config/chronikon/config.toml``).
"""
from __future__ import annotations
import json
from typing import Any

import click
from rich.console import Console
from rich.json import JSON
from rich.table import Table

from chronikon.sdk import ChronikonClient, from_resolved_config_async
from kanban_shared.config import ConfigError

from ._runtime import (
    EXIT_USAGE,
    cli_exit,
    handle_error,
    parse_kv_pairs,
    resolve_cli_config,
)

console = Console()


def _open_client(
    ctx: click.Context, *, board: str | None = None, as_json: bool = False
) -> tuple[ChronikonClient, str | None]:
    try:
        cfg = resolve_cli_config(ctx, default_mode="local", default_board=board)
        client = ChronikonClient(from_resolved_config_async(cfg))
    except Exception as e:
        handle_error(e, as_json=as_json)
        raise  # unreachable
    return client, (board or cfg.default_board)


def _require_board(board: str | None, *, as_json: bool) -> str:
    if not board:
        cli_exit(
            EXIT_USAGE,
            "board is required (pass --board/-b or set default_board in .chronikon.toml / config.toml)",
            as_json=as_json,
        )
    assert board is not None
    return board


# ─── board group ──────────────────────────────────────────────────────────


@click.group("board")
def board_cmd():
    """List and inspect boards across local SQLite, HTTP, or Mongo."""


@board_cmd.command("list")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def board_list(ctx: click.Context, as_json: bool):
    client, _ = _open_client(ctx, as_json=as_json)
    try:
        boards = client.list_boards()
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps([b.model_dump(mode="json") for b in boards], indent=2))
        return

    if not boards:
        console.print("[dim](no boards)[/dim]")
        return
    t = Table(title="Boards")
    t.add_column("board", style="bold cyan")
    t.add_column("version", justify="right")
    t.add_column("cards", justify="right")
    t.add_column("events", justify="right")
    t.add_column("statuses")
    for b in boards:
        t.add_row(b.name, str(b.version), str(b.card_count), str(b.event_count), ", ".join(b.statuses))
    console.print(t)


@board_cmd.command("show")
@click.argument("board", required=False, default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def board_show(ctx: click.Context, board: str | None, as_json: bool):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        meta = client.get_board_schema(target)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(meta.model_dump(by_alias=True, mode="json"), indent=2))
        return
    console.print(JSON(json.dumps(meta.model_dump(by_alias=True, mode="json"))))


# ─── card group ───────────────────────────────────────────────────────────


@click.group("card")
def card_cmd():
    """Create, list, inspect, move, comment, archive, delete, and search cards."""


@card_cmd.command("list")
@click.option("--board", "-b", default=None, help="Board name (or default_board from config).")
@click.option("--status", default=None)
@click.option("--filter", "filters", multiple=True, help="KEY=VALUE or KEY__op=VALUE.")
@click.option("--search", default=None, help="Case-insensitive text search.")
@click.option("--include-archived", is_flag=True, default=False)
@click.option("--include-deleted", is_flag=True, default=False)
@click.option("--limit", default=200, type=int)
@click.option("--offset", default=0, type=int)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_list(
    ctx: click.Context,
    board: str | None,
    status: str | None,
    filters: tuple[str, ...],
    search: str | None,
    include_archived: bool,
    include_deleted: bool,
    limit: int,
    offset: int,
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        field_filters = parse_kv_pairs(filters) if filters else None
        cards = client.list_cards(
            target,
            status=status,
            include_archived=include_archived,
            include_deleted=include_deleted,
            field_filters=field_filters,
            search=search,
            limit=limit,
            offset=offset,
        )
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps([c.model_dump(mode="json") for c in cards], indent=2))
        return

    t = Table(title=f"{target}: {len(cards)} card(s)")
    t.add_column("number", style="bold cyan")
    t.add_column("status")
    t.add_column("fields")
    for c in cards:
        t.add_row(c.card_number or c.card_id[:8], c.status, json.dumps(c.fields, default=str))
    console.print(t)


@card_cmd.command("search")
@click.argument("query")
@click.option("--board", "-b", default=None)
@click.option("--status", default=None)
@click.option("--include-archived", is_flag=True, default=False)
@click.option("--limit", default=200, type=int)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_search(
    ctx: click.Context,
    query: str,
    board: str | None,
    status: str | None,
    include_archived: bool,
    limit: int,
    as_json: bool,
):
    """Search cards by substring across numbers, fields, status, and comments."""
    ctx.invoke(
        card_list,
        board=board,
        status=status,
        filters=(),
        search=query,
        include_archived=include_archived,
        include_deleted=False,
        limit=limit,
        offset=0,
        as_json=as_json,
    )


@card_cmd.command("get")
@click.argument("handle")
@click.option("--board", "-b", default=None)
@click.option("--history", is_flag=True, default=False, help="Include raw event history.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_get(
    ctx: click.Context, handle: str, board: str | None, history: bool, as_json: bool
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        state, events = client.get_card(target, handle, include_history=history)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    payload: dict[str, Any] = {"state": state.model_dump(mode="json")}
    if events is not None:
        payload["events"] = [e.model_dump(mode="json") for e in events]

    if as_json:
        click.echo(json.dumps(payload, indent=2))
        return
    console.print(JSON(json.dumps(payload)))


@card_cmd.command("create")
@click.option("--board", "-b", default=None)
@click.option("--field", "-f", "fields_args", multiple=True, required=True, help="KEY=VALUE (JSON-parsed).")
@click.option("--status", "initial_status", default=None, help="Initial status.")
@click.option("--dedupe-on", multiple=True, help="Field name to deduplicate on (repeatable).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_create(
    ctx: click.Context,
    board: str | None,
    fields_args: tuple[str, ...],
    initial_status: str | None,
    dedupe_on: tuple[str, ...],
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        fields = parse_kv_pairs(fields_args)
        result = client.create_card(
            target,
            fields,
            initial_status=initial_status,
            dedupe_on=list(dedupe_on) if dedupe_on else None,
        )
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    tag = " (existing)" if result.already_existed else ""
    console.print(
        f"[green]✓[/green] {result.card_number or result.card_id}{tag} [{result.state.status}]"
    )


@card_cmd.command("update")
@click.argument("handle")
@click.option("--board", "-b", default=None)
@click.option("--field", "-f", "fields_args", multiple=True, required=True, help="KEY=VALUE (JSON-parsed).")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_update(
    ctx: click.Context,
    handle: str,
    board: str | None,
    fields_args: tuple[str, ...],
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        result = client.update_card(target, handle, parse_kv_pairs(fields_args))
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    console.print(f"[green]✓[/green] Updated {result.card_number or result.card_id}")


@card_cmd.command("move")
@click.argument("handle")
@click.argument("status")
@click.option("--board", "-b", default=None)
@click.option("--reason", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_move(
    ctx: click.Context,
    handle: str,
    status: str,
    board: str | None,
    reason: str | None,
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        result = client.move_card(target, handle, status, reason=reason)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    console.print(
        f"[green]✓[/green] {result.card_number or result.card_id} -> [bold]{result.state.status}[/bold]"
    )


@card_cmd.command("comment")
@click.argument("handle")
@click.argument("text")
@click.option("--board", "-b", default=None)
@click.option("--author", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_comment(
    ctx: click.Context,
    handle: str,
    text: str,
    board: str | None,
    author: str | None,
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        result = client.add_comment(target, handle, text, author=author)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    console.print(f"[green]✓[/green] Commented on {result.card_number or result.card_id}")


@card_cmd.command("archive")
@click.argument("handle")
@click.option("--board", "-b", default=None)
@click.option("--reason", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_archive(
    ctx: click.Context,
    handle: str,
    board: str | None,
    reason: str | None,
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        result = client.archive_card(target, handle, reason=reason)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    console.print(f"[green]✓[/green] Archived {result.card_number or result.card_id}")


@card_cmd.command("delete")
@click.argument("handle")
@click.option("--board", "-b", default=None)
@click.option("--reason", default=None)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_delete(
    ctx: click.Context,
    handle: str,
    board: str | None,
    reason: str | None,
    as_json: bool,
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        result = client.delete_card(target, handle, reason=reason)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps(result.model_dump(mode="json"), indent=2))
        return
    console.print(f"[green]✓[/green] Deleted {result.card_number or result.card_id}")


@card_cmd.command("history")
@click.argument("handle")
@click.option("--board", "-b", default=None)
@click.option("--limit", default=500, type=int)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def card_history(
    ctx: click.Context, handle: str, board: str | None, limit: int, as_json: bool
):
    client, resolved = _open_client(ctx, board=board, as_json=as_json)
    target = _require_board(resolved, as_json=as_json)
    try:
        events = client.list_events(target, card_id=handle, limit=limit)
    except Exception as e:
        handle_error(e, as_json=as_json)
        return
    finally:
        client.close()

    if as_json:
        click.echo(json.dumps([e.model_dump(mode="json") for e in events], indent=2))
        return

    t = Table(title=f"{target}/{handle} — {len(events)} event(s)")
    t.add_column("ts", style="dim")
    t.add_column("type", style="bold cyan")
    t.add_column("actor")
    t.add_column("payload")
    for e in events:
        payload = e.model_dump(mode="json")
        for k in ("event_id", "card_id", "type", "actor", "ts", "_doc_type"):
            payload.pop(k, None)
        t.add_row(str(e.ts), e.type, e.actor or "—", json.dumps(payload, default=str))
    console.print(t)
