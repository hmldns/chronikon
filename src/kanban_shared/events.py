"""Append-only events. Every state change on a card is an event document
in Mongo. State is derived by ``fold(events)`` — never stored canonically.

The discriminated union below is the wire format. New event types can be
added by extending the ``Event`` Annotated alias + updating ``aggregation.fold``.
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field


# ─── Base ────────────────────────────────────────────────────────────────────


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _new_event_id() -> str:
    return uuid4().hex


class _EventBase(BaseModel):
    """Shared fields on every event. ``_doc_type`` lets us discriminate events
    from the singleton ``_meta`` document inside the same collection."""

    model_config = ConfigDict(populate_by_name=True)

    doc_type: Literal["event"] = Field(default="event", alias="_doc_type")
    event_id: str = Field(default_factory=_new_event_id)
    card_id: str
    actor: str | None = Field(
        default=None,
        description="Who emitted: agent name, 'cli', 'human', or None",
    )
    ts: datetime = Field(default_factory=_now)


# ─── Event variants ──────────────────────────────────────────────────────────


class CardCreated(_EventBase):
    """First event for a card. Carries the full initial field bundle."""

    type: Literal["created"] = "created"
    fields: dict[str, Any] = Field(
        default_factory=dict,
        description="Initial field bundle, validated against the board's create-required subset.",
    )
    initial_status: str = Field(
        default="todo",
        description="Status the card starts in. Must be present in board meta's statuses.",
    )
    card_number: str | None = Field(
        default=None,
        description=(
            "Human-readable monotonic number (e.g. 'INVOICE-042'). Allocated "
            "by the writer (typically MCP create_card) via the board's atomic "
            "counter. Optional for forward-compat with pre-counter cards."
        ),
    )


class CardFieldUpdated(_EventBase):
    """Partial field update. Only listed fields are written; others untouched."""

    type: Literal["field_updated"] = "field_updated"
    fields: dict[str, Any] = Field(
        description="Sparse dict of field_name → new_value.",
    )


class CardStatusChanged(_EventBase):
    """Status transition. ``from_status``/``to_status`` are board-defined names.
    Transition validation (whether to_status is reachable from from_status) is
    enforced at write time by whoever produces the event — fold() trusts the
    sequence as already-validated history."""

    type: Literal["status_changed"] = "status_changed"
    from_status: str
    to_status: str
    reason: str | None = None


class CardCommented(_EventBase):
    """Free-text note appended to the card's comment thread."""

    type: Literal["commented"] = "commented"
    comment: str
    author: str | None = None


class CardLinked(_EventBase):
    """Relationship to another card. ``relation`` is free-form
    (parent / child / blocks / related / batch / ...)."""

    type: Literal["linked"] = "linked"
    related_card_id: str
    relation: str


class CardArchived(_EventBase):
    """Put the card in cold storage. Aggregation hides archived cards from
    default queries but their events stay so history is preserved. Distinct
    from ``CardDeleted``: an archived card is meant to stay around (for
    reference / undo), a deleted one is logically gone."""

    type: Literal["archived"] = "archived"
    reason: str | None = None


class CardDeleted(_EventBase):
    """Logical deletion. The card disappears from every default query — list,
    find, get-by-handle on the board surface — and from the dashboard.
    Events stay on disk so the history is auditable; aggregation marks
    ``state.deleted = True`` and ``include_deleted=True`` consumers can
    still see it.

    This is event-sourced deletion: NEVER drop the underlying Mongo
    documents to "delete" a card. Emit this event instead."""

    type: Literal["deleted"] = "deleted"
    reason: str | None = None


Event = Annotated[
    CardCreated
    | CardFieldUpdated
    | CardStatusChanged
    | CardCommented
    | CardLinked
    | CardArchived
    | CardDeleted,
    Field(discriminator="type"),
]
"""Discriminated union of every event type. Pydantic picks the right variant
from the ``type`` field on parse. Use ``parse_event(doc)`` below to inflate
a Mongo document."""


def parse_event(doc: dict) -> _EventBase:
    """Inflate a raw Mongo document into the right typed event subclass.

    Strips the ``_id`` Mongo key (we use our own ``event_id`` field) and
    accepts both the alias form (``_doc_type``) and the python attribute
    name (``doc_type``).
    """
    payload = {k: v for k, v in doc.items() if k != "_id"}
    # The discriminator union doesn't dispatch from a bare dict via .model_validate;
    # we do an explicit type switch below.
    t = payload.get("type")
    cls: type[_EventBase]
    if t == "created":
        cls = CardCreated
    elif t == "field_updated":
        cls = CardFieldUpdated
    elif t == "status_changed":
        cls = CardStatusChanged
    elif t == "commented":
        cls = CardCommented
    elif t == "linked":
        cls = CardLinked
    elif t == "archived":
        cls = CardArchived
    elif t == "deleted":
        cls = CardDeleted
    else:
        raise ValueError(f"unknown event type: {t!r}")
    return cls.model_validate(payload)


def event_to_doc(event: _EventBase) -> dict:
    """Serialize an event for insertion into Mongo. Uses the ``_doc_type``
    alias on the way out so the document is queryable by it."""
    return event.model_dump(by_alias=True, mode="json")
