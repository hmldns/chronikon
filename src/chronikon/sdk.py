"""Public Python SDK for Chronikon (embedded local/store and remote HTTP).

Embedded callers use ``CommandService`` and ``QueryService`` directly with zero
HTTP server or Docker required. Remote callers talk to the HTTP API via
``httpx`` (lazy-imported only when HTTP mode is used) and receive equivalent
models and ``CommandError`` exceptions.
"""
from __future__ import annotations
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable, Sequence
from uuid import uuid4

from pydantic import BaseModel

from kanban_core import (
    CardNotFoundError,
    CardResult,
    CommandError,
    CommandService,
    FieldValidationError,
    InvalidStatusError,
    PermissionDeniedError,
    QueryService,
    TransitionNotAllowedError,
    UnknownFieldError,
)
from kanban_shared import (
    AsyncBoardStore,
    BoardMeta,
    BoardNotInitialized,
    BoardPresentation,
    BoardSummaryRecord,
    CardState,
    SqliteAsyncBoardStore,
    card_url,
    filter_cards,
    parse_event,
)
from kanban_shared.config import ConfigError, ResolvedConfig, load_config
from kanban_shared.events import _EventBase


def _coerce_meta(
    meta_or_model: BoardMeta | type[BaseModel],
    *,
    name: str | None = None,
    statuses: Sequence[str] | None = None,
    transitions: dict[str, Sequence[str]] | None = None,
    preview_fields: Sequence[str] | None = None,
    presentation: BoardPresentation | dict[str, Any] | None = None,
    number_prefix: str | None = None,
    number_padding: int = 3,
) -> BoardMeta:
    if isinstance(meta_or_model, BoardMeta):
        return meta_or_model
    if not name:
        raise ValueError("name is required when provisioning from a Pydantic BaseModel")
    kwargs: dict[str, Any] = {
        "name": name,
        "json_schema": meta_or_model.model_json_schema(),
        "number_prefix": number_prefix,
        "number_padding": number_padding,
    }
    if statuses is not None:
        kwargs["statuses"] = list(statuses)
    if transitions is not None:
        kwargs["transitions"] = {k: list(v) for k, v in transitions.items()}
    if preview_fields is not None:
        kwargs["preview_fields"] = list(preview_fields)
    if presentation is not None:
        kwargs["presentation"] = presentation
    return BoardMeta(**kwargs)


def _raise_for_http_error(status: int, detail: Any, board: str) -> None:
    msg = (
        str(detail.get("error", detail))
        if isinstance(detail, dict)
        else str(detail)
    )
    if status in (401, 403):
        raise PermissionDeniedError(msg)
    if status == 404:
        low = msg.lower()
        if "board" in low or "_meta" in low or "collection" in low:
            raise BoardNotInitialized(msg)
        raise CardNotFoundError(msg)
    if status == 409:
        raise TransitionNotAllowedError(msg)
    if status == 422:
        errs = detail.get("errors", msg) if isinstance(detail, dict) else msg
        raise FieldValidationError(errs)
    if status == 400:
        low = msg.lower()
        if "unknown field" in low or "unknown fields" in low:
            raise UnknownFieldError(msg)
        if "status" in low:
            raise InvalidStatusError(msg)
        raise CommandError(msg)
    raise CommandError(f"HTTP {status} on board {board!r}: {msg}")


class _LocalBackend:
    """In-process backend over any ``AsyncBoardStore`` (SQLite, Mongo, custom)."""

    def __init__(
        self,
        store: AsyncBoardStore,
        *,
        actor: str = "sdk",
        allowed_boards: Iterable[str] | None = None,
        owns_store: bool = False,
    ) -> None:
        self._store = store
        self._actor = actor
        self._allowed: set[str] | None = (
            set(allowed_boards) if allowed_boards is not None else None
        )
        self._owns_store = owns_store
        self._queries = QueryService(store, allowed_boards=self._allowed)

    def _require_write_access(self, board: str) -> None:
        if self._allowed is not None and board not in self._allowed:
            raise PermissionDeniedError(f"write access denied for board {board!r}")

    async def _commands(self, board: str) -> CommandService:
        self._require_write_access(board)
        return await CommandService.for_board(
            self._store.board(board), default_actor=self._actor
        )

    async def list_boards(self) -> list[BoardSummaryRecord]:
        return await self._queries.list_boards()

    async def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta:
        self._require_write_access(meta.name)
        return await self._store.provision_board(meta, counter_floor=counter_floor)

    async def get_board_schema(self, board: str) -> BoardMeta:
        return await self._queries.get_board_schema(board)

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
        return await self._queries.list_cards(
            board,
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
        return await self._queries.find_cards(
            board,
            match,
            include_archived=include_archived,
            include_deleted=include_deleted,
            limit=limit,
        )

    async def get_card(
        self, board: str, handle: str, *, include_history: bool = False
    ) -> tuple[CardState, list[_EventBase] | None]:
        return await self._queries.get_card(
            board, handle, include_history=include_history
        )

    async def list_events(
        self, board: str, *, card_id: str | None = None, limit: int = 500
    ) -> list[_EventBase]:
        return await self._queries.list_events(board, card_id=card_id, limit=limit)

    async def create_card(
        self,
        board: str,
        fields: dict[str, Any],
        *,
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
        actor: str | None = None,
        card_id: str | None = None,
        card_number: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.create_card(
            fields,
            initial_status=initial_status,
            dedupe_on=dedupe_on,
            actor=actor,
            card_id=card_id,
            card_number=card_number,
            ts=ts,
        )

    async def update_card(
        self,
        board: str,
        handle: str,
        fields: dict[str, Any],
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.update_card(handle, fields, actor=actor, ts=ts)

    async def move_card(
        self,
        board: str,
        handle: str,
        status: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.change_status(
            handle, status, reason=reason, actor=actor, ts=ts
        )

    async def add_comment(
        self,
        board: str,
        handle: str,
        comment: str,
        *,
        author: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.add_comment(
            handle, comment, author=author, actor=actor, ts=ts
        )

    async def link_card(
        self,
        board: str,
        handle: str,
        related_card_id: str,
        relation: str,
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.link_card(
            handle, related_card_id, relation, actor=actor, ts=ts
        )

    async def archive_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.archive_card(handle, reason=reason, actor=actor, ts=ts)

    async def delete_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.delete_card(handle, reason=reason, actor=actor, ts=ts)

    async def import_card_events(
        self,
        board: str,
        events: Sequence[_EventBase],
        *,
        dedupe_on: list[str] | None = None,
        reserve_counter_floor: int | None = None,
    ) -> CardResult:
        svc = await self._commands(board)
        return await svc.import_card_events(
            events,
            dedupe_on=dedupe_on,
            reserve_counter_floor=reserve_counter_floor,
        )

    async def aclose(self) -> None:
        if self._owns_store:
            await self._store.close()


class _HttpBackend:
    """Remote HTTP backend translating REST calls to identical SDK models & errors."""

    def __init__(
        self,
        base_url: str,
        *,
        token: str | None = None,
        actor: str = "sdk",
        http: Any | None = None,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._actor = actor
        self._http = http
        self._owns_http = http is None
        self._timeout = timeout

    def _client(self) -> Any:
        if self._http is None:
            try:
                import httpx
            except ImportError as e:
                raise ImportError(
                    "HTTP mode requires httpx; install with `pip install chronikon[http]`"
                ) from e
            self._http = httpx.AsyncClient(
                base_url=self._base_url, timeout=self._timeout
            )
        return self._http

    def _headers(
        self, *, actor: str | None = None, idempotency: bool = False
    ) -> dict[str, str]:
        eff = actor or self._actor
        headers = {"X-Kanban-Actor": eff, "X-Chronikon-Actor": eff}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        if idempotency:
            headers["Idempotency-Key"] = uuid4().hex
        return headers

    async def _req(
        self,
        method: str,
        path: str,
        *,
        board: str = "",
        json: Any = None,
        params: Any = None,
        actor: str | None = None,
        idempotency: bool = False,
    ) -> Any:
        resp = await self._client().request(
            method,
            path,
            json=json,
            params=params,
            headers=self._headers(actor=actor, idempotency=idempotency),
        )
        if resp.status_code >= 400:
            try:
                body = resp.json()
                detail = body.get("detail", body) if isinstance(body, dict) else body
            except Exception:
                detail = {"error": resp.text or f"HTTP {resp.status_code}"}
            _raise_for_http_error(resp.status_code, detail, board)
        return resp.json()

    async def list_boards(self) -> list[BoardSummaryRecord]:
        rows = await self._req("GET", "/api/boards")
        return [BoardSummaryRecord.model_validate(r) for r in rows]

    async def provision_board(
        self, meta: BoardMeta, *, counter_floor: int = 0
    ) -> BoardMeta:
        del meta, counter_floor
        raise CommandError(
            "provision_board is a server-side/storage operation; use CLI "
            "`chronikon schema register` or embedded store provisioning"
        )

    async def get_board_schema(self, board: str) -> BoardMeta:
        data = await self._req("GET", f"/api/boards/{board}/schema", board=board)
        return BoardMeta.model_validate(data)

    async def _fetch_all_cards(
        self,
        board: str,
        *,
        include_archived: bool,
        include_deleted: bool,
        status: str | None = None,
        search: str | None = None,
    ) -> list[CardState]:
        rows: list[CardState] = []
        seen: set[str] = set()
        offset = 0
        while True:
            params: dict[str, Any] = {
                "include_archived": include_archived,
                "include_deleted": include_deleted,
                "limit": 1000,
                "offset": offset,
            }
            if status is not None:
                params["status"] = status
            if search is not None:
                params["search"] = search
            page = await self._req(
                "GET", f"/api/boards/{board}/cards", board=board, params=params
            )
            for item in page:
                state = CardState.model_validate(item)
                if state.card_id not in seen:
                    rows.append(state)
                    seen.add(state.card_id)
            if len(page) < 1000:
                return rows
            offset += len(page)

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
        if not field_filters:
            params: dict[str, Any] = {
                "include_archived": include_archived,
                "include_deleted": include_deleted,
                "limit": limit,
                "offset": offset,
            }
            if status is not None:
                params["status"] = status
            if search is not None:
                params["search"] = search
            page = await self._req(
                "GET", f"/api/boards/{board}/cards", board=board, params=params
            )
            return [CardState.model_validate(item) for item in page]

        all_cards = await self._fetch_all_cards(
            board,
            include_archived=include_archived,
            include_deleted=include_deleted,
            status=status,
            search=search,
        )
        return filter_cards(
            all_cards,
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
        return await self.list_cards(
            board,
            field_filters=match,
            include_archived=include_archived,
            include_deleted=include_deleted,
            limit=limit,
        )

    async def get_card(
        self, board: str, handle: str, *, include_history: bool = False
    ) -> tuple[CardState, list[_EventBase] | None]:
        data = await self._req(
            "GET",
            f"/api/boards/{board}/cards/{handle}",
            board=board,
            params={"include_history": include_history},
        )
        state = CardState.model_validate(data["state"])
        raw_events = data.get("events")
        events = (
            [parse_event(e) for e in raw_events] if raw_events is not None else None
        )
        return state, events

    async def list_events(
        self, board: str, *, card_id: str | None = None, limit: int = 500
    ) -> list[_EventBase]:
        params: dict[str, Any] = {"limit": limit}
        if card_id is not None:
            params["card_id"] = card_id
        rows = await self._req(
            "GET", f"/api/boards/{board}/events", board=board, params=params
        )
        return [parse_event(e) for e in rows]

    async def create_card(
        self,
        board: str,
        fields: dict[str, Any],
        *,
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
        actor: str | None = None,
        card_id: str | None = None,
        card_number: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        if card_id is not None or card_number is not None or ts is not None:
            raise CommandError(
                "explicit card_id/card_number/ts overrides are only supported on "
                "local/embedded stores (not over HTTP)"
            )
        data = await self._req(
            "POST",
            f"/api/boards/{board}/cards",
            board=board,
            actor=actor,
            idempotency=True,
            json={
                "fields": fields,
                "initial_status": initial_status,
                "dedupe_on": dedupe_on,
            },
        )
        return CardResult.model_validate(data)

    async def update_card(
        self,
        board: str,
        handle: str,
        fields: dict[str, Any],
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        del ts
        data = await self._req(
            "PATCH",
            f"/api/boards/{board}/cards/{handle}",
            board=board,
            actor=actor,
            idempotency=True,
            json={"fields": fields},
        )
        return CardResult.model_validate(data)

    async def move_card(
        self,
        board: str,
        handle: str,
        status: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        del ts
        data = await self._req(
            "POST",
            f"/api/boards/{board}/cards/{handle}/status",
            board=board,
            actor=actor,
            idempotency=True,
            json={"status": status, "reason": reason},
        )
        return CardResult.model_validate(data)

    async def add_comment(
        self,
        board: str,
        handle: str,
        comment: str,
        *,
        author: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        del ts
        data = await self._req(
            "POST",
            f"/api/boards/{board}/cards/{handle}/comments",
            board=board,
            actor=actor,
            idempotency=True,
            json={"comment": comment, "author": author},
        )
        return CardResult.model_validate(data)

    async def link_card(
        self,
        board: str,
        handle: str,
        related_card_id: str,
        relation: str,
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        del board, handle, related_card_id, relation, actor, ts
        raise CommandError("link_card is currently available on embedded/local stores only")

    async def archive_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        del ts
        data = await self._req(
            "POST",
            f"/api/boards/{board}/cards/{handle}/archive",
            board=board,
            actor=actor,
            idempotency=True,
            json={"reason": reason},
        )
        return CardResult.model_validate(data)

    async def delete_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        del ts
        data = await self._req(
            "POST",
            f"/api/boards/{board}/cards/{handle}/delete",
            board=board,
            actor=actor,
            idempotency=True,
            json={"reason": reason},
        )
        return CardResult.model_validate(data)

    async def import_card_events(
        self,
        board: str,
        events: Sequence[_EventBase],
        *,
        dedupe_on: list[str] | None = None,
        reserve_counter_floor: int | None = None,
    ) -> CardResult:
        del board, events, dedupe_on, reserve_counter_floor
        raise CommandError("import_card_events is only supported on local/embedded stores")

    async def aclose(self) -> None:
        if self._owns_http and self._http is not None:
            await self._http.aclose()


class AsyncChronikonClient:
    """Async public SDK client with identical surface across local and HTTP modes."""

    def __init__(self, backend: _LocalBackend | _HttpBackend) -> None:
        self._backend = backend

    async def __aenter__(self) -> "AsyncChronikonClient":
        return self

    async def __aexit__(self, *exc: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        await self._backend.aclose()

    async def list_boards(self) -> list[BoardSummaryRecord]:
        return await self._backend.list_boards()

    async def provision_board(
        self,
        meta_or_model: BoardMeta | type[BaseModel],
        *,
        name: str | None = None,
        statuses: Sequence[str] | None = None,
        transitions: dict[str, Sequence[str]] | None = None,
        preview_fields: Sequence[str] | None = None,
        presentation: BoardPresentation | dict[str, Any] | None = None,
        number_prefix: str | None = None,
        number_padding: int = 3,
        counter_floor: int = 0,
    ) -> BoardMeta:
        meta = _coerce_meta(
            meta_or_model,
            name=name,
            statuses=statuses,
            transitions=transitions,
            preview_fields=preview_fields,
            presentation=presentation,
            number_prefix=number_prefix,
            number_padding=number_padding,
        )
        return await self._backend.provision_board(meta, counter_floor=counter_floor)

    async def get_board_schema(self, board: str) -> BoardMeta:
        return await self._backend.get_board_schema(board)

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
        return await self._backend.list_cards(
            board,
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
        return await self._backend.find_cards(
            board,
            match,
            include_archived=include_archived,
            include_deleted=include_deleted,
            limit=limit,
        )

    async def get_card(
        self, board: str, handle: str, *, include_history: bool = False
    ) -> tuple[CardState, list[_EventBase] | None]:
        return await self._backend.get_card(
            board, handle, include_history=include_history
        )

    async def list_events(
        self, board: str, *, card_id: str | None = None, limit: int = 500
    ) -> list[_EventBase]:
        return await self._backend.list_events(board, card_id=card_id, limit=limit)

    async def create_card(
        self,
        board: str,
        fields: dict[str, Any],
        *,
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
        actor: str | None = None,
        card_id: str | None = None,
        card_number: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.create_card(
            board,
            fields,
            initial_status=initial_status,
            dedupe_on=dedupe_on,
            actor=actor,
            card_id=card_id,
            card_number=card_number,
            ts=ts,
        )

    async def update_card(
        self,
        board: str,
        handle: str,
        fields: dict[str, Any],
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.update_card(board, handle, fields, actor=actor, ts=ts)

    async def move_card(
        self,
        board: str,
        handle: str,
        status: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.move_card(
            board, handle, status, reason=reason, actor=actor, ts=ts
        )

    change_status = move_card

    async def add_comment(
        self,
        board: str,
        handle: str,
        comment: str,
        *,
        author: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.add_comment(
            board, handle, comment, author=author, actor=actor, ts=ts
        )

    async def link_card(
        self,
        board: str,
        handle: str,
        related_card_id: str,
        relation: str,
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.link_card(
            board, handle, related_card_id, relation, actor=actor, ts=ts
        )

    async def archive_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.archive_card(
            board, handle, reason=reason, actor=actor, ts=ts
        )

    async def delete_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return await self._backend.delete_card(
            board, handle, reason=reason, actor=actor, ts=ts
        )

    async def import_card_events(
        self,
        board: str,
        events: Sequence[_EventBase],
        *,
        dedupe_on: list[str] | None = None,
        reserve_counter_floor: int | None = None,
    ) -> CardResult:
        return await self._backend.import_card_events(
            board,
            events,
            dedupe_on=dedupe_on,
            reserve_counter_floor=reserve_counter_floor,
        )


class ChronikonClient:
    """Synchronous facade over :class:`AsyncChronikonClient` for scripts & CLIs."""

    def __init__(self, async_client: AsyncChronikonClient) -> None:
        self._async = async_client
        self._loop = asyncio.new_event_loop()

    def _run(self, coro: Any) -> Any:
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return self._loop.run_until_complete(coro)
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(self._loop.run_until_complete, coro).result()

    def __enter__(self) -> "ChronikonClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        if not self._loop.is_closed():
            try:
                self._run(self._async.aclose())
            finally:
                self._loop.close()

    def list_boards(self) -> list[BoardSummaryRecord]:
        return self._run(self._async.list_boards())

    def provision_board(
        self,
        meta_or_model: BoardMeta | type[BaseModel],
        *,
        name: str | None = None,
        statuses: Sequence[str] | None = None,
        transitions: dict[str, Sequence[str]] | None = None,
        preview_fields: Sequence[str] | None = None,
        presentation: BoardPresentation | dict[str, Any] | None = None,
        number_prefix: str | None = None,
        number_padding: int = 3,
        counter_floor: int = 0,
    ) -> BoardMeta:
        return self._run(
            self._async.provision_board(
                meta_or_model,
                name=name,
                statuses=statuses,
                transitions=transitions,
                preview_fields=preview_fields,
                presentation=presentation,
                number_prefix=number_prefix,
                number_padding=number_padding,
                counter_floor=counter_floor,
            )
        )

    def get_board_schema(self, board: str) -> BoardMeta:
        return self._run(self._async.get_board_schema(board))

    def list_cards(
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
        return self._run(
            self._async.list_cards(
                board,
                status=status,
                include_archived=include_archived,
                include_deleted=include_deleted,
                field_filters=field_filters,
                search=search,
                limit=limit,
                offset=offset,
            )
        )

    def find_cards(
        self,
        board: str,
        match: dict[str, Any],
        *,
        include_archived: bool = False,
        include_deleted: bool = False,
        limit: int = 100,
    ) -> list[CardState]:
        return self._run(
            self._async.find_cards(
                board,
                match,
                include_archived=include_archived,
                include_deleted=include_deleted,
                limit=limit,
            )
        )

    def get_card(
        self, board: str, handle: str, *, include_history: bool = False
    ) -> tuple[CardState, list[_EventBase] | None]:
        return self._run(
            self._async.get_card(board, handle, include_history=include_history)
        )

    def list_events(
        self, board: str, *, card_id: str | None = None, limit: int = 500
    ) -> list[_EventBase]:
        return self._run(
            self._async.list_events(board, card_id=card_id, limit=limit)
        )

    def create_card(
        self,
        board: str,
        fields: dict[str, Any],
        *,
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
        actor: str | None = None,
        card_id: str | None = None,
        card_number: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.create_card(
                board,
                fields,
                initial_status=initial_status,
                dedupe_on=dedupe_on,
                actor=actor,
                card_id=card_id,
                card_number=card_number,
                ts=ts,
            )
        )

    def update_card(
        self,
        board: str,
        handle: str,
        fields: dict[str, Any],
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.update_card(board, handle, fields, actor=actor, ts=ts)
        )

    def move_card(
        self,
        board: str,
        handle: str,
        status: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.move_card(
                board, handle, status, reason=reason, actor=actor, ts=ts
            )
        )

    change_status = move_card

    def add_comment(
        self,
        board: str,
        handle: str,
        comment: str,
        *,
        author: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.add_comment(
                board, handle, comment, author=author, actor=actor, ts=ts
            )
        )

    def link_card(
        self,
        board: str,
        handle: str,
        related_card_id: str,
        relation: str,
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.link_card(
                board, handle, related_card_id, relation, actor=actor, ts=ts
            )
        )

    def archive_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.archive_card(board, handle, reason=reason, actor=actor, ts=ts)
        )

    def delete_card(
        self,
        board: str,
        handle: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        return self._run(
            self._async.delete_card(board, handle, reason=reason, actor=actor, ts=ts)
        )

    def import_card_events(
        self,
        board: str,
        events: Sequence[_EventBase],
        *,
        dedupe_on: list[str] | None = None,
        reserve_counter_floor: int | None = None,
    ) -> CardResult:
        return self._run(
            self._async.import_card_events(
                board,
                events,
                dedupe_on=dedupe_on,
                reserve_counter_floor=reserve_counter_floor,
            )
        )


# ─── Public factories ────────────────────────────────────────────────────────


def open_local_async(
    sqlite_path: str | Path | None = None,
    *,
    actor: str = "sdk",
    allowed_boards: Iterable[str] | None = None,
) -> AsyncChronikonClient:
    store = SqliteAsyncBoardStore(sqlite_path)
    return AsyncChronikonClient(
        _LocalBackend(
            store, actor=actor, allowed_boards=allowed_boards, owns_store=True
        )
    )


def open_local(
    sqlite_path: str | Path | None = None,
    *,
    actor: str = "sdk",
    allowed_boards: Iterable[str] | None = None,
) -> ChronikonClient:
    return ChronikonClient(
        open_local_async(
            sqlite_path, actor=actor, allowed_boards=allowed_boards
        )
    )


def from_store(
    store: AsyncBoardStore,
    *,
    actor: str = "sdk",
    allowed_boards: Iterable[str] | None = None,
    owns_store: bool = False,
) -> AsyncChronikonClient:
    return AsyncChronikonClient(
        _LocalBackend(
            store,
            actor=actor,
            allowed_boards=allowed_boards,
            owns_store=owns_store,
        )
    )


def connect_http_async(
    base_url: str,
    *,
    token: str | None = None,
    actor: str = "sdk",
    http: Any | None = None,
    timeout: float = 30.0,
) -> AsyncChronikonClient:
    return AsyncChronikonClient(
        _HttpBackend(base_url, token=token, actor=actor, http=http, timeout=timeout)
    )


def connect_http(
    base_url: str,
    *,
    token: str | None = None,
    actor: str = "sdk",
    timeout: float = 30.0,
) -> ChronikonClient:
    return ChronikonClient(
        connect_http_async(base_url, token=token, actor=actor, timeout=timeout)
    )


def from_resolved_config_async(cfg: ResolvedConfig) -> AsyncChronikonClient:
    actor = cfg.actor or "sdk"
    if cfg.mode == "local":
        return open_local_async(
            cfg.sqlite_path, actor=actor, allowed_boards=cfg.allowed_boards
        )
    if cfg.mode == "http":
        assert cfg.api_base_url is not None
        return connect_http_async(
            cfg.api_base_url, token=cfg.api_token, actor=actor
        )
    if cfg.mode == "mongo":
        from kanban_shared import MongoAsyncBoardStore
        from kanban_shared.db import async_client, async_db

        client = async_client(cfg.mongo_url)
        db = async_db(client, cfg.db_name)
        store = MongoAsyncBoardStore(db, client=client)
        return from_store(
            store,
            actor=actor,
            allowed_boards=cfg.allowed_boards,
            owns_store=True,
        )
    raise ConfigError(f"unsupported mode: {cfg.mode!r}")


def from_config_async(
    *,
    cwd: Path | str | None = None,
    config_path: Path | str | None = None,
    allow_local_config: bool = True,
    default_mode: Any = "local",
    **overrides: Any,
) -> AsyncChronikonClient:
    cfg = load_config(
        cwd=cwd,
        config_path=config_path,
        allow_local_config=allow_local_config,
        default_mode=default_mode,
        **overrides,
    )
    return from_resolved_config_async(cfg)


def from_config(
    *,
    cwd: Path | str | None = None,
    config_path: Path | str | None = None,
    allow_local_config: bool = True,
    default_mode: Any = "local",
    **overrides: Any,
) -> ChronikonClient:
    return ChronikonClient(
        from_config_async(
            cwd=cwd,
            config_path=config_path,
            allow_local_config=allow_local_config,
            default_mode=default_mode,
            **overrides,
        )
    )


__all__ = [
    "AsyncChronikonClient",
    "ChronikonClient",
    "connect_http",
    "connect_http_async",
    "from_config",
    "from_config_async",
    "from_resolved_config_async",
    "from_store",
    "open_local",
    "open_local_async",
]
