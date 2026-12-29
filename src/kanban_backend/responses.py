"""HTTP response models for the dashboard API.

These are the *wire types* the frontend consumes. Annotating every route
with one of these makes FastAPI's auto-OpenAPI useful — and the
TS frontend types are then generated from it (see Makefile's gen-types
target + frontend/package.json's `gen:types` script).

Keep these in lockstep with frontend/src/types/api.ts (regenerated whenever
this file changes).
"""
from __future__ import annotations
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from kanban_shared import CardState
from kanban_shared.presentation import BoardPresentation


class BoardSummary(BaseModel):
    """Row in the `/api/boards` list endpoint."""

    name: str
    version: int
    card_count: int = Field(description="Distinct card_ids in this board.")
    event_count: int = Field(description="All event docs (every change).")
    statuses: list[str]
    preview_fields: list[str]
    registered_at: datetime


class BoardSchemaResponse(BaseModel):
    """`/api/boards/{name}/schema` returns the BoardMeta with all its
    metadata (including the JSON Schema for the card fields)."""

    model_config = ConfigDict(populate_by_name=True)

    doc_type: str = Field(default="meta", alias="_doc_type")
    name: str
    version: int
    json_schema: dict[str, Any] = Field(
        description="Pydantic-generated JSON Schema for the board's card type."
    )
    statuses: list[str]
    transitions: dict[str, list[str]]
    preview_fields: list[str]
    presentation: BoardPresentation = Field(default_factory=BoardPresentation)
    number_prefix: str | None = None
    number_padding: int = 3
    registered_from: str | None = None
    registered_at: datetime


class CardView(CardState):
    """``CardState`` extended with the dashboard-side public URL. The URL is
    derived from the env-driven ``KANBAN_PUBLIC_URL`` + the card's
    ``card_number`` (falls back to ``card_id`` when the card predates the
    counter). Computed at response-build time, not stored in events."""

    card_url: str = Field(
        description="Public dashboard link for this card. Stable as long as "
        "card_number is — safe to embed in emails, slack, ticket bodies."
    )


class CardWithHistory(BaseModel):
    """`/api/boards/{name}/cards/{card_id}` — current state + optional events."""

    state: CardView
    events: list[dict[str, Any]] | None = Field(
        default=None,
        description="Raw event documents in chronological order. Present "
        "only when ``include_history=true``.",
    )
