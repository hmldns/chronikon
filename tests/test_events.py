"""Tests for event serialization round-trips."""
from __future__ import annotations
from datetime import datetime, timezone

import pytest

from kanban_shared import (
    CardCommented,
    CardCreated,
    CardFieldUpdated,
    CardStatusChanged,
    event_to_doc,
    parse_event,
)


def test_created_round_trip():
    ev = CardCreated(
        card_id="c1",
        fields={"client": "acme", "hours": 10},
        initial_status="todo",
        actor="cli",
        ts=datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc),
    )
    doc = event_to_doc(ev)
    # _doc_type alias should be present
    assert doc["_doc_type"] == "event"
    assert doc["type"] == "created"
    assert doc["fields"]["client"] == "acme"

    # round-trip
    ev2 = parse_event(doc)
    assert ev2 == ev


def test_field_updated_round_trip():
    ev = CardFieldUpdated(
        card_id="c1", fields={"po_number": "21498"}, actor="cli",
        ts=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    ev2 = parse_event(event_to_doc(ev))
    assert ev2.type == "field_updated"
    assert ev2.fields == {"po_number": "21498"}


def test_status_changed_round_trip():
    ev = CardStatusChanged(
        card_id="c1",
        from_status="todo",
        to_status="in_progress",
        reason="picked up",
        ts=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    ev2 = parse_event(event_to_doc(ev))
    assert ev2.to_status == "in_progress"
    assert ev2.reason == "picked up"


def test_commented_round_trip():
    ev = CardCommented(
        card_id="c1", comment="hello", author="alice",
        ts=datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    ev2 = parse_event(event_to_doc(ev))
    assert ev2.comment == "hello"
    assert ev2.author == "alice"


def test_event_with_mongo_id_strips_cleanly():
    """parse_event should ignore the ``_id`` Mongo adds."""
    ev = CardFieldUpdated(
        card_id="c1", fields={"x": 1}, ts=datetime(2026, 6, 1, tzinfo=timezone.utc)
    )
    doc = event_to_doc(ev)
    doc["_id"] = "some-mongo-objectid"
    ev2 = parse_event(doc)
    assert ev2 == ev


def test_unknown_type_rejected():
    with pytest.raises(ValueError, match="unknown event type"):
        parse_event({"type": "wat", "card_id": "c1", "event_id": "x"})
