"""Tests for build_model_from_schema — JSON Schema → reconstructed Pydantic."""
from __future__ import annotations
from typing import Annotated, Literal

import pytest
from pydantic import BaseModel, Field, ValidationError

from kanban_shared import BoardMeta
from kanban_shared import build_model_from_schema


def _meta_from_pydantic(name: str, model_cls: type[BaseModel]) -> BoardMeta:
    """Helper: same flow the CLI uses to register a schema."""
    return BoardMeta(
        name=name,
        json_schema=model_cls.model_json_schema(),
    )


class TestSimpleSchemas:
    def test_required_string_with_pattern(self):
        class Card(BaseModel):
            invoice_number: Annotated[str, Field(pattern=r"^[A-Z]{2}-\d{4}-\d{3}$")]

        meta = _meta_from_pydantic("invoice", Card)
        Reconstructed = build_model_from_schema(meta)

        # Valid input
        ok = Reconstructed(invoice_number="AC-2026-013")
        assert ok.invoice_number == "AC-2026-013"

        # Bad pattern is rejected
        with pytest.raises(ValidationError):
            Reconstructed(invoice_number="not-a-number")

    def test_int_bounds(self):
        class Card(BaseModel):
            hours: Annotated[int, Field(ge=0)]
            rate:  Annotated[int, Field(gt=0)]

        meta = _meta_from_pydantic("invoice", Card)
        Reconstructed = build_model_from_schema(meta)

        Reconstructed(hours=0, rate=80)        # boundary OK
        with pytest.raises(ValidationError):
            Reconstructed(hours=-1, rate=80)
        with pytest.raises(ValidationError):
            Reconstructed(hours=0, rate=0)

    def test_optional_field_with_default(self):
        class Card(BaseModel):
            note: str | None = None

        meta = _meta_from_pydantic("x", Card)
        R = build_model_from_schema(meta)

        # Note: skip explicit; default applied
        instance = R()
        assert instance.note is None
        # Can explicitly pass
        instance2 = R(note="hi")
        assert instance2.note == "hi"

    def test_literal_renders_as_string(self):
        """Literal types in Pydantic become enum in JSON Schema. Our
        reconstruction maps them back to plain str (we lose the enum
        constraint but the schema is still queried via get_board_schema
        for the agent to see)."""
        class Card(BaseModel):
            lane: Literal["W", "E", "P"]

        meta = _meta_from_pydantic("x", Card)
        R = build_model_from_schema(meta)

        # Accepts anything (we degraded to str), but the SCHEMA stored
        # in BoardMeta.json_schema still carries the enum, which the
        # MCP exposes via get_board_schema.
        instance = R(lane="W")
        assert instance.lane == "W"
        assert "lane" in meta.json_schema["properties"]
        assert meta.json_schema["properties"]["lane"]["enum"] == ["W", "E", "P"]


class TestMissingRequired:
    def test_missing_required_field_rejected(self):
        class Card(BaseModel):
            client: Annotated[str, Field(min_length=1)]
            hours:  Annotated[int, Field(ge=0)]

        meta = _meta_from_pydantic("x", Card)
        R = build_model_from_schema(meta)

        with pytest.raises(ValidationError):
            R(client="acme")  # hours missing
