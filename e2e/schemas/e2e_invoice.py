"""E2E test board schema — an invoice-shaped board (todo -> in_progress -> sent -> done)
used to exercise the kanban command boundary end-to-end via the HTTP MCP.

Registered into Mongo by the kanban-schema-init-e2e service:

    kanban schema register e2e/schemas/e2e_invoice.py --collection e2e_invoice
"""
from __future__ import annotations
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class E2EInvoiceCard(BaseModel):
    client: Annotated[str, Field(min_length=1, description="Client slug.")]
    lane: Literal["W", "E", "A"]
    contractor: Annotated[str, Field(min_length=1)]
    month: Annotated[str, Field(pattern=r"^\d{4}-\d{2}$", description="YYYY-MM.")]
    hours: Annotated[int, Field(ge=0)]
    invoice_number: Annotated[
        str | None,
        Field(default=None, pattern=r"^[A-Z]{2}-\d{4}-\d{3}$",
              description="Customer-facing invoice number, e.g. AC-2026-013."),
    ]
    po_number: Annotated[str | None, Field(default=None)]


KANBAN_STATUSES = ("todo", "in_progress", "sent", "done", "archived")
KANBAN_TRANSITIONS = {
    "todo": ("in_progress", "archived"),
    "in_progress": ("sent", "done", "archived"),
    "sent": ("in_progress", "done", "archived"),
    "done": ("archived",),
    "archived": (),
}
KANBAN_PREVIEW_FIELDS = ("invoice_number", "client", "lane", "contractor")
