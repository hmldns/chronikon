"""FastMCP tool surface for one board — HTTP client edition.

Each tool is a thin wrapper over :class:`KanbanApiClient`: writes POST/PATCH the
kanban command API; reads GET the read API with the rich field-filter language
applied client-side via ``filters.py`` (parity with the legacy in-process
path). No direct Mongo. Return shapes match the historical tool surface so
agents — and the test suite — see identical results.

Tools:
  create_card, update_card, change_status, add_comment, archive_card,
  delete_card, list_cards, get_card, find_cards, get_board_schema
"""
from __future__ import annotations
from typing import Any

from mcp.server.fastmcp import FastMCP

from kanban_shared import BoardMeta, CardState
from kanban_shared.filters import filter_cards

from .client import BoardOperations, KanbanApiError


def _shape(data: dict) -> dict:
    """Add top-level ``card_id`` / ``card_number`` convenience to a CardResult
    JSON so agents can read them without digging into ``state``."""
    state = data.get("state") or {}
    out = dict(data)
    out["card_id"] = state.get("card_id")
    out["card_number"] = state.get("card_number")
    return out


def _error(e: KanbanApiError) -> dict:
    """Surface an API error as the historical ``{"error": ...}`` tool shape."""
    if isinstance(e.detail, dict) and "error" in e.detail:
        return e.detail
    return {"error": str(e.detail)}


def register_tools(
    mcp: FastMCP, client: BoardOperations, meta: BoardMeta, actor: str = "mcp"
) -> None:
    """Register every tool against ``mcp``, bound to ``client`` (HTTP or local)."""
    statuses = list(meta.statuses)
    namespace = meta.card_number_prefix
    schema_dict = meta.model_dump(mode="json")

    ID_NOTE = (
        "\n\nIDENTIFIER DISCIPLINE — READ BEFORE USE:\n"
        f"  • ``card_id`` (uuid hex) and ``card_number`` ('{namespace}-NNN') "
        "are KANBAN-INTERNAL labels identifying this CARD on the board. They "
        "are auto-allocated, never printed on any customer-facing artifact, "
        "and NEVER substituted for a schema field.\n"
        "  • Any DOMAIN identifier (e.g. an ``invoice_number`` schema field) is "
        "a SEPARATE value living in the ``fields`` dict — that is the one that "
        "goes on documents / emails / external systems.\n"
        "  • When asked for 'the invoice number' (or any domain label), return "
        "the schema FIELD value, not card_number / card_id."
    )

    # ─── create_card ──────────────────────────────────────────────────────────
    @mcp.tool(
        name="create_card",
        description=(
            f"Create a new card on board '{meta.name}'. The ``fields`` dict must "
            "match the board's JSON Schema (call get_board_schema to introspect). "
            f"A monotonic card_number is allocated atomically (format '{namespace}-NNN').\n\n"
            "DUPLICATE PREVENTION: pass ``dedupe_on`` (list of field names) to make "
            "this idempotent — if a non-archived card already exists whose values on "
            "those fields all match, the existing card is returned with "
            "``already_existed: true``.\n\n"
            "Returns {card_id, card_number, card_url, state, already_existed}." + ID_NOTE
        ),
    )
    async def create_card(
        fields: dict[str, Any],
        initial_status: str | None = None,
        dedupe_on: list[str] | None = None,
    ) -> dict:
        try:
            return _shape(await client.create_card(fields, initial_status, dedupe_on))
        except KanbanApiError as e:
            return _error(e)

    # ─── update_card ──────────────────────────────────────────────────────────
    @mcp.tool(
        name="update_card",
        description=(
            f"Partial-update fields on a card in board '{meta.name}'. Only listed "
            "keys are written; each is validated against the schema's per-field "
            "constraint." + ID_NOTE
        ),
    )
    async def update_card(card_id: str, fields: dict[str, Any]) -> dict:
        try:
            return _shape(await client.update_card(card_id, fields))
        except KanbanApiError as e:
            return _error(e)

    # ─── change_status ────────────────────────────────────────────────────────
    @mcp.tool(
        name="change_status",
        description=(
            f"Transition a card on board '{meta.name}' to a new status. Valid "
            f"statuses: {statuses}. Transitions are validated against the board's "
            "FSM if one is defined."
        ),
    )
    async def change_status(card_id: str, status: str, reason: str | None = None) -> dict:
        try:
            return _shape(await client.change_status(card_id, status, reason))
        except KanbanApiError as e:
            return _error(e)

    # ─── add_comment ──────────────────────────────────────────────────────────
    @mcp.tool(
        name="add_comment",
        description=f"Append a comment to a card on board '{meta.name}'.",
    )
    async def add_comment(card_id: str, comment: str, author: str | None = None) -> dict:
        try:
            return _shape(await client.add_comment(card_id, comment, author))
        except KanbanApiError as e:
            return _error(e)

    # ─── archive_card ─────────────────────────────────────────────────────────
    @mcp.tool(
        name="archive_card",
        description=(
            f"Soft-archive a card on board '{meta.name}'. Hidden from default "
            "queries; events preserved. For permanent removal use delete_card."
        ),
    )
    async def archive_card(card_id: str, reason: str | None = None) -> dict:
        try:
            return _shape(await client.archive_card(card_id, reason))
        except KanbanApiError as e:
            return _error(e)

    # ─── delete_card ──────────────────────────────────────────────────────────
    @mcp.tool(
        name="delete_card",
        description=(
            f"Logically delete a card on board '{meta.name}' (appends a 'deleted' "
            "event; documents are NOT dropped). ``card_id`` accepts the uuid "
            f"card_id or the human card_number ('{namespace}-NNN'). Idempotent: "
            "deleting an already-deleted card returns its state with "
            "``already_deleted: true`` and appends no event." + ID_NOTE
        ),
    )
    async def delete_card(card_id: str, reason: str | None = None) -> dict:
        try:
            return _shape(await client.delete_card(card_id, reason))
        except KanbanApiError as e:
            return _error(e)

    # ─── reads ────────────────────────────────────────────────────────────────
    async def _all_states() -> tuple[list[CardState], dict[str, dict]]:
        raw = await client.list_cards_raw()
        by_id = {c["card_id"]: c for c in raw}
        states = [CardState.model_validate(c) for c in raw]
        return states, by_id

    @mcp.tool(
        name="list_cards",
        description=(
            f"List cards on board '{meta.name}', optionally filtered by status "
            "and/or field values. ``field_filters``: bare key for exact match, or "
            "suffixes `__contains`, `__icontains`, `__gte`, `__lte`, `__in`. "
            f"Statuses: {statuses}." + ID_NOTE
        ),
    )
    async def list_cards(
        status: str | None = None,
        field_filters: dict[str, Any] | None = None,
        include_archived: bool = False,
        include_deleted: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        if status is not None and status not in statuses:
            return [{"error": f"status {status!r} not in {statuses}"}]
        try:
            states, by_id = await _all_states()
        except KanbanApiError as e:
            return [_error(e)]
        matching = filter_cards(
            states,
            status=status,
            include_archived=include_archived,
            include_deleted=include_deleted,
            field_filters=field_filters,
            limit=limit,
            offset=offset,
        )
        return [by_id[s.card_id] for s in matching]

    @mcp.tool(
        name="get_card",
        description=(
            f"Fetch one card from board '{meta.name}'. Optionally include the full "
            "event history. ``card_id`` accepts a uuid card_id or a human "
            f"card_number ('{namespace}-NNN')." + ID_NOTE
        ),
    )
    async def get_card(card_id: str, include_history: bool = False) -> dict:
        try:
            data = await client.get_card(card_id, include_history)
        except KanbanApiError as e:
            return _error(e)
        out: dict[str, Any] = {"state": data["state"]}
        if include_history:
            out["events"] = data.get("events") or []
        return out

    @mcp.tool(
        name="find_cards",
        description=(
            f"Convenience search over board '{meta.name}'. Returns every "
            "non-archived card whose ``fields`` match ALL of the given ``match`` "
            "entries (same filter language as list_cards). Use BEFORE create_card "
            "to check for a logically-equivalent card." + ID_NOTE
        ),
    )
    async def find_cards(
        match: dict[str, Any],
        include_archived: bool = False,
        include_deleted: bool = False,
    ) -> list[dict]:
        try:
            states, by_id = await _all_states()
        except KanbanApiError as e:
            return [_error(e)]
        matching = filter_cards(
            states,
            include_archived=include_archived,
            include_deleted=include_deleted,
            field_filters=match,
            limit=10_000,
        )
        return [by_id[s.card_id] for s in matching]

    @mcp.tool(
        name="get_board_schema",
        description=(
            f"Return the board metadata for '{meta.name}': JSON Schema for fields, "
            "status list, transitions, preview field hints." + ID_NOTE
        ),
    )
    async def get_board_schema() -> dict:
        return schema_dict
