"""`schema register/show/diff` — board schema lifecycle commands (SQLite or Mongo)."""
from __future__ import annotations
import importlib.util
import inspect
import json
import sys
from pathlib import Path

import click
from pydantic import BaseModel
from rich.console import Console
from rich.json import JSON
from rich.table import Table

from kanban_shared import BoardMeta, BoardNotInitialized
from kanban_shared.db import sync_db as get_db

from ._runtime import open_sync_store, resolve_cli_config

console = Console()


# ─── shared helpers ────────────────────────────────────────────────────


def _load_module(py_path: Path):
    abs_path = py_path.resolve()
    if not abs_path.is_file():
        raise click.ClickException(f"file not found: {abs_path}")
    mod_name = "kanban_schema_" + str(abs_path).replace("/", "_").replace(".", "_")
    spec = importlib.util.spec_from_file_location(mod_name, abs_path)
    if spec is None or spec.loader is None:
        raise click.ClickException(f"could not load module from {abs_path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    try:
        spec.loader.exec_module(module)
    except Exception as e:
        sys.modules.pop(mod_name, None)
        raise click.ClickException(f"import error in {abs_path}: {e}") from e
    return module, abs_path


def _pick_pydantic_class(module, class_name: str | None) -> type[BaseModel]:
    if class_name is not None:
        cls = getattr(module, class_name, None)
        if cls is None:
            raise click.ClickException(f"class {class_name!r} not found in module")
        if not (inspect.isclass(cls) and issubclass(cls, BaseModel)):
            raise click.ClickException(
                f"{class_name!r} is not a pydantic.BaseModel subclass"
            )
        return cls
    candidates = [
        v
        for v in vars(module).values()
        if inspect.isclass(v) and issubclass(v, BaseModel) and v is not BaseModel
    ]
    if not candidates:
        raise click.ClickException(
            "no pydantic.BaseModel subclass found in module — author a class "
            "or pass --class explicitly"
        )
    if len(candidates) > 1:
        names = ", ".join(c.__name__ for c in candidates)
        raise click.ClickException(
            f"multiple BaseModel subclasses found ({names}) — pass --class to pick one"
        )
    return candidates[0]


def _meta_from_module(
    module, schema_cls: type[BaseModel], collection: str, source_path: Path
) -> BoardMeta:
    """Build a BoardMeta from the schema class + optional KANBAN_*/CHRONIKON_* constants."""
    statuses = getattr(module, "CHRONIKON_STATUSES", None) or getattr(
        module, "KANBAN_STATUSES", None
    )
    transitions = getattr(module, "CHRONIKON_TRANSITIONS", None)
    if transitions is None:
        transitions = getattr(module, "KANBAN_TRANSITIONS", None)
    preview = getattr(module, "CHRONIKON_PREVIEW_FIELDS", None)
    if preview is None:
        preview = getattr(module, "KANBAN_PREVIEW_FIELDS", None)
    presentation = getattr(module, "CHRONIKON_PRESENTATION", None)
    if presentation is None:
        presentation = getattr(module, "KANBAN_PRESENTATION", None)
    number_prefix = getattr(module, "CHRONIKON_NUMBER_PREFIX", None)
    if number_prefix is None:
        number_prefix = getattr(module, "KANBAN_NUMBER_PREFIX", None)
    number_padding = getattr(module, "CHRONIKON_NUMBER_PADDING", None)
    if number_padding is None:
        number_padding = getattr(module, "KANBAN_NUMBER_PADDING", None)

    kwargs: dict = {
        "name": collection,
        "json_schema": schema_cls.model_json_schema(),
        "registered_from": str(source_path),
    }
    if statuses is not None:
        kwargs["statuses"] = list(statuses)
    if transitions is not None:
        kwargs["transitions"] = {k: list(v) for k, v in transitions.items()}
    if preview is not None:
        kwargs["preview_fields"] = list(preview)
    if presentation is not None:
        kwargs["presentation"] = presentation
    if number_prefix is not None:
        kwargs["number_prefix"] = str(number_prefix)
    if number_padding is not None:
        kwargs["number_padding"] = int(number_padding)
    return BoardMeta(**kwargs)


# ─── commands ──────────────────────────────────────────────────────────


@click.group("schema")
def schema_cmd():
    """Author / inspect / diff board schemas."""


@schema_cmd.command("register")
@click.argument("pyfile", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--collection", "--board", "-c", "-b", "collection", required=True, help="Board name.")
@click.option("--class", "class_name", default=None, help="Pydantic class name (auto-detect if omitted).")
@click.option("--counter-floor", default=0, type=int, help="Optional minimum card-number counter floor.")
@click.option("--json", "as_json", is_flag=True, help="Output machine-readable JSON.")
@click.pass_context
def schema_register(
    ctx: click.Context,
    pyfile: Path,
    collection: str,
    class_name: str | None,
    counter_floor: int,
    as_json: bool,
):
    """Import a .py file, generate JSON Schema from its Pydantic class,
    and register/update the board metadata in the configured store."""
    module, abs_path = _load_module(pyfile)
    cls = _pick_pydantic_class(module, class_name)
    cfg = resolve_cli_config(ctx, default_mode="mongo")
    store, target = open_sync_store(cfg, mongo_db_getter=get_db)
    try:
        repo = store.board(collection)
        try:
            prior = repo.get_meta()
            meta = _meta_from_module(module, cls, collection, abs_path).model_copy(
                update={"version": prior.version + 1}
            )
        except BoardNotInitialized:
            meta = _meta_from_module(module, cls, collection, abs_path)

        store.provision_board(meta, counter_floor=counter_floor)
    finally:
        store.close()

    if as_json:
        click.echo(
            json.dumps(
                {
                    "collection": collection,
                    "board": collection,
                    "version": meta.version,
                    "class": cls.__name__,
                    "fields": list(cls.model_fields.keys()),
                    "statuses": meta.statuses,
                    "number_prefix": meta.card_number_prefix,
                    "number_padding": meta.number_padding,
                    "registered_from": meta.registered_from,
                },
                indent=2,
            )
        )
        return

    console.print(
        f"[green]✓[/green] Registered [bold]{collection}[/bold] "
        f"(version {meta.version}, {len(cls.model_fields)} fields, "
        f"{len(meta.statuses)} statuses)"
    )
    console.print(f"  Source:  [dim]{abs_path}[/dim]")
    console.print(f"  Store:   [dim]{target} ({collection})[/dim]")


@schema_cmd.command("show")
@click.argument("collection")
@click.option("--json", "as_json", is_flag=True, help="Output raw metadata as JSON.")
@click.pass_context
def schema_show(ctx: click.Context, collection: str, as_json: bool):
    """Pretty-print the registered schema metadata for a board."""
    cfg = resolve_cli_config(ctx, default_mode="mongo")
    store, _ = open_sync_store(cfg, mongo_db_getter=get_db)
    try:
        try:
            meta = store.board(collection).get_meta()
        except BoardNotInitialized as e:
            raise click.ClickException(f"no _meta on collection {collection!r}") from e
    finally:
        store.close()

    if as_json:
        click.echo(
            json.dumps(meta.model_dump(by_alias=True, mode="json"), indent=2, default=str)
        )
        return

    t = Table(title=f"Board: {meta.name} (v{meta.version})", show_header=False)
    t.add_column(style="bold cyan")
    t.add_column()
    t.add_row("statuses", ", ".join(meta.statuses))
    t.add_row(
        "transitions",
        "\n".join(
            f"{k} → {', '.join(v) if v else '(terminal)'}"
            for k, v in meta.transitions.items()
        )
        or "(none — all allowed)",
    )
    t.add_row("preview_fields", ", ".join(meta.preview_fields) or "(all)")
    t.add_row("numbering", f"{meta.card_number_prefix}-N (padding={meta.number_padding})")
    t.add_row("views", ", ".join(v.id for v in meta.presentation.views) or "(default board)")
    t.add_row("default_view", meta.presentation.default_view or "(first view)")
    t.add_row("registered_from", meta.registered_from or "(unknown)")
    t.add_row("registered_at", str(meta.registered_at))
    console.print(t)

    console.print("\n[bold]Fields:[/bold]")
    console.print(
        JSON(json.dumps(meta.json_schema.get("properties", {}), indent=2, default=str))
    )


@schema_cmd.command("diff")
@click.argument("collection")
@click.argument("pyfile", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--class", "class_name", default=None)
@click.pass_context
def schema_diff(ctx: click.Context, collection: str, pyfile: Path, class_name: str | None):
    """Compare the registered schema vs the one in <pyfile>."""
    cfg = resolve_cli_config(ctx, default_mode="mongo")
    store, _ = open_sync_store(cfg, mongo_db_getter=get_db)
    try:
        try:
            prior = store.board(collection).get_meta()
        except BoardNotInitialized:
            console.print(
                f"[yellow]No _meta for {collection!r} — registration would be a fresh write.[/yellow]"
            )
            return
    finally:
        store.close()

    module, abs_path = _load_module(pyfile)
    cls = _pick_pydantic_class(module, class_name)
    candidate = _meta_from_module(module, cls, collection, abs_path)

    t = Table(title=f"Schema diff: {collection} (v{prior.version})")
    t.add_column("field", style="bold cyan")
    t.add_column("current")
    t.add_column("candidate (file)")

    def add(field, before, after):
        marker = "" if before == after else " [yellow]CHANGED[/yellow]"
        t.add_row(field + marker, str(before), str(after))

    add("statuses", prior.statuses, candidate.statuses)
    add("transitions", prior.transitions, candidate.transitions)
    add("preview_fields", prior.preview_fields, candidate.preview_fields)
    add("number_prefix", prior.number_prefix, candidate.number_prefix)
    add("number_padding", prior.number_padding, candidate.number_padding)
    add("presentation", prior.presentation.model_dump(), candidate.presentation.model_dump())
    prior_props = set(prior.json_schema.get("properties", {}).keys())
    cand_props = set(candidate.json_schema.get("properties", {}).keys())
    add("fields", sorted(prior_props), sorted(cand_props))
    if prior_props != cand_props:
        added = cand_props - prior_props
        removed = prior_props - cand_props
        if added:
            t.add_row("  + added", "", ", ".join(sorted(added)))
        if removed:
            t.add_row("  - removed", ", ".join(sorted(removed)), "")

    console.print(t)
