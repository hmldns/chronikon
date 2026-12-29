"""Shared CLI runtime helpers: config resolution, store creation, and exit codes."""
from __future__ import annotations
import json
import sys
from typing import Any

import click

from kanban_core import (
    CardNotFoundError,
    CommandError,
    FieldValidationError,
    InvalidStatusError,
    PermissionDeniedError,
    TransitionNotAllowedError,
    UnknownFieldError,
)
from kanban_shared import (
    BoardNotInitialized,
    MongoSyncBoardStore,
    SqliteSyncBoardStore,
    SyncBoardStore,
)
from kanban_shared.config import ConfigError, ResolvedConfig, StorageMode, load_config

# Stable documented CLI exit codes
EXIT_OK = 0
EXIT_USAGE = 2
EXIT_NOT_FOUND = 3
EXIT_VALIDATION = 4
EXIT_CONFLICT = 5
EXIT_FORBIDDEN = 6


def cli_exit(code: int, message: str, *, as_json: bool = False) -> None:
    if as_json:
        click.echo(json.dumps({"error": message, "exit_code": code}, indent=2))
    else:
        click.echo(f"Error: {message}", err=True)
    sys.exit(code)


def handle_error(exc: Exception, *, as_json: bool = False) -> None:
    if isinstance(exc, ConfigError):
        cli_exit(EXIT_USAGE, str(exc), as_json=as_json)
    if isinstance(exc, (BoardNotInitialized, CardNotFoundError)):
        cli_exit(EXIT_NOT_FOUND, str(exc), as_json=as_json)
    if isinstance(exc, (FieldValidationError, UnknownFieldError, InvalidStatusError)):
        cli_exit(EXIT_VALIDATION, str(exc), as_json=as_json)
    if isinstance(exc, TransitionNotAllowedError):
        cli_exit(EXIT_CONFLICT, str(exc), as_json=as_json)
    if isinstance(exc, PermissionDeniedError):
        cli_exit(EXIT_FORBIDDEN, str(exc), as_json=as_json)
    if isinstance(exc, CommandError):
        cli_exit(EXIT_VALIDATION, str(exc), as_json=as_json)
    raise exc


def resolve_cli_config(
    ctx: click.Context | None,
    *,
    default_mode: StorageMode | None = "local",
    **extra: Any,
) -> ResolvedConfig:
    opts: dict[str, Any] = dict((ctx.obj or {}) if ctx is not None else {})
    for k, v in extra.items():
        if v is not None:
            opts[k] = v
    return load_config(
        config_path=opts.get("config_path"),
        allow_local_config=opts.get("allow_local_config", True),
        default_mode=default_mode,
        mode=opts.get("mode"),
        sqlite_path=opts.get("sqlite_path"),
        api_base_url=opts.get("api_base_url"),
        api_token=opts.get("api_token"),
        mongo_url=opts.get("mongo_url"),
        db_name=opts.get("db_name"),
        default_board=opts.get("default_board"),
        actor=opts.get("actor"),
    )


def open_sync_store(
    cfg: ResolvedConfig,
    *,
    mongo_db_getter: Any = None,
) -> tuple[SyncBoardStore, str]:
    """Open a sync board store for schema/inspect operations.

    Returns ``(store, display_target)``.
    """
    if cfg.mode == "local":
        store = SqliteSyncBoardStore(cfg.sqlite_path)
        return store, f"sqlite:{store.path}"
    if cfg.mode == "mongo":
        if mongo_db_getter is not None and cfg.mongo_url is None and cfg.db_name == "chronikon":
            db = mongo_db_getter()
            return MongoSyncBoardStore(db), f"mongo:{getattr(db, 'name', cfg.db_name)}"
        if mongo_db_getter is not None:
            # Support test monkeypatches where get_db accepts (client, db_name)
            try:
                from kanban_shared.db import sync_client

                client = sync_client(cfg.mongo_url) if cfg.mongo_url else None
                db = mongo_db_getter(client, cfg.db_name) if client is not None else mongo_db_getter()
                return MongoSyncBoardStore(db, client=client), f"mongo:{getattr(db, 'name', cfg.db_name)}"
            except TypeError:
                db = mongo_db_getter()
                return MongoSyncBoardStore(db), f"mongo:{getattr(db, 'name', cfg.db_name)}"
        from kanban_shared.db import sync_client, sync_db

        client = sync_client(cfg.mongo_url)
        db = sync_db(client, cfg.db_name)
        return MongoSyncBoardStore(db, client=client), f"mongo:{db.name}"
    raise ConfigError(
        f"this command requires a storage backend ('local' SQLite or 'mongo'), not {cfg.mode!r}"
    )


def parse_kv_pairs(values: tuple[str, ...]) -> dict[str, Any]:
    """Parse ``KEY=VALUE`` pairs with JSON value decoding (plain strings pass through)."""
    out: dict[str, Any] = {}
    for raw in values:
        if "=" not in raw:
            raise click.BadParameter(f"expected KEY=VALUE, got {raw!r}")
        k, v = raw.split("=", 1)
        v = v.strip()
        try:
            out[k.strip()] = json.loads(v)
        except json.JSONDecodeError:
            out[k.strip()] = v
    return out
