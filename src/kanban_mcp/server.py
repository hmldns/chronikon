"""MCP server entrypoint (``chronikon-mcp`` / ``kanban-mcp``).

Supports two explicit modes resolved via the shared layered config
(CLI flags > env > CWD ``.chronikon.toml`` > global ``~/.config/chronikon/config.toml``):

  1. **HTTP mode** (hosted default): talks to the backend HTTP API via
     ``KANBAN_API_BASE_URL`` / ``CHRONIKON_API_BASE_URL`` (+ optional bearer).
  2. **Local mode** (explicit opt-in via ``--mode local`` / ``--sqlite`` /
     config file): talks in-process to ``CommandService`` + ``QueryService``
     over a private local SQLite store. Database drivers stay outside tool
     handlers.

Both modes enforce board scoping (``allowed_boards``) at startup and on every
read/write tool call.
"""
from __future__ import annotations
import argparse
import os
import sys

from mcp.server.fastmcp import FastMCP

from kanban_shared import BoardMeta, SqliteAsyncBoardStore, SqliteSyncBoardStore
from kanban_shared.config import ConfigError, ResolvedConfig, load_config

from .client import BoardOperations, KanbanApiClient, LocalBoardClient
from .tools import register_tools


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(prog="chronikon-mcp")
    p.add_argument(
        "--collection",
        "--board",
        dest="collection",
        default=None,
        help="Board name. Defaults to default_board from CWD/global config.",
    )
    p.add_argument("--config", default=None, help="Explicit TOML config file path.")
    p.add_argument(
        "--no-local-config",
        action="store_true",
        help="Ignore .chronikon.toml / chronikon.toml in CWD.",
    )
    p.add_argument(
        "--mode",
        choices=["http", "local", "sqlite"],
        default=None,
        help="Explicit transport/storage mode (http or local/sqlite).",
    )
    p.add_argument(
        "--sqlite",
        dest="sqlite_path",
        default=None,
        help="Local SQLite database path (implies local mode unless --mode set).",
    )
    p.add_argument("--api-base-url", default=None, help="Override API base URL.")
    p.add_argument("--api-token", default=None, help="Override API bearer token.")
    p.add_argument(
        "--actor",
        default=None,
        help="Actor stamped on every write. Defaults to `mcp:<board>`.",
    )
    p.add_argument(
        "--allowed-boards",
        default=None,
        help="Comma-separated board allowlist enforced on reads and writes.",
    )
    return p.parse_args(argv)


def _fetch_meta_http(base_url: str, collection: str, token: str | None) -> BoardMeta:
    import httpx

    headers = {"Authorization": f"Bearer {token}"} if token else {}
    url = f"{base_url.rstrip('/')}/api/boards/{collection}/schema"
    resp = httpx.get(url, headers=headers, timeout=30.0)
    resp.raise_for_status()
    return BoardMeta.model_validate(resp.json())


def _fetch_meta_local(sqlite_path: str | None, collection: str) -> BoardMeta:
    store = SqliteSyncBoardStore(sqlite_path)
    try:
        return store.board(collection).get_meta()
    finally:
        store.close()


def build_mcp_server(
    cfg: ResolvedConfig,
    board: str,
    *,
    meta: BoardMeta | None = None,
) -> tuple[FastMCP, BoardOperations]:
    """Construct a configured ``FastMCP`` + ``BoardOperations`` for ``board``."""
    allowed = cfg.allowed_boards
    if allowed is not None and board not in allowed:
        raise PermissionError(
            f"board {board!r} is not permitted by allowed_boards={list(allowed)}"
        )

    actor = cfg.actor or f"mcp:{board}"
    if cfg.mode == "http":
        assert cfg.api_base_url is not None
        board_meta = meta or _fetch_meta_http(cfg.api_base_url, board, cfg.api_token)
        client: BoardOperations = KanbanApiClient(
            cfg.api_base_url, board, token=cfg.api_token, actor=actor
        )
    elif cfg.mode == "local":
        board_meta = meta or _fetch_meta_local(cfg.sqlite_path, board)
        store = SqliteAsyncBoardStore(cfg.sqlite_path)
        client = LocalBoardClient(
            store,
            board,
            actor=actor,
            allowed_boards=allowed or (board,),
            owns_store=True,
        )
    else:
        raise ConfigError(
            f"MCP server supports 'http' or 'local' mode, not {cfg.mode!r}; "
            "use HTTP mode against the backend for hosted MongoDB deployments"
        )

    mcp = FastMCP(f"kanban-{board}")
    register_tools(mcp, client, board_meta, actor=actor)
    return mcp, client


def main(argv: list[str] | None = None) -> None:
    args = _parse_args(argv)
    allowed_override = (
        [b.strip() for b in args.allowed_boards.split(",") if b.strip()]
        if args.allowed_boards
        else None
    )
    try:
        cfg = load_config(
            config_path=args.config,
            allow_local_config=not args.no_local_config,
            mode=args.mode,
            sqlite_path=args.sqlite_path,
            api_base_url=args.api_base_url,
            api_token=args.api_token,
            default_board=args.collection,
            actor=args.actor,
            allowed_boards=allowed_override,
        )
    except ConfigError as e:
        print(f"[chronikon-mcp] configuration error: {e}", file=sys.stderr)
        sys.exit(2)

    board = args.collection or cfg.default_board
    if not board:
        print(
            "[chronikon-mcp] board name is required (pass --collection/--board or "
            "set default_board in .chronikon.toml / ~/.config/chronikon/config.toml)",
            file=sys.stderr,
        )
        sys.exit(2)

    try:
        mcp, _client = build_mcp_server(cfg, board)
    except Exception as e:  # noqa: BLE001 — surface startup failure to MCP client
        target = cfg.api_base_url if cfg.mode == "http" else cfg.sqlite_path
        print(
            f"[chronikon-mcp] could not initialize board {board!r} "
            f"(mode={cfg.mode}, target={target!r}): {e}",
            file=sys.stderr,
        )
        sys.exit(2)

    mcp.run()


if __name__ == "__main__":
    main()
