"""Composable WRITE router, backed by ``kanban_core.CommandService``.

Mountable into any FastAPI app via ``build_command_router(deps)``. The host
supplies a :class:`KanbanRouterDeps` bundle — either a storage-agnostic
``get_store`` (works with MongoDB, SQLite, or custom ``AsyncBoardStore``) or
the legacy ``get_db`` + ``collection_for`` Mongo hooks, plus authorization and
per-board access policy.
"""
from __future__ import annotations
import os
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel

from kanban_core import (
    CardNotFoundError,
    CardResult,
    CommandError,
    CommandService,
    FieldValidationError,
    InvalidStatusError,
    PermissionDeniedError,
    TransitionNotAllowedError,
    UnknownFieldError,
)
from kanban_shared import AsyncBoardStore, BoardNotInitialized, MongoAsyncBoardStore


# ─── Host-parameterized dependencies ─────────────────────────────────────────
DbGetter = Callable[[Request], Any]                        # Request -> Motor database
StoreGetter = Callable[[Request], AsyncBoardStore]         # Request -> AsyncBoardStore
Authorizer = Callable[[Request], Awaitable[str]]           # Request -> actor (raise to reject)
CollectionNamer = Callable[[str], str]                     # board name -> collection name
BoardAccessChecker = Callable[[str, str, Literal["read", "write"]], bool]


def _default_get_db(request: Request) -> Any:
    db = getattr(request.app.state, "db", None)
    if db is None:
        raise HTTPException(500, "kanban write router: no database on app.state.db")
    return db


def _default_allowed_boards() -> set[str] | None:
    raw = (
        os.environ.get("CHRONIKON_ALLOWED_BOARDS")
        or os.environ.get("KANBAN_ALLOWED_BOARDS")
    )
    if not raw:
        return None
    items = {part.strip() for part in raw.split(",") if part.strip()}
    return items or None


def _default_check_board_access(
    actor: str, board: str, op: Literal["read", "write"]
) -> bool:
    del actor, op
    allowed = _default_allowed_boards()
    if allowed is None:
        return True
    return board in allowed


def _expected_bearer() -> str | None:
    return (
        os.environ.get("CHRONIKON_API_TOKEN")
        or os.environ.get("KANBAN_API_TOKEN")
    )


async def _default_authorize(request: Request) -> str:
    """Standalone write auth: if ``CHRONIKON_API_TOKEN`` / ``KANBAN_API_TOKEN``
    is set, require a matching bearer token; otherwise allow (local/dev). Actor
    comes from ``X-Kanban-Actor`` (or ``X-Chronikon-Actor``), else ``"api"``."""
    expected = _expected_bearer()
    if expected:
        header = request.headers.get("authorization", "")
        token = header[7:] if header[:7].lower() == "bearer " else ""
        if token != expected:
            raise HTTPException(401, "invalid or missing bearer token")
    return (
        request.headers.get("x-chronikon-actor")
        or request.headers.get("x-kanban-actor")
        or "api"
    )


def _identity_collection(board: str) -> str:
    return board


@dataclass
class KanbanRouterDeps:
    """What a host supplies to mount the composable routers.

    ``get_store``          Optional Request -> AsyncBoardStore. When omitted,
                           falls back to ``app.state.store`` if set, else wraps
                           ``get_db(request)`` + ``collection_for`` in a
                           ``MongoAsyncBoardStore``.
    ``get_db``             Request -> Motor database (legacy/Mongo embedding).
    ``authorize``          Request -> actor string for writes (raise HTTPException).
    ``authorize_read``     Optional Request -> actor string for reads. When None,
                           reads remain open (unless a host supplies one).
    ``check_board_access`` ``(actor, board, "read"|"write") -> bool`` enforced on
                           reads, writes, and board discovery (``GET /api/boards``).
    ``collection_for``     board name -> Mongo collection name (default identity).
    """

    get_db: DbGetter = _default_get_db
    authorize: Authorizer = _default_authorize
    collection_for: CollectionNamer = _identity_collection
    get_store: StoreGetter | None = None
    authorize_read: Authorizer | None = None
    check_board_access: BoardAccessChecker | None = _default_check_board_access

    def resolve_store(self, request: Request) -> AsyncBoardStore:
        if self.get_store is not None:
            return self.get_store(request)
        # If the host customized get_db (e.g. embedded Mongo or test app.state.db),
        # prefer app.state.store only when get_db is default and app.state.db isn't set,
        # OR when app.state.store is explicitly installed on app.state.
        store = getattr(request.app.state, "store", None)
        if store is not None and self.get_db is _default_get_db and self.collection_for is _identity_collection:
            return store
        return MongoAsyncBoardStore(
            self.get_db(request), collection_for=self.collection_for
        )

    async def actor_for_read(self, request: Request) -> str:
        if self.authorize_read is not None:
            return await self.authorize_read(request)
        return (
            request.headers.get("x-chronikon-actor")
            or request.headers.get("x-kanban-actor")
            or "anonymous"
        )

    def can_access(
        self, actor: str, board: str, op: Literal["read", "write"]
    ) -> bool:
        if self.check_board_access is None:
            return True
        return self.check_board_access(actor, board, op)


# ─── Request bodies ──────────────────────────────────────────────────────────
class CreateCardBody(BaseModel):
    fields: dict[str, Any]
    initial_status: str | None = None
    dedupe_on: list[str] | None = None


class UpdateCardBody(BaseModel):
    fields: dict[str, Any]


class ChangeStatusBody(BaseModel):
    status: str
    reason: str | None = None


class AddCommentBody(BaseModel):
    comment: str
    author: str | None = None


class ReasonBody(BaseModel):
    reason: str | None = None


# ─── Error mapping ───────────────────────────────────────────────────────────
_ERROR_STATUS: list[tuple[type[CommandError], int]] = [
    (PermissionDeniedError, 403),
    (FieldValidationError, 422),
    (CardNotFoundError, 404),
    (TransitionNotAllowedError, 409),
    (InvalidStatusError, 400),
    (UnknownFieldError, 400),
]


async def _run(coro: Awaitable[CardResult]) -> CardResult:
    """Await a command, translating ``CommandError`` into an ``HTTPException``."""
    try:
        return await coro
    except CommandError as e:
        status = next((s for t, s in _ERROR_STATUS if isinstance(e, t)), 400)
        detail: dict[str, Any] = {"error": str(e)}
        if isinstance(e, FieldValidationError):
            detail["errors"] = e.errors
        raise HTTPException(status, detail) from e


# ─── Router factory ──────────────────────────────────────────────────────────
def build_command_router(deps: KanbanRouterDeps | None = None) -> APIRouter:
    """Build a composable write router backed by ``CommandService``."""
    deps = deps or KanbanRouterDeps()
    router = APIRouter(prefix="/api/boards", tags=["commands"])

    async def service(request: Request, board: str) -> CommandService:
        actor = await deps.authorize(request)
        if not deps.can_access(actor, board, "write"):
            raise HTTPException(403, {"error": f"write access denied for board {board!r}"})
        store = deps.resolve_store(request)
        repo = store.board(board)
        try:
            return await CommandService.for_board(repo, default_actor=actor)
        except BoardNotInitialized as e:
            raise HTTPException(404, str(e)) from e

    @router.post("/{board}/cards", response_model=CardResult, status_code=201)
    async def create_card(
        board: str,
        request: Request,
        body: CreateCardBody,
        idempotency_key: str | None = Header(default=None),
    ) -> CardResult:
        del idempotency_key
        svc = await service(request, board)
        return await _run(
            svc.create_card(
                body.fields,
                initial_status=body.initial_status,
                dedupe_on=body.dedupe_on,
            )
        )

    @router.patch("/{board}/cards/{card_id}", response_model=CardResult)
    async def update_card(
        board: str,
        card_id: str,
        request: Request,
        body: UpdateCardBody,
        idempotency_key: str | None = Header(default=None),
    ) -> CardResult:
        del idempotency_key
        svc = await service(request, board)
        return await _run(svc.update_card(card_id, body.fields))

    @router.post("/{board}/cards/{card_id}/status", response_model=CardResult)
    async def change_status(
        board: str,
        card_id: str,
        request: Request,
        body: ChangeStatusBody,
        idempotency_key: str | None = Header(default=None),
    ) -> CardResult:
        del idempotency_key
        svc = await service(request, board)
        return await _run(
            svc.change_status(card_id, body.status, reason=body.reason)
        )

    @router.post("/{board}/cards/{card_id}/comments", response_model=CardResult)
    async def add_comment(
        board: str,
        card_id: str,
        request: Request,
        body: AddCommentBody,
        idempotency_key: str | None = Header(default=None),
    ) -> CardResult:
        del idempotency_key
        svc = await service(request, board)
        return await _run(
            svc.add_comment(card_id, body.comment, author=body.author)
        )

    @router.post("/{board}/cards/{card_id}/archive", response_model=CardResult)
    async def archive_card(
        board: str,
        card_id: str,
        request: Request,
        body: ReasonBody | None = None,
        idempotency_key: str | None = Header(default=None),
    ) -> CardResult:
        del idempotency_key
        svc = await service(request, board)
        return await _run(
            svc.archive_card(card_id, reason=(body.reason if body else None))
        )

    @router.post("/{board}/cards/{card_id}/delete", response_model=CardResult)
    async def delete_card(
        board: str,
        card_id: str,
        request: Request,
        body: ReasonBody | None = None,
        idempotency_key: str | None = Header(default=None),
    ) -> CardResult:
        del idempotency_key
        svc = await service(request, board)
        return await _run(
            svc.delete_card(card_id, reason=(body.reason if body else None))
        )

    return router
