"""Board client adapters used by the stdio MCP server.

Two implementations share one protocol (``BoardOperations``):
  - :class:`KanbanApiClient` — HTTP client for hosted / remote deployments
    (default hosted contract; talks to ``KANBAN_API_BASE_URL``).
  - :class:`LocalBoardClient` — in-process adapter delegating to
    ``CommandService`` + ``QueryService`` over an ``AsyncBoardStore`` (no DB
    drivers imported here or in ``tools.py``). Enforces board access scoping.
"""
from __future__ import annotations
from typing import Any, Iterable, Protocol
from uuid import uuid4

from kanban_core import (
    CardNotFoundError,
    CommandError,
    CommandService,
    FieldValidationError,
    InvalidStatusError,
    PermissionDeniedError,
    QueryService,
    TransitionNotAllowedError,
    UnknownFieldError,
)
from kanban_shared import AsyncBoardStore, BoardNotInitialized, card_url


class KanbanApiError(Exception):
    """A non-2xx API response or translated command/query error."""

    def __init__(self, status: int, detail: Any) -> None:
        self.status = status
        self.detail = detail
        super().__init__(f"kanban API {status}: {detail}")


class BoardOperations(Protocol):
    async def create_card(
        self,
        fields: dict[str, Any],
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
    ) -> dict: ...

    async def update_card(self, card_id: str, fields: dict[str, Any]) -> dict: ...

    async def change_status(
        self, card_id: str, status: str, reason: str | None = None
    ) -> dict: ...

    async def add_comment(
        self, card_id: str, comment: str, author: str | None = None
    ) -> dict: ...

    async def archive_card(
        self, card_id: str, reason: str | None = None
    ) -> dict: ...

    async def delete_card(
        self, card_id: str, reason: str | None = None
    ) -> dict: ...

    async def list_cards_raw(self) -> list[dict]: ...

    async def get_card(
        self, handle: str, include_history: bool = False
    ) -> dict: ...

    async def aclose(self) -> None: ...


class KanbanApiClient:
    """Thin async HTTP client for one board's HTTP API surface."""

    def __init__(
        self,
        base_url: str,
        board: str,
        *,
        token: str | None = None,
        actor: str = "mcp",
        http: Any | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._board = board
        self._token = token
        self._actor = actor
        self._http = http
        self._timeout = timeout

    def _client(self) -> Any:
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(
                base_url=self._base_url, timeout=self._timeout
            )
        return self._http

    def _headers(self, *, idempotency: bool = False) -> dict[str, str]:
        headers = {
            "X-Kanban-Actor": self._actor,
            "X-Chronikon-Actor": self._actor,
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if idempotency:
            headers["Idempotency-Key"] = uuid4().hex
        return headers

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: Any = None,
        idempotency: bool = False,
    ) -> Any:
        resp = await self._client().request(
            method,
            path,
            json=json,
            params=params,
            headers=self._headers(idempotency=idempotency),
        )
        if resp.status_code >= 400:
            try:
                body = resp.json()
                detail = body.get("detail", body) if isinstance(body, dict) else body
            except Exception:
                detail = {"error": resp.text or f"HTTP {resp.status_code}"}
            raise KanbanApiError(resp.status_code, detail)
        return resp.json()

    # ─── commands (writes) ───────────────────────────────────────────────────
    def _cards(self) -> str:
        return f"/api/boards/{self._board}/cards"

    async def create_card(
        self,
        fields: dict[str, Any],
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
    ) -> dict:
        return await self._request(
            "POST",
            self._cards(),
            idempotency=True,
            json={
                "fields": fields,
                "initial_status": initial_status,
                "dedupe_on": dedupe_on,
            },
        )

    async def update_card(self, card_id: str, fields: dict[str, Any]) -> dict:
        return await self._request(
            "PATCH",
            f"{self._cards()}/{card_id}",
            idempotency=True,
            json={"fields": fields},
        )

    async def change_status(
        self, card_id: str, status: str, reason: str | None = None
    ) -> dict:
        return await self._request(
            "POST",
            f"{self._cards()}/{card_id}/status",
            idempotency=True,
            json={"status": status, "reason": reason},
        )

    async def add_comment(
        self, card_id: str, comment: str, author: str | None = None
    ) -> dict:
        return await self._request(
            "POST",
            f"{self._cards()}/{card_id}/comments",
            idempotency=True,
            json={"comment": comment, "author": author},
        )

    async def archive_card(
        self, card_id: str, reason: str | None = None
    ) -> dict:
        return await self._request(
            "POST",
            f"{self._cards()}/{card_id}/archive",
            idempotency=True,
            json={"reason": reason},
        )

    async def delete_card(
        self, card_id: str, reason: str | None = None
    ) -> dict:
        return await self._request(
            "POST",
            f"{self._cards()}/{card_id}/delete",
            idempotency=True,
            json={"reason": reason},
        )

    # ─── reads ────────────────────────────────────────────────────────────────
    async def list_cards_raw(self) -> list[dict]:
        rows: list[dict] = []
        seen: set[str] = set()
        offset = 0
        while True:
            page = await self._request(
                "GET",
                self._cards(),
                params={
                    "include_archived": True,
                    "include_deleted": True,
                    "limit": 1000,
                    "offset": offset,
                },
            )
            for item in page:
                cid = item.get("card_id")
                if cid not in seen:
                    rows.append(item)
                    if cid is not None:
                        seen.add(cid)
            if len(page) < 1000:
                return rows
            offset += len(page)

    async def get_card(
        self, handle: str, include_history: bool = False
    ) -> dict:
        return await self._request(
            "GET",
            f"{self._cards()}/{handle}",
            params={"include_history": include_history},
        )

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()


_LOCAL_ERROR_STATUS: list[tuple[type[Exception], int]] = [
    (PermissionDeniedError, 403),
    (FieldValidationError, 422),
    (CardNotFoundError, 404),
    (BoardNotInitialized, 404),
    (TransitionNotAllowedError, 409),
    (InvalidStatusError, 400),
    (UnknownFieldError, 400),
    (CommandError, 400),
]


def _translate_local_error(exc: Exception) -> KanbanApiError:
    status = next((s for t, s in _LOCAL_ERROR_STATUS if isinstance(exc, t)), 500)
    detail: dict[str, Any] = {"error": str(exc)}
    if isinstance(exc, FieldValidationError):
        detail["errors"] = exc.errors
    return KanbanApiError(status, detail)


class LocalBoardClient:
    """In-process MCP board client backed by ``CommandService`` + ``QueryService``.

    Enforces board access scoping and produces wire-compatible dicts identical
    to :class:`KanbanApiClient` so MCP tool handlers stay transport-agnostic
    and free of database driver imports.
    """

    def __init__(
        self,
        store: AsyncBoardStore,
        board: str,
        *,
        actor: str = "mcp",
        allowed_boards: Iterable[str] | None = None,
        owns_store: bool = False,
    ) -> None:
        self._store = store
        self._board = board
        self._actor = actor
        self._allowed: set[str] | None = (
            set(allowed_boards) if allowed_boards is not None else {board}
        )
        self._owns_store = owns_store
        self._queries = QueryService(store, allowed_boards=self._allowed)

    def _require_access(self) -> None:
        if self._allowed is not None and self._board not in self._allowed:
            raise KanbanApiError(
                403, {"error": f"access denied for board {self._board!r}"}
            )

    async def _cmd(self) -> CommandService:
        self._require_access()
        try:
            return await CommandService.for_board(
                self._store.board(self._board), default_actor=self._actor
            )
        except Exception as e:
            raise _translate_local_error(e) from e

    async def _run_cmd(self, coro: Any) -> dict:
        try:
            res = await coro
            return res.model_dump(mode="json")
        except Exception as e:
            raise _translate_local_error(e) from e

    async def create_card(
        self,
        fields: dict[str, Any],
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
    ) -> dict:
        svc = await self._cmd()
        return await self._run_cmd(
            svc.create_card(
                fields, initial_status=initial_status, dedupe_on=dedupe_on
            )
        )

    async def update_card(self, card_id: str, fields: dict[str, Any]) -> dict:
        svc = await self._cmd()
        return await self._run_cmd(svc.update_card(card_id, fields))

    async def change_status(
        self, card_id: str, status: str, reason: str | None = None
    ) -> dict:
        svc = await self._cmd()
        return await self._run_cmd(
            svc.change_status(card_id, status, reason=reason)
        )

    async def add_comment(
        self, card_id: str, comment: str, author: str | None = None
    ) -> dict:
        svc = await self._cmd()
        return await self._run_cmd(
            svc.add_comment(card_id, comment, author=author)
        )

    async def archive_card(
        self, card_id: str, reason: str | None = None
    ) -> dict:
        svc = await self._cmd()
        return await self._run_cmd(svc.archive_card(card_id, reason=reason))

    async def delete_card(
        self, card_id: str, reason: str | None = None
    ) -> dict:
        svc = await self._cmd()
        return await self._run_cmd(svc.delete_card(card_id, reason=reason))

    async def list_cards_raw(self) -> list[dict]:
        self._require_access()
        try:
            states = await self._queries.list_cards(
                self._board,
                include_archived=True,
                include_deleted=True,
                limit=100_000,
                offset=0,
            )
            return [
                {
                    **s.model_dump(mode="json"),
                    "card_url": card_url(self._board, s.card_number, s.card_id),
                }
                for s in states
            ]
        except Exception as e:
            raise _translate_local_error(e) from e

    async def get_card(
        self, handle: str, include_history: bool = False
    ) -> dict:
        self._require_access()
        try:
            state, raw = await self._queries.get_card(
                self._board, handle, include_history=include_history
            )
            state_doc = {
                **state.model_dump(mode="json"),
                "card_url": card_url(self._board, state.card_number, state.card_id),
            }
            events = (
                [e.model_dump(mode="json") for e in raw] if raw is not None else None
            )
            return {"state": state_doc, "events": events}
        except Exception as e:
            raise _translate_local_error(e) from e

    async def aclose(self) -> None:
        if self._owns_store:
            await self._store.close()
