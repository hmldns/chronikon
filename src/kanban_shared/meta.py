"""Per-board metadata: the ``_meta`` document inside each kanban collection.

Written exclusively by the CLI's ``schema register`` command. Read by the
MCP server (to build typed tools) and the backend (to render the dashboard).
"""
from __future__ import annotations
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .presentation import BoardPresentation


def _now() -> datetime:
    return datetime.now(timezone.utc)


META_DOC_ID = "_meta"
"""Singleton document id used inside a collection to store its BoardMeta.
Picking a fixed string id (instead of an ObjectId) lets us upsert by ``_id``
and query for it cheaply without an index."""


class BoardMeta(BaseModel):
    """Schema + display config for one kanban board (= one Mongo collection)."""

    model_config = ConfigDict(populate_by_name=True)

    doc_type: Literal["meta"] = Field(default="meta", alias="_doc_type")
    name: str = Field(description="Board name; matches the Mongo collection name.")
    version: int = Field(
        default=1,
        ge=1,
        description="Bumped by the CLI on every successful re-register.",
    )

    json_schema: dict = Field(
        description="JSON Schema generated from the user's Pydantic class via "
        "``BaseModel.model_json_schema()``. Used by the MCP server to "
        "reconstruct a runtime model via ``pydantic.create_model``."
    )

    statuses: list[str] = Field(
        default_factory=lambda: ["todo", "in_progress", "done", "archived"],
        min_length=1,
        description="Ordered list of status names; drives column order in the dashboard.",
    )
    transitions: dict[str, list[str]] = Field(
        default_factory=dict,
        description="from_status → [allowed to_statuses]. Empty dict means "
        "all transitions are allowed (no FSM enforcement).",
    )
    preview_fields: list[str] = Field(
        default_factory=list,
        description="Field names to show on the collapsed card in the dashboard. "
        "Empty = all fields.",
    )
    presentation: BoardPresentation = Field(default_factory=BoardPresentation)
    number_prefix: str | None = Field(
        default=None,
        description="Display prefix for allocated card numbers (defaults to name.upper()).",
    )
    number_padding: int = Field(
        default=3,
        ge=0,
        description="Minimum zero-padding width for card numbers; 0 or 1 yields unpadded numbers (e.g. I-7).",
    )

    registered_from: str | None = Field(
        default=None,
        description="Filesystem path of the .py file the CLI imported. "
        "For audit / future re-runs.",
    )
    registered_at: datetime = Field(default_factory=_now)

    @model_validator(mode="after")
    def validate_presentation(self):
        self.presentation.validate_for_board(self.json_schema, self.statuses)
        return self

    @property
    def initial_status(self) -> str:
        """The status a new card starts in by default — first entry in
        ``statuses`` unless overridden by the caller of ``CardCreated``."""
        return self.statuses[0]

    @property
    def card_number_prefix(self) -> str:
        """Effective prefix for display card numbers."""
        return self.number_prefix or self.name.upper()

    def format_card_number(self, sequence: int) -> str:
        """Format a positive integer counter value according to this board's settings."""
        prefix = self.card_number_prefix
        if self.number_padding <= 1:
            return f"{prefix}-{sequence}"
        return f"{prefix}-{sequence:0{self.number_padding}d}"

    def is_transition_allowed(self, from_status: str, to_status: str) -> bool:
        """True iff the FSM permits this transition. When ``transitions`` is
        empty, all transitions between known statuses are allowed."""
        if to_status not in self.statuses:
            return False
        if not self.transitions:
            return from_status in self.statuses
        allowed = self.transitions.get(from_status, [])
        return to_status in allowed


def parse_meta(doc: dict) -> BoardMeta:
    """Inflate a raw Mongo ``_meta`` document into a typed BoardMeta."""
    payload = {k: v for k, v in doc.items() if k != "_id"}
    return BoardMeta.model_validate(payload)


def meta_to_doc(meta: BoardMeta) -> dict:
    """Serialize a BoardMeta for insertion into Mongo. Adds the
    ``_id = META_DOC_ID`` singleton key alongside ``_doc_type``."""
    doc = meta.model_dump(by_alias=True, mode="json")
    doc["_id"] = META_DOC_ID
    return doc
