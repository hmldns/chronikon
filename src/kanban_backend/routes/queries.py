"""Composable READ router (dashboard + MCP + SDK reads), backed by ``QueryService``.

Storage-agnostic and host-parameterized via :class:`KanbanRouterDeps`: works
identically over MongoDB (standalone or shared-DB namespaced) and SQLite, and
enforces optional read authentication and per-board access control on reads
and board discovery (``GET /api/boards``).
"""
from __future__ import annotations
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from kanban_core import CardNotFoundError, PermissionDeniedError, QueryService
from kanban_shared import BoardNotInitialized, CardState, card_url

from ..responses import BoardSchemaResponse, BoardSummary, CardView, CardWithHistory
from .commands import KanbanRouterDeps


def _to_view(board: str, state: CardState) -> CardView:
    return CardView(
        **state.model_dump(),
        card_url=card_url(board, state.card_number, state.card_id),
    )


def build_query_router(deps: KanbanRouterDeps | None = None) -> APIRouter:
    """Build a composable read router delegating to ``QueryService``."""
    deps = deps or KanbanRouterDeps()
    router = APIRouter(prefix="/api/boards", tags=["queries"])

    async def _queries(request: Request) -> QueryService:
        actor = await deps.actor_for_read(request)
        store = deps.resolve_store(request)
        return QueryService(
            store,
            can_read_board=lambda b: deps.can_access(actor, b, "read"),
        )

    @router.get("", response_model=list[BoardSummary])
    async def list_boards(request: Request) -> list[BoardSummary]:
        """List accessible boards (filtered by board-access policy)."""
        q = await _queries(request)
        records = await q.list_boards()
        return [BoardSummary(**r.model_dump()) for r in records]

    @router.get("/{board}/schema", response_model=BoardSchemaResponse)
    async def board_schema(request: Request, board: str) -> BoardSchemaResponse:
        """Full ``_meta`` for one board."""
        q = await _queries(request)
        try:
            meta = await q.get_board_schema(board)
        except PermissionDeniedError as e:
            raise HTTPException(403, {"error": str(e)}) from e
        except BoardNotInitialized as e:
            raise HTTPException(404, f"board {board!r} not found") from e
        return BoardSchemaResponse.model_validate(
            meta.model_dump(mode="json", by_alias=True)
        )

    @router.get("/{board}/cards", response_model=list[CardView])
    async def list_cards(
        request: Request,
        board: str,
        status: str | None = Query(default=None),
        include_archived: bool = Query(default=False),
        include_deleted: bool = Query(default=False),
        search: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
    ) -> list[CardView]:
        """List aggregated cards, newest-updated first."""
        q = await _queries(request)
        try:
            states = await q.list_cards(
                board,
                status=status,
                include_archived=include_archived,
                include_deleted=include_deleted,
                search=search,
                limit=limit,
                offset=offset,
            )
        except PermissionDeniedError as e:
            raise HTTPException(403, {"error": str(e)}) from e
        except BoardNotInitialized as e:
            raise HTTPException(404, str(e)) from e
        return [_to_view(board, s) for s in states]

    @router.get("/{board}/cards/{card_handle}", response_model=CardWithHistory)
    async def get_card(
        request: Request,
        board: str,
        card_handle: str,
        include_history: bool = Query(default=False),
    ) -> CardWithHistory:
        """``card_handle`` is a card_id (uuid hex) or display card_number."""
        q = await _queries(request)
        try:
            state, raw = await q.get_card(
                board, card_handle, include_history=include_history
            )
        except PermissionDeniedError as e:
            raise HTTPException(403, {"error": str(e)}) from e
        except BoardNotInitialized as e:
            raise HTTPException(404, str(e)) from e
        except CardNotFoundError as e:
            raise HTTPException(404, str(e)) from e
        events = [e.model_dump(mode="json") for e in raw] if raw is not None else None
        return CardWithHistory(state=_to_view(board, state), events=events)

    @router.get("/{board}/events")
    async def list_events(
        request: Request,
        board: str,
        card_id: str | None = Query(default=None),
        limit: int = Query(default=500, ge=1, le=5000),
    ) -> list[dict[str, Any]]:
        """Raw event stream (chronological). Filter to one card via ``card_id``."""
        q = await _queries(request)
        try:
            raw = await q.list_events(board, card_id=card_id, limit=limit)
        except PermissionDeniedError as e:
            raise HTTPException(403, {"error": str(e)}) from e
        except BoardNotInitialized as e:
            raise HTTPException(404, str(e)) from e
        return [e.model_dump(mode="json") for e in raw]

    return router
