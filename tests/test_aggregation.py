"""Unit tests for ``fold(events) -> CardState``. No Mongo. No I/O."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone

import pytest

from kanban_shared import (
    CardArchived,
    CardCommented,
    CardCreated,
    CardFieldUpdated,
    CardLinked,
    CardStatusChanged,
    fold,
)

T0 = datetime(2026, 6, 1, 12, 0, 0, tzinfo=timezone.utc)
def _t(seconds: int) -> datetime:
    return T0 + timedelta(seconds=seconds)


class TestFoldHappyPath:
    def test_single_created_event(self):
        ev = CardCreated(
            card_id="c1",
            fields={"client": "acme", "hours": 10},
            initial_status="todo",
            ts=T0,
        )
        s = fold([ev])
        assert s.card_id == "c1"
        assert s.status == "todo"
        assert s.fields == {"client": "acme", "hours": 10}
        assert s.created_at == T0
        assert s.updated_at == T0
        assert s.comments == []
        assert s.links == []
        assert s.archived is False

    def test_field_updates_merge_sparsely(self):
        events = [
            CardCreated(card_id="c1", fields={"a": 1, "b": 2}, ts=_t(0)),
            CardFieldUpdated(card_id="c1", fields={"b": 22, "c": 3}, ts=_t(60)),
            CardFieldUpdated(card_id="c1", fields={"d": 4}, ts=_t(120)),
        ]
        s = fold(events)
        assert s.fields == {"a": 1, "b": 22, "c": 3, "d": 4}
        assert s.updated_at == _t(120)

    def test_status_transitions(self):
        events = [
            CardCreated(card_id="c1", fields={}, initial_status="todo", ts=_t(0)),
            CardStatusChanged(
                card_id="c1", from_status="todo", to_status="in_progress", ts=_t(60)
            ),
            CardStatusChanged(
                card_id="c1",
                from_status="in_progress",
                to_status="done",
                reason="shipped",
                ts=_t(120),
            ),
        ]
        s = fold(events)
        assert s.status == "done"
        assert s.updated_at == _t(120)

    def test_comments_append_in_order(self):
        events = [
            CardCreated(card_id="c1", fields={}, ts=_t(0)),
            CardCommented(card_id="c1", comment="first", author="alice", ts=_t(60)),
            CardCommented(card_id="c1", comment="second", author="bob", ts=_t(120)),
        ]
        s = fold(events)
        assert [c.comment for c in s.comments] == ["first", "second"]
        assert [c.author for c in s.comments] == ["alice", "bob"]
        assert [c.ts for c in s.comments] == [_t(60), _t(120)]

    def test_links_append(self):
        events = [
            CardCreated(card_id="c1", fields={}, ts=_t(0)),
            CardLinked(
                card_id="c1", related_card_id="c2", relation="blocks", ts=_t(60)
            ),
            CardLinked(
                card_id="c1", related_card_id="c3", relation="parent", ts=_t(120)
            ),
        ]
        s = fold(events)
        assert len(s.links) == 2
        assert s.links[0].related_card_id == "c2"
        assert s.links[0].relation == "blocks"
        assert s.links[1].related_card_id == "c3"

    def test_archive(self):
        events = [
            CardCreated(card_id="c1", fields={}, ts=_t(0)),
            CardArchived(card_id="c1", reason="obsolete", ts=_t(60)),
        ]
        s = fold(events)
        assert s.archived is True
        assert s.archived_reason == "obsolete"


class TestFoldErrors:
    def test_empty_events_rejected(self):
        with pytest.raises(ValueError, match="at least one event"):
            fold([])

    def test_first_event_must_be_created(self):
        bad = CardFieldUpdated(card_id="c1", fields={"x": 1}, ts=T0)
        with pytest.raises(ValueError, match="first event must be CardCreated"):
            fold([bad])

    def test_cross_card_events_rejected(self):
        events = [
            CardCreated(card_id="c1", fields={}, ts=_t(0)),
            CardFieldUpdated(card_id="WRONG_CARD", fields={"x": 1}, ts=_t(60)),
        ]
        with pytest.raises(ValueError, match="doesn't match state.card_id"):
            fold(events)

    def test_double_created_rejected(self):
        events = [
            CardCreated(card_id="c1", fields={}, ts=_t(0)),
            CardCreated(card_id="c1", fields={}, ts=_t(60)),
        ]
        with pytest.raises(ValueError, match="second CardCreated"):
            fold(events)


class TestRoundTrip:
    """Realistic invoice card lifecycle that exercises every event type."""

    def test_invoice_card_full_lifecycle(self):
        events = [
            CardCreated(
                card_id="inv-1",
                fields={
                    "client": "acme",
                    "lane": "W",
                    "contractor": "taylor",
                    "month": "2026-04",
                    "hours": 120,
                },
                initial_status="todo",
                actor="billing-agent",
                ts=_t(0),
            ),
            CardStatusChanged(
                card_id="inv-1",
                from_status="todo",
                to_status="in_progress",
                actor="billing-agent",
                ts=_t(1),
            ),
            CardFieldUpdated(
                card_id="inv-1",
                fields={"invoice_number": "AC-2026-013"},
                actor="billing-agent",
                ts=_t(2),
            ),
            CardFieldUpdated(
                card_id="inv-1",
                fields={"doc_url": "https://docs.example.com/inv-1/edit"},
                actor="billing-agent",
                ts=_t(3),
            ),
            CardFieldUpdated(
                card_id="inv-1",
                fields={"draft_url": "https://mail.example.com/drafts/x"},
                actor="billing-agent",
                ts=_t(4),
            ),
            CardStatusChanged(
                card_id="inv-1",
                from_status="in_progress",
                to_status="awaiting_customer",
                actor="billing-agent",
                ts=_t(5),
            ),
            # …days later, customer replies with PO
            CardFieldUpdated(
                card_id="inv-1",
                fields={"po_number": "21498"},
                actor="cli",
                ts=_t(86400),
            ),
            CardStatusChanged(
                card_id="inv-1",
                from_status="awaiting_customer",
                to_status="done",
                actor="cli",
                ts=_t(86405),
            ),
        ]

        s = fold(events)
        assert s.card_id == "inv-1"
        assert s.status == "done"
        assert s.fields == {
            "client": "acme",
            "lane": "W",
            "contractor": "taylor",
            "month": "2026-04",
            "hours": 120,
            "invoice_number": "AC-2026-013",
            "doc_url": "https://docs.example.com/inv-1/edit",
            "draft_url": "https://mail.example.com/drafts/x",
            "po_number": "21498",
        }
        assert s.created_at == _t(0)
        assert s.updated_at == _t(86405)
        assert not s.archived
