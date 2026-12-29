"""Example schema: invoice tracking card.

Registered via:
    kanban schema register examples/invoice.py --collection invoice
"""
from __future__ import annotations
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class InvoiceCardSchema(BaseModel):
    """One invoice's lifecycle, from "request received" to "PO recorded"."""

    # ─── Required at creation time ──────────────────────────────────────
    client: Annotated[str, Field(min_length=1, description="Slug for the client (e.g. 'acme').")]
    lane: Annotated[Literal["W", "E", "P"], Field(description="Service lane: W=Web, E=Embedded, P=AI Platform.")]
    contractor: Annotated[str, Field(min_length=1, description="Slug for the contractor.")]
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$", description="Billing month, YYYY-MM.")]
    hours: Annotated[int, Field(ge=0, description="Hours billed.")]

    # ─── Filled by the agent during processing ──────────────────────────
    issue_date: Annotated[
        str | None,
        Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$",
              description="Invoice issue date (YYYY-MM-DD). Defaults to today at render time."),
    ]
    invoice_number: Annotated[
        str | None,
        Field(default=None, pattern=r"^[A-Z]{2}-\d{4}-\d{3}$",
              description="Full invoice number with client + year prefix, e.g. AC-2026-013."),
    ]
    doc_id: str | None = None
    doc_url: str | None = None
    draft_id: str | None = None
    draft_url: str | None = None

    # ─── Filled later (customer reply) ──────────────────────────────────
    po_number: str | None = None
    po_recorded_at: Annotated[
        str | None,
        Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$",
              description="Date the agent recorded the customer-provided PO."),
    ]


# Status lanes — match the invoice lifecycle moments.
KANBAN_STATUSES = (
    "todo",
    "in_progress",
    "awaiting_customer",
    "done",
    "archived",
)

KANBAN_TRANSITIONS = {
    "todo":              ("in_progress", "archived"),
    "in_progress":       ("awaiting_customer", "done", "archived"),
    "awaiting_customer": ("in_progress", "done", "archived"),
    "done":              ("archived",),
    "archived":          (),
}

KANBAN_PREVIEW_FIELDS = (
    "invoice_number",
    "client",
    "lane",
    "contractor",
    "month",
)
