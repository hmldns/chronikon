"""`inspect collections / cards / events` — storage-agnostic inspection CLI."""
from __future__ import annotations
import json

import click
from rich.console import Console
from rich.table import Table

from kanban_shared import BoardNotInitialized, filter_cards
from kanban_shared.db import sync_db as get_db

from ._runtime import open_sync_store, resolve_cli_config

console = Console()


def _parse_filter(values: tuple[str, ...]) -> dict:
    out = {}
    for raw in values:
        if "=" not in raw:
            raise click.BadParameter(f"--filter must be KEY=VALUE, got {raw!r}")
        k, v = raw.split("=", 1)
        out[k.strip()] = v.strip()
    return out


@click.group("inspect")
def inspect_cmd():
    """Browse boards/collections, cards, and events."""


@inspect_cmd.command("collections")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def inspect_collections(ctx: click.Context, as_json: bool):
    """List every registered board in the configured store with summary stats."""
    cfg = resolve_cli_config(ctx, default_mode="mongo")
    store, target = open_sync_store(cfg, mongo_db_getter=get_db)
    try:
        summaries = store.list_boards()
    finally:
        store.close()

    rows = [
        {
            "collection": b.name,
            "board": b.name,
            "version": b.version,
            "card_count": b.card_count,
            "event_count": b.event_count,
            "registered_at": str(b.registered_at),
        }
        for b in summaries
    ]

    if as_json:
        click.echo(json.dumps(rows, indent=2, default=str))
        return

    if not rows:
        console.print(f"[dim](no boards in {target})[/dim]")
        return
    t = Table(title=f"Boards in {target}")
    t.add_column("collection", style="bold cyan")
    t.add_column("version", justify="right")
    t.add_column("cards", justify="right")
    t.add_column("events", justify="right")
    t.add_column("registered")
    for r in rows:
        t.add_row(
            r["collection"],
            str(r.get("version") or "—"),
            str(r.get("card_count") if r.get("card_count") is not None else "—"),
            str(r.get("event_count") or 0),
            str(r.get("registered_at") or ""),
        )
    console.print(t)


@inspect_cmd.command("cards")
@click.argument("collection")
@click.option("--status", default=None)
@click.option("--filter", "filters", multiple=True, help="KEY=VALUE (repeatable).")
@click.option("--search", default=None, help="Case-insensitive text search.")
@click.option("--limit", default=100, type=int)
@click.option("--include-archived/--no-archived", default=False)
@click.option("--include-deleted/--no-deleted", default=False)
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def inspect_cards(
    ctx: click.Context,
    collection: str,
    status: str | None,
    filters: tuple[str, ...],
    search: str | None,
    limit: int,
    include_archived: bool,
    include_deleted: bool,
    as_json: bool,
):
    """List cards in <collection> (after aggregation), optional filters."""
    cfg = resolve_cli_config(ctx, default_mode="mongo")
    store, _ = open_sync_store(cfg, mongo_db_getter=get_db)
    try:
        repo = store.board(collection)
        states = repo.list_all_card_states()
        try:
            preview = repo.get_meta().preview_fields
        except BoardNotInitialized:
            preview = []
    finally:
        store.close()

    states = filter_cards(
        states,
        status=status,
        include_archived=include_archived,
        include_deleted=include_deleted,
        field_filters=_parse_filter(filters),
        search=search,
        limit=limit,
    )

    if as_json:
        click.echo(
            json.dumps(
                [s.model_dump(mode="json") for s in states],
                indent=2,
                default=str,
            )
        )
        return

    t = Table(title=f"{collection}: {len(states)} card(s)")
    t.add_column("number", style="bold")
    t.add_column("card_id", style="bold dim")
    t.add_column("status")
    for f in preview:
        t.add_column(f)
    if not preview:
        t.add_column("fields")

    for s in states:
        row = [s.card_number or "—", s.card_id[:8], s.status]
        if preview:
            for f in preview:
                row.append(str(s.fields.get(f, "—")))
        else:
            row.append(json.dumps(s.fields, default=str))
        t.add_row(*row)
    console.print(t)


@inspect_cmd.command("events")
@click.argument("collection")
@click.option("--card", "card_id", required=True, help="Card UUID or display number.")
@click.option("--json", "as_json", is_flag=True)
@click.pass_context
def inspect_events(ctx: click.Context, collection: str, card_id: str, as_json: bool):
    """Show the ordered event timeline for a card."""
    cfg = resolve_cli_config(ctx, default_mode="mongo")
    store, _ = open_sync_store(cfg, mongo_db_getter=get_db)
    try:
        repo = store.board(collection)
        resolved = repo.resolve_card_id(card_id) or card_id
        events = repo.get_card_events(resolved)
    finally:
        store.close()

    if not events:
        raise click.ClickException(f"no events for card {card_id!r} in {collection!r}")

    if as_json:
        click.echo(
            json.dumps(
                [e.model_dump(mode="json") for e in events],
                indent=2,
                default=str,
            )
        )
        return

    t = Table(title=f"{collection}/{card_id} — {len(events)} event(s)")
    t.add_column("ts", style="dim")
    t.add_column("type", style="bold cyan")
    t.add_column("actor")
    t.add_column("payload")
    for e in events:
        payload = e.model_dump(mode="json")
        for k in ("event_id", "card_id", "type", "actor", "ts", "_doc_type"):
            payload.pop(k, None)
        t.add_row(
            str(e.ts),
            e.type,
            e.actor or "—",
            json.dumps(payload, default=str),
        )
    console.print(t)
