"""Public embedding API for hosts that mount the kanban surface in-process.

Re-exports the composable write + read routers and their dependency bundle,
adds a combined ``build_kanban_router`` (the full command + query surface), and
a ``provision_board`` helper that works with either an :class:`AsyncBoardStore`
or a raw Motor database handle (backward compatible).
"""
from __future__ import annotations
import inspect
from typing import Any, Callable

from fastapi import APIRouter

from kanban_shared import AsyncBoardStore, BoardMeta, MongoAsyncBoardStore

from .routes.commands import KanbanRouterDeps, build_command_router
from .routes.queries import build_query_router

__all__ = [
    "KanbanRouterDeps",
    "build_command_router",
    "build_query_router",
    "build_kanban_router",
    "provision_board",
]


def _is_async_board_store(obj: Any) -> bool:
    """True when ``obj`` implements :class:`AsyncBoardStore` statically.

    Motor and pymongo database handles implement ``__getattr__`` to return
    collection proxies for arbitrary attribute names (and real Motor
    collections even define ``__call__`` to raise a friendly TypeError),
    which fools Python 3.11's ``isinstance(obj, AsyncBoardStore)`` check.
    ``inspect.getattr_static`` inspects the class/instance dict without
    triggering ``__getattr__``.
    """
    for attr in ("list_boards", "board_exists", "provision_board", "board", "close"):
        try:
            inspect.getattr_static(obj, attr)
        except AttributeError:
            return False
    return True


def build_kanban_router(deps: KanbanRouterDeps | None = None) -> APIRouter:
    """Composable router for embedding hosts: full command + query surface."""
    deps = deps or KanbanRouterDeps()
    router = APIRouter()
    router.include_router(build_command_router(deps))
    router.include_router(build_query_router(deps))
    return router


async def provision_board(
    db_or_store: Any,
    meta: BoardMeta,
    *,
    collection_for: Callable[[str], str] = lambda board: board,
    counter_floor: int = 0,
) -> BoardMeta:
    """Register ``meta`` and initialize the counter for a board through the
    storage protocol. Accepts either an :class:`AsyncBoardStore` (SQLite,
    Mongo, custom) or a Motor database handle (backward-compatible).
    """
    if _is_async_board_store(db_or_store):
        return await db_or_store.provision_board(meta, counter_floor=counter_floor)
    store = MongoAsyncBoardStore(db_or_store, collection_for=collection_for)
    return await store.provision_board(meta, counter_floor=counter_floor)
