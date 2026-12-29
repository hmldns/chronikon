"""Storage protocols for board discovery/provisioning and per-board operations.

Pure interfaces — no database driver imports. MongoDB, SQLite, and any future
storage adapter implement these protocols so ``kanban_core``, ``kanban_backend``,
``kanban_cli``, ``kanban_mcp``, and the Python SDK share one contract.
"""
from __future__ import annotations
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from datetime import datetime
from typing import Iterable, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from .card_state import CardState
from .events import _EventBase
from .meta import BoardMeta


class BoardSummaryRecord(BaseModel):
    """Storage-agnostic summary row for board discovery."""

    name: str
    version: int
    card_count: int = Field(default=0, ge=0)
    event_count: int = Field(default=0, ge=0)
    statuses: list[str] = Field(default_factory=list)
    preview_fields: list[str] = Field(default_factory=list)
    registered_at: datetime


def format_card_number(namespace: str, sequence: int, padding: int = 3) -> str:
    """Format a monotonic card number with optional zero-padding.

    ``padding <= 1`` emits unpadded numbers (``I-7``); ``padding >= 2``
    zero-pads to that width (``INVOICE-007``).
    """
    if padding <= 1:
        return f"{namespace}-{sequence}"
    return f"{namespace}-{sequence:0{padding}d}"


def parse_card_number_sequence(card_number: str, namespace: str) -> int | None:
    """Extract the trailing positive integer from ``<namespace>-<N>``, else None."""
    prefix = f"{namespace}-"
    if not card_number.startswith(prefix):
        return None
    suffix = card_number[len(prefix) :]
    if not suffix.isdigit():
        return None
    value = int(suffix)
    return value if value > 0 else None


@runtime_checkable
class SyncBoardRepository(Protocol):
    """Sync per-board storage contract."""

    @property
    def board_name(self) -> str: ...

    def write_transaction(self) -> AbstractContextManager[None]: ...

    def get_meta(self) -> BoardMeta: ...

    def upsert_meta(self, meta: BoardMeta) -> None: ...

    def append_event(self, event: _EventBase) -> None: ...

    def append_events(self, events: Iterable[_EventBase]) -> None: ...

    def get_card_events(self, card_id: str) -> list[_EventBase]: ...

    def list_events(
        self,
        *,
        card_id: str | None = None,
        limit: int | None = None,
    ) -> list[_EventBase]: ...

    def get_card_state(self, card_id: str) -> CardState: ...

    def resolve_card_id(self, handle: str) -> str | None: ...

    def list_all_card_states(self) -> list[CardState]: ...

    def allocate_card_number(self, namespace: str, padding: int = 3) -> str: ...

    def ensure_counter_at_least(self, namespace: str, minimum: int) -> int: ...


@runtime_checkable
class AsyncBoardRepository(Protocol):
    """Async per-board storage contract."""

    @property
    def board_name(self) -> str: ...

    def write_transaction(self) -> AbstractAsyncContextManager[None]: ...

    async def get_meta(self) -> BoardMeta: ...

    async def upsert_meta(self, meta: BoardMeta) -> None: ...

    async def append_event(self, event: _EventBase) -> None: ...

    async def append_events(self, events: Iterable[_EventBase]) -> None: ...

    async def get_card_events(self, card_id: str) -> list[_EventBase]: ...

    async def list_events(
        self,
        *,
        card_id: str | None = None,
        limit: int | None = None,
    ) -> list[_EventBase]: ...

    async def get_card_state(self, card_id: str) -> CardState: ...

    async def resolve_card_id(self, handle: str) -> str | None: ...

    async def list_all_card_states(self) -> list[CardState]: ...

    async def allocate_card_number(self, namespace: str, padding: int = 3) -> str: ...

    async def ensure_counter_at_least(self, namespace: str, minimum: int) -> int: ...


@runtime_checkable
class SyncBoardStore(Protocol):
    """Sync multi-board store contract (discovery + provisioning + board access)."""

    def list_boards(self) -> list[BoardSummaryRecord]: ...

    def board_exists(self, board: str) -> bool: ...

    def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta: ...

    def board(self, name: str) -> SyncBoardRepository: ...

    def close(self) -> None: ...


@runtime_checkable
class AsyncBoardStore(Protocol):
    """Async multi-board store contract (discovery + provisioning + board access)."""

    async def list_boards(self) -> list[BoardSummaryRecord]: ...

    async def board_exists(self, board: str) -> bool: ...

    async def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta: ...

    def board(self, name: str) -> AsyncBoardRepository: ...

    async def close(self) -> None: ...
