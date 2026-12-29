"""``QueryService`` — shared read-side service across HTTP, SDK, CLI, and MCP.

Sits alongside :class:`CommandService` on top of ``AsyncBoardStore`` so board
discovery, schema retrieval, card listing/filtering/search, handle resolution
(UUID ``card_id`` or display ``card_number``), and ordered event replay follow
one consistent contract and respect board-level access controls.
"""
from __future__ import annotations
from typing import Any, Callable, Iterable

from kanban_shared import (
    AsyncBoardStore,
    BoardMeta,
    BoardNotInitialized,
    BoardSummaryRecord,
    CardNotFound,
    CardState,
    card_url,
    filter_cards,
)
from kanban_shared.events import _EventBase

from .commands import CardNotFoundError, PermissionDeniedError

BoardAccessFn = Callable[[str], bool]


class QueryService:
    """Async read-side service bound to an :class:`AsyncBoardStore`."""

    def __init__(
        self,
        store: AsyncBoardStore,
        *,
        allowed_boards: Iterable[str] | None = None,
        can_read_board: BoardAccessFn | None = None,
    ) -> None:
        self._store = store
        self._allowed: set[str] | None = (
            set(allowed_boards) if allowed_boards is not None else None
        )
        self._can_read_board = can_read_board

    def _is_allowed(self, board: str) -> bool:
        if self._allowed is not None and board not in self._allowed:
            return False
        if self._can_read_board is not None and not self._can_read_board(board):
            return False
        return True

    def _require_access(self, board: str) -> None:
        if not self._is_allowed(board):
            raise PermissionDeniedError(f"read access denied for board {board!r}")

    async def list_boards(self) -> list[BoardSummaryRecord]:
        """List accessible boards sorted by name (enforces access on discovery)."""
        boards = await self._store.list_boards()
        return [b for b in boards if self._is_allowed(b.name)]

    async def get_board_schema(self, board: str) -> BoardMeta:
        """Fetch ``BoardMeta`` for ``board``."""
        self._require_access(board)
        return await self._store.board(board).get_meta()

    async def list_cards(
        self,
        board: str,
        *,
        status: str | None = None,
        include_archived: bool = False,
        include_deleted: bool = False,
        field_filters: dict[str, Any] | None = None,
        search: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[CardState]:
        """List aggregated cards, newest-updated first, with filtering & search."""
        self._require_access(board)
        repo = self._store.board(board)
        # Ensure board exists (raises BoardNotInitialized if unregistered).
        await repo.get_meta()
        states = await repo.list_all_card_states()
        states.sort(key=lambda s: s.updated_at, reverse=True)
        return filter_cards(
            states,
            status=status,
            include_archived=include_archived,
            include_deleted=include_deleted,
            field_filters=field_filters,
            search=search,
            limit=limit,
            offset=offset,
        )

    async def find_cards(
        self,
        board: str,
        match: dict[str, Any],
        *,
        include_archived: bool = False,
        include_deleted: bool = False,
        limit: int = 100,
    ) -> list[CardState]:
        """Exact-match search over card fields."""
        return await self.list_cards(
            board,
            field_filters=match,
            include_archived=include_archived,
            include_deleted=include_deleted,
            limit=limit,
        )

    async def get_card(
        self,
        board: str,
        handle: str,
        *,
        include_history: bool = False,
    ) -> tuple[CardState, list[_EventBase] | None]:
        """Resolve a card by UUID ``card_id`` or display ``card_number``."""
        self._require_access(board)
        repo = self._store.board(board)
        try:
            state = await repo.get_card_state(handle)
        except CardNotFound:
            resolved_id = await repo.resolve_card_id(handle)
            if resolved_id is None:
                raise CardNotFoundError(
                    f"card {handle!r} not found in {board!r}"
                ) from None
            try:
                state = await repo.get_card_state(resolved_id)
            except CardNotFound as e:
                raise CardNotFoundError(
                    f"card {handle!r} not found in {board!r}"
                ) from e
        events = (
            await repo.get_card_events(state.card_id) if include_history else None
        )
        return state, events

    async def list_events(
        self,
        board: str,
        *,
        card_id: str | None = None,
        limit: int = 500,
    ) -> list[_EventBase]:
        """Return ordered raw events for a board or single card handle."""
        self._require_access(board)
        repo = self._store.board(board)
        target_id = card_id
        if card_id is not None:
            resolved = await repo.resolve_card_id(card_id)
            if resolved is not None:
                target_id = resolved
        return await repo.list_events(card_id=target_id, limit=limit)

    @staticmethod
    def to_card_view_dict(board: str, state: CardState) -> dict[str, Any]:
        """Attach ``card_url`` to a ``CardState`` dict."""
        doc = state.model_dump(mode="json")
        doc["card_url"] = card_url(board, state.card_number, state.card_id)
        return doc


__all__ = ["QueryService", "BoardAccessFn", "BoardNotInitialized"]
