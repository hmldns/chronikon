"""``CardState`` — the aggregated view of one card, derived from its events."""
from __future__ import annotations
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class CardComment(BaseModel):
    comment: str
    author: str | None = None
    ts: datetime


class CardLink(BaseModel):
    related_card_id: str
    relation: str
    ts: datetime


class CardState(BaseModel):
    """The current state of a card, computed by ``fold(events)``.

    Note this is a derived view, never the source of truth — events are.
    Re-computable at any time by replaying the event stream.
    """

    model_config = ConfigDict(populate_by_name=True)

    card_id: str = Field(description="Opaque UUID — internal identifier.")
    card_number: str | None = Field(
        default=None,
        description=(
            "Human-readable monotonic number, e.g. 'INVOICE-042'. "
            "Allocated atomically at create time via the board's counter "
            "document. Stable across the card's lifetime; safe to embed "
            "in URLs."
        ),
    )
    status: str
    fields: dict[str, Any] = Field(default_factory=dict)
    comments: list[CardComment] = Field(default_factory=list)
    links: list[CardLink] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime
    archived: bool = False
    archived_reason: str | None = None
    deleted: bool = False
    deleted_reason: str | None = None
    deleted_at: datetime | None = None
