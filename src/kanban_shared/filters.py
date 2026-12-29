"""Shared card filtering and search language used by queries, CLI, SDK, and MCP.

Each filter kwarg is ``field[__op]=value``. Supported ops:

  =            exact match
  __contains   substring (case-sensitive)
  __icontains  substring (case-insensitive)
  __gte        >= (lexical or numeric depending on field type)
  __lte        <=
  __in         value is one of an iterable

Optional ``search`` performs a case-insensitive substring match across
``card_id``, ``card_number``, ``status``, stringified field values, and
comment text.
"""
from __future__ import annotations
import json
from typing import Any, Iterable

from .card_state import CardState

_OP_SUFFIXES = ("__contains", "__icontains", "__gte", "__lte", "__in")


def _split_key(key: str) -> tuple[str, str]:
    """Split ``field__op`` into ``(field, op)`` — default op = ``"eq"``."""
    for sfx in _OP_SUFFIXES:
        if key.endswith(sfx):
            return key[: -len(sfx)], sfx[2:]
    return key, "eq"


def _matches(field_value: Any, op: str, target: Any) -> bool:
    if op == "eq":
        return field_value == target
    if op == "in":
        try:
            return field_value in target
        except TypeError:
            return False
    if field_value is None:
        return False
    if op == "contains":
        return isinstance(field_value, str) and target in field_value
    if op == "icontains":
        return (
            isinstance(field_value, str)
            and isinstance(target, str)
            and target.lower() in field_value.lower()
        )
    if op == "gte":
        try:
            return field_value >= target
        except TypeError:
            return False
    if op == "lte":
        try:
            return field_value <= target
        except TypeError:
            return False
    return False


def _search_matches(state: CardState, needle: str) -> bool:
    q = needle.strip().lower()
    if not q:
        return True
    if q in state.card_id.lower():
        return True
    if state.card_number and q in state.card_number.lower():
        return True
    if q in state.status.lower():
        return True
    for value in state.fields.values():
        if value is None:
            continue
        if isinstance(value, str):
            if q in value.lower():
                return True
        else:
            if q in json.dumps(value, default=str).lower():
                return True
    for c in state.comments:
        if q in c.comment.lower() or (c.author and q in c.author.lower()):
            return True
    return False


def card_matches(
    state: CardState,
    *,
    status: str | None = None,
    include_archived: bool = False,
    include_deleted: bool = False,
    field_filters: dict[str, Any] | None = None,
    search: str | None = None,
) -> bool:
    """Return True iff ``state`` satisfies every filter."""
    if state.deleted and not include_deleted:
        return False
    if state.archived and not include_archived:
        return False
    if status is not None and state.status != status:
        return False
    for key, target in (field_filters or {}).items():
        field, op = _split_key(key)
        if not _matches(state.fields.get(field), op, target):
            return False
    if search is not None and not _search_matches(state, search):
        return False
    return True


def filter_cards(
    states: Iterable[CardState],
    *,
    status: str | None = None,
    include_archived: bool = False,
    include_deleted: bool = False,
    field_filters: dict[str, Any] | None = None,
    search: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[CardState]:
    """Apply filters + paginate. Returns matching states in input order."""
    matching = [
        s
        for s in states
        if card_matches(
            s,
            status=status,
            include_archived=include_archived,
            include_deleted=include_deleted,
            field_filters=field_filters,
            search=search,
        )
    ]
    return matching[offset : offset + limit]
