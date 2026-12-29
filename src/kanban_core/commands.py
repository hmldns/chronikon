"""``CommandService`` — the single source of command logic.

Every write (create / update / change_status / add_comment / archive / delete /
import) flows through this async service. It owns schema validation,
``dedupe_on`` idempotency, FSM enforcement, actor stamping, handle resolution
(both UUID ``card_id`` and display ``card_number``), and atomic card-number
allocation; the underlying ``AsyncBoardRepository`` stays pure storage I/O.

Rejections raise ``CommandError`` subclasses (adapters map them to HTTP 4xx,
CLI exit codes, or MCP ``{"error": ...}``); successes return a canonical
``CardResult``.
"""
from __future__ import annotations
from datetime import datetime
from typing import Any, Sequence
from uuid import uuid4

from pydantic import ValidationError, create_model

from kanban_shared import (
    AsyncBoardRepository,
    BoardMeta,
    CardArchived,
    CardCommented,
    CardCreated,
    CardDeleted,
    CardFieldUpdated,
    CardLinked,
    CardNotFound,
    CardState,
    CardStatusChanged,
    build_model_from_schema,
    fold,
    parse_card_number_sequence,
)
from kanban_shared.events import _EventBase

from .schemas import CardResult


# ─── Errors ──────────────────────────────────────────────────────────────────
class CommandError(Exception):
    """Base class for command rejections. Adapters map subclasses to their own
    error envelopes (HTTP status, CLI exit code, MCP error dict)."""


class FieldValidationError(CommandError):
    """A field value failed the board's schema constraint."""

    def __init__(self, errors: Any) -> None:
        self.errors = errors
        super().__init__(f"field validation failed: {errors}")


class UnknownFieldError(CommandError):
    """A referenced field is not part of the board schema."""


class InvalidStatusError(CommandError):
    """A status value is not one of the board's declared statuses."""


class TransitionNotAllowedError(CommandError):
    """A status transition is rejected by the board's FSM."""


class CardNotFoundError(CommandError):
    """No card matched the given card_id / card_number."""


class PermissionDeniedError(CommandError):
    """Caller is not authorized to perform this operation on the target board."""


# ─── Service ─────────────────────────────────────────────────────────────────
class CommandService:
    """Async command service bound to ONE board.

    Construct with any :class:`kanban_shared.AsyncBoardRepository` (MongoDB,
    SQLite, or custom) and the board's ``BoardMeta`` (or use :meth:`for_board`).
    """

    def __init__(
        self,
        repo: AsyncBoardRepository,
        meta: BoardMeta,
        *,
        default_actor: str = "system",
    ) -> None:
        self._repo = repo
        self._meta = meta
        self._model = build_model_from_schema(meta)
        self._statuses = tuple(meta.statuses)
        self._namespace = meta.card_number_prefix
        self._padding = meta.number_padding
        self._default_actor = default_actor

    @classmethod
    async def for_board(
        cls, repo: AsyncBoardRepository, *, default_actor: str = "system"
    ) -> "CommandService":
        """Build a service, loading the board's ``BoardMeta`` from the repo."""
        meta = await repo.get_meta()
        return cls(repo, meta, default_actor=default_actor)

    @property
    def board(self) -> str:
        return self._meta.name

    @property
    def meta(self) -> BoardMeta:
        return self._meta

    # ─── create ──────────────────────────────────────────────────────────────
    async def create_card(
        self,
        fields: dict[str, Any],
        *,
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
        actor: str | None = None,
        card_id: str | None = None,
        card_number: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Create a card. Validates ``fields`` against the board schema,
        optionally short-circuits on ``dedupe_on`` (returns the existing
        non-archived/non-deleted match), allocates an atomic card_number (or
        preserves an explicit ``card_number`` while advancing the counter floor),
        and appends a ``CardCreated`` event inside a storage write transaction."""
        try:
            validated = self._model(**fields)
        except ValidationError as e:
            raise FieldValidationError(e.errors()) from e

        status = initial_status or self._meta.initial_status
        if status not in self._statuses:
            raise InvalidStatusError(
                f"initial_status {status!r} not in {list(self._statuses)}"
            )
        validated_fields = validated.model_dump(mode="json")

        if dedupe_on:
            unknown = [k for k in dedupe_on if k not in self._model.model_fields]
            if unknown:
                raise UnknownFieldError(
                    f"dedupe_on contains unknown fields: {unknown}"
                )

        async with self._repo.write_transaction():
            if dedupe_on:
                for state in await self._repo.list_all_card_states():
                    if state.archived or state.deleted:
                        continue
                    if all(
                        state.fields.get(k) == validated_fields.get(k)
                        for k in dedupe_on
                    ):
                        return CardResult.of(
                            state,
                            self.board,
                            already_existed=True,
                            matched_on=list(dedupe_on),
                        )

            cid = card_id or uuid4().hex
            if card_number is not None:
                number = card_number
                seq = parse_card_number_sequence(card_number, self._namespace)
                if seq is not None:
                    await self._repo.ensure_counter_at_least(self._namespace, seq)
            else:
                number = await self._repo.allocate_card_number(
                    self._namespace, padding=self._padding
                )

            event_kwargs: dict[str, Any] = {
                "card_id": cid,
                "card_number": number,
                "fields": validated_fields,
                "initial_status": status,
                "actor": actor or self._default_actor,
            }
            if ts is not None:
                event_kwargs["ts"] = ts
            event = CardCreated(**event_kwargs)
            await self._repo.append_event(event)
            return CardResult.of(fold([event]), self.board, already_existed=False)

    # ─── update ──────────────────────────────────────────────────────────────
    async def update_card(
        self,
        card_id: str,
        fields: dict[str, Any],
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Sparse field update. ``card_id`` may be a UUID or display card_number."""
        for key, value in fields.items():
            if key not in self._model.model_fields:
                raise UnknownFieldError(
                    f"unknown field {key!r} for board {self.board!r}"
                )
            field_info = self._model.model_fields[key]
            single = create_model(
                "Single", **{key: (field_info.annotation, field_info)}
            )
            try:
                single(**{key: value})
            except ValidationError as e:
                raise FieldValidationError(e.errors()) from e

        async with self._repo.write_transaction():
            before = await self._require_card(card_id)
            kwargs: dict[str, Any] = {
                "card_id": before.card_id,
                "fields": fields,
                "actor": actor or self._default_actor,
            }
            if ts is not None:
                kwargs["ts"] = ts
            await self._repo.append_event(CardFieldUpdated(**kwargs))
            return await self._result_after(before.card_id)

    # ─── change_status ────────────────────────────────────────────────────────
    async def change_status(
        self,
        card_id: str,
        status: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Transition a card's status, enforcing the board FSM."""
        if status not in self._statuses:
            raise InvalidStatusError(
                f"status {status!r} not in {list(self._statuses)}"
            )
        async with self._repo.write_transaction():
            before = await self._require_card(card_id)
            if not self._meta.is_transition_allowed(before.status, status):
                raise TransitionNotAllowedError(
                    f"transition {before.status!r} -> {status!r} not allowed by FSM"
                )
            kwargs: dict[str, Any] = {
                "card_id": before.card_id,
                "from_status": before.status,
                "to_status": status,
                "reason": reason,
                "actor": actor or self._default_actor,
            }
            if ts is not None:
                kwargs["ts"] = ts
            await self._repo.append_event(CardStatusChanged(**kwargs))
            return await self._result_after(before.card_id)

    # ─── add_comment ──────────────────────────────────────────────────────────
    async def add_comment(
        self,
        card_id: str,
        comment: str,
        *,
        author: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Append a comment to a card's thread."""
        async with self._repo.write_transaction():
            before = await self._require_card(card_id)
            effective_actor = actor or self._default_actor
            kwargs: dict[str, Any] = {
                "card_id": before.card_id,
                "comment": comment,
                "author": author or effective_actor,
                "actor": effective_actor,
            }
            if ts is not None:
                kwargs["ts"] = ts
            await self._repo.append_event(CardCommented(**kwargs))
            return await self._result_after(before.card_id)

    # ─── link ─────────────────────────────────────────────────────────────────
    async def link_card(
        self,
        card_id: str,
        related_card_id: str,
        relation: str,
        *,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Record a relationship edge to another card."""
        async with self._repo.write_transaction():
            before = await self._require_card(card_id)
            kwargs: dict[str, Any] = {
                "card_id": before.card_id,
                "related_card_id": related_card_id,
                "relation": relation,
                "actor": actor or self._default_actor,
            }
            if ts is not None:
                kwargs["ts"] = ts
            await self._repo.append_event(CardLinked(**kwargs))
            return await self._result_after(before.card_id)

    # ─── archive ──────────────────────────────────────────────────────────────
    async def archive_card(
        self,
        card_id: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Soft-archive a card (hidden from default queries; history kept)."""
        async with self._repo.write_transaction():
            before = await self._require_card(card_id)
            kwargs: dict[str, Any] = {
                "card_id": before.card_id,
                "reason": reason,
                "actor": actor or self._default_actor,
            }
            if ts is not None:
                kwargs["ts"] = ts
            await self._repo.append_event(CardArchived(**kwargs))
            return await self._result_after(before.card_id)

    # ─── delete ───────────────────────────────────────────────────────────────
    async def delete_card(
        self,
        card_id: str,
        *,
        reason: str | None = None,
        actor: str | None = None,
        ts: datetime | None = None,
    ) -> CardResult:
        """Logically delete a card. Accepts uuid card_id or human card_number.
        Idempotent: deleting an already-deleted card returns its state with
        ``already_deleted=True`` and appends no event."""
        async with self._repo.write_transaction():
            before = await self._resolve_card(card_id)
            if before is None:
                raise CardNotFoundError(f"card {card_id!r} not found")
            if before.deleted:
                return CardResult.of(before, self.board, already_deleted=True)
            kwargs: dict[str, Any] = {
                "card_id": before.card_id,
                "reason": reason,
                "actor": actor or self._default_actor,
            }
            if ts is not None:
                kwargs["ts"] = ts
            await self._repo.append_event(CardDeleted(**kwargs))
            return await self._result_after(before.card_id, already_deleted=False)

    # ─── repeatable historical import ────────────────────────────────────────
    async def import_card_events(
        self,
        events: Sequence[_EventBase],
        *,
        dedupe_on: list[str] | None = None,
        reserve_counter_floor: int | None = None,
    ) -> CardResult:
        """Import a validated historical event sequence for one card.

        Preserves historical ``card_number``, ``ts``, ``actor``, and notes while
        enforcing schema validation and advancing the board counter past both
        imported numbers and any explicit ``reserve_counter_floor`` (for gaps).
        Idempotent when ``dedupe_on`` matches an existing card or when the first
        event's ``card_id`` already exists.
        """
        if not events:
            raise FieldValidationError("import_card_events requires at least one event")
        first = events[0]
        if not isinstance(first, CardCreated):
            raise FieldValidationError("first imported event must be CardCreated")

        try:
            validated = self._model(**first.fields)
        except ValidationError as e:
            raise FieldValidationError(e.errors()) from e
        if first.initial_status not in self._statuses:
            raise InvalidStatusError(
                f"initial_status {first.initial_status!r} not in {list(self._statuses)}"
            )
        validated_fields = validated.model_dump(mode="json")

        for ev in events[1:]:
            if ev.card_id != first.card_id:
                raise FieldValidationError(
                    f"imported event card_id {ev.card_id!r} != {first.card_id!r}"
                )
            if isinstance(ev, CardStatusChanged) and ev.to_status not in self._statuses:
                raise InvalidStatusError(
                    f"status {ev.to_status!r} not in {list(self._statuses)}"
                )
            if isinstance(ev, CardFieldUpdated):
                for key, value in ev.fields.items():
                    if key not in self._model.model_fields:
                        raise UnknownFieldError(
                            f"unknown field {key!r} for board {self.board!r}"
                        )
                    field_info = self._model.model_fields[key]
                    single = create_model(
                        "Single", **{key: (field_info.annotation, field_info)}
                    )
                    try:
                        single(**{key: value})
                    except ValidationError as e:
                        raise FieldValidationError(e.errors()) from e

        normalized_first = first.model_copy(update={"fields": validated_fields})
        normalized = [normalized_first, *events[1:]]
        # Verify the stream folds cleanly before writing anything.
        folded_preview = fold(normalized)

        async with self._repo.write_transaction():
            # Idempotent by card_id
            existing_id = await self._repo.resolve_card_id(first.card_id)
            if existing_id is not None:
                existing = await self._repo.get_card_state(existing_id)
                if reserve_counter_floor:
                    await self._repo.ensure_counter_at_least(
                        self._namespace, reserve_counter_floor
                    )
                return CardResult.of(existing, self.board, already_existed=True)

            # Idempotent by card_number
            if first.card_number:
                existing_by_num = await self._repo.resolve_card_id(first.card_number)
                if existing_by_num is not None:
                    existing = await self._repo.get_card_state(existing_by_num)
                    if reserve_counter_floor:
                        await self._repo.ensure_counter_at_least(
                            self._namespace, reserve_counter_floor
                        )
                    return CardResult.of(existing, self.board, already_existed=True)

            # Optional idempotent dedupe_on (includes archived/closed cards for imports)
            if dedupe_on:
                unknown = [k for k in dedupe_on if k not in self._model.model_fields]
                if unknown:
                    raise UnknownFieldError(
                        f"dedupe_on contains unknown fields: {unknown}"
                    )
                for state in await self._repo.list_all_card_states():
                    if state.deleted:
                        continue
                    if all(
                        state.fields.get(k) == folded_preview.fields.get(k)
                        for k in dedupe_on
                    ):
                        if reserve_counter_floor:
                            await self._repo.ensure_counter_at_least(
                                self._namespace, reserve_counter_floor
                            )
                        return CardResult.of(
                            state,
                            self.board,
                            already_existed=True,
                            matched_on=list(dedupe_on),
                        )

            floor = reserve_counter_floor or 0
            if first.card_number:
                seq = parse_card_number_sequence(first.card_number, self._namespace)
                if seq is not None:
                    floor = max(floor, seq)
            if floor > 0:
                await self._repo.ensure_counter_at_least(self._namespace, floor)

            await self._repo.append_events(normalized)
            return await self._result_after(first.card_id, already_existed=False)

    # ─── internals ────────────────────────────────────────────────────────────
    async def _require_card(self, handle: str) -> CardState:
        state = await self._resolve_card(handle)
        if state is None:
            raise CardNotFoundError(f"card {handle!r} not found")
        return state

    async def _resolve_card(self, handle: str) -> CardState | None:
        """Resolve a uuid card_id (fast path) or a human card_number."""
        try:
            return await self._repo.get_card_state(handle)
        except CardNotFound:
            resolved_id = await self._repo.resolve_card_id(handle)
            if resolved_id is None:
                return None
            try:
                return await self._repo.get_card_state(resolved_id)
            except CardNotFound:
                return None

    async def _result_after(self, card_id: str, **flags: Any) -> CardResult:
        state = fold(await self._repo.get_card_events(card_id))
        return CardResult.of(state, self.board, **flags)
