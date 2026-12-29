"""Public-URL helpers for external links to cards.

The dashboard URL is configurable via ``KANBAN_PUBLIC_URL`` (default
``http://localhost:4321``). Both the MCP server and the FastAPI backend
use these helpers when serializing card data, so any caller (an agent
emitting a card_url into an email, the dashboard linking to a card,
the CLI showing a quick URL) sees the same scheme.
"""
from __future__ import annotations
import os


def get_public_url() -> str:
    """Base URL the dashboard is reachable on (env-driven)."""
    return os.environ.get("KANBAN_PUBLIC_URL", "http://localhost:4321").rstrip("/")


def card_url(collection: str, card_number: str | None, card_id: str) -> str:
    """Build the public link to a single card. Prefers ``card_number`` (human
    readable, stable); falls back to ``card_id`` if no number was allocated
    (e.g. legacy events from before the counter existed).
    """
    base = get_public_url()
    handle = card_number if card_number else card_id
    return f"{base}/board/{collection}/card/{handle}"
