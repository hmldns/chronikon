"""Canonical command DTO + schema utilities for ``kanban_core``.

``CardResult`` composes the existing ``kanban_shared.CardState`` so the MCP,
FastAPI, and embedded surfaces all return ONE card shape and can't drift. The
runtime schema→model builder is re-exported from ``kanban_shared`` for callers
that construct a ``CommandService``.
"""
from __future__ import annotations
from typing import Any

from pydantic import BaseModel, Field

from kanban_shared import CardState, build_model_from_schema, card_url, status_literal

__all__ = ["CardResult", "build_model_from_schema", "status_literal"]


class CardResult(BaseModel):
    """Canonical result of a Kanban command.

    Wraps the folded ``CardState`` (the existing read model) plus the public
    card URL and command-specific idempotency flags. ``card_id`` / ``card_number``
    are read off the embedded state; :meth:`card_view` renders the legacy flat
    ``CardView`` shape (state fields + ``card_url``) for adapters that must
    preserve the existing wire format.
    """

    state: CardState
    card_url: str
    already_existed: bool = Field(
        default=False,
        description="create_card: an existing card matched dedupe_on and was "
        "returned instead of creating a new one.",
    )
    already_deleted: bool = Field(
        default=False,
        description="delete_card: the card was already deleted (idempotent no-op).",
    )
    matched_on: list[str] | None = Field(
        default=None,
        description="create_card: the dedupe_on fields that matched when "
        "already_existed is true.",
    )

    @classmethod
    def of(cls, state: CardState, board: str, **flags: Any) -> "CardResult":
        """Build a result for ``state`` on ``board``, deriving the card URL."""
        return cls(
            state=state,
            card_url=card_url(board, state.card_number, state.card_id),
            **flags,
        )

    @property
    def card_id(self) -> str:
        return self.state.card_id

    @property
    def card_number(self) -> str | None:
        return self.state.card_number

    def card_view(self) -> dict[str, Any]:
        """The card rendered in the legacy ``CardView`` shape: every
        ``CardState`` field plus ``card_url``. Adapters (MCP dict / FastAPI
        ``CardView``) build their concrete response from this."""
        doc = self.state.model_dump(mode="json")
        doc["card_url"] = self.card_url
        return doc
