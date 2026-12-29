"""Reconstruct a runtime Pydantic model from a board's stored JSON Schema.

Relocated from ``kanban_mcp.schema_loader`` into the shared layer so every
consumer that validates incoming card fields — the MCP server and, now,
``kanban_core.CommandService`` — builds the validation model from one place.

The CLI registers a board by importing the user's ``.py`` and generating JSON
Schema via ``BaseModel.model_json_schema()``; that schema is stored in
``BoardMeta.json_schema``. Here we read it back and rebuild a model close
enough to the original to validate command/tool args — without importing the
user's original module (which may not be available in the runtime container).
"""
from __future__ import annotations
from typing import Any

from pydantic import BaseModel, Field, create_model
from pydantic.fields import FieldInfo

from .meta import BoardMeta


# Map JSON Schema primitive types to Python types.
_JSON_PRIM = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "object": dict,
    "array": list,
}


def _resolve_type(prop: dict) -> type:
    """Best-effort: pick a Python type from a JSON Schema property descriptor.

    Handles the common cases: typed primitive, nullable (``anyOf [T, null]``),
    enum (falls back to ``str``), and ``Any`` for things we don't yet handle
    (refs, allOf, etc.).
    """
    if "anyOf" in prop:
        # Filter out the "null" branch — that's just nullability; we encode
        # nullability via Optional below.
        non_null = [b for b in prop["anyOf"] if b.get("type") != "null"]
        if len(non_null) == 1:
            return _resolve_type(non_null[0])
    if "enum" in prop:
        # We can't build a real Literal from runtime values cleanly; fall back
        # to str (the most common enum case) and let any pattern constraint
        # catch invalid values.
        return str
    t = prop.get("type")
    if isinstance(t, list):
        # Multi-type schemas: pick the first non-null.
        first = next((x for x in t if x != "null"), "string")
        return _JSON_PRIM.get(first, str)
    return _JSON_PRIM.get(t, Any)


def _is_nullable(prop: dict) -> bool:
    if prop.get("nullable") is True:
        return True
    if "anyOf" in prop:
        return any(b.get("type") == "null" for b in prop["anyOf"])
    if isinstance(prop.get("type"), list):
        return "null" in prop["type"]
    return False


def _make_field_info(prop: dict, required: bool) -> FieldInfo:
    """Translate JSON Schema constraints into a Pydantic ``Field()``."""
    kwargs: dict[str, Any] = {}
    if "description" in prop:
        kwargs["description"] = prop["description"]
    if "pattern" in prop:
        kwargs["pattern"] = prop["pattern"]
    if "minimum" in prop:
        kwargs["ge"] = prop["minimum"]
    if "maximum" in prop:
        kwargs["le"] = prop["maximum"]
    if "exclusiveMinimum" in prop:
        kwargs["gt"] = prop["exclusiveMinimum"]
    if "exclusiveMaximum" in prop:
        kwargs["lt"] = prop["exclusiveMaximum"]
    if "minLength" in prop:
        kwargs["min_length"] = prop["minLength"]
    if "maxLength" in prop:
        kwargs["max_length"] = prop["maxLength"]
    if "minItems" in prop:
        kwargs["min_length"] = prop["minItems"]
    if "maxItems" in prop:
        kwargs["max_length"] = prop["maxItems"]
    if not required:
        # If optional and a default is present in schema, use it; else None.
        kwargs["default"] = prop.get("default", None)
    return Field(**kwargs) if kwargs else Field()


def build_model_from_schema(meta: BoardMeta) -> type[BaseModel]:
    """Reconstruct a Pydantic model class from a board's stored JSON Schema."""
    schema = meta.json_schema
    name = schema.get("title", meta.name.replace("-", "_").title()) + "Card"

    properties = schema.get("properties", {})
    required_set: set[str] = set(schema.get("required", []))

    field_defs: dict[str, Any] = {}
    for field_name, prop in properties.items():
        py_type = _resolve_type(prop)
        required = field_name in required_set
        if not required and not _is_nullable(prop):
            # Make optional fields actually Optional in the type to match the
            # original Pydantic class' intent.
            py_type = py_type | None  # type: ignore[operator]
        field_defs[field_name] = (py_type, _make_field_info(prop, required))

    return create_model(name, **field_defs)


def status_literal(meta: BoardMeta) -> tuple[str, ...]:
    """Tuple of valid status names; used to build ``Literal[...]`` for status
    arguments at runtime."""
    return tuple(meta.statuses)
