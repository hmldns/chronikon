"""Unit tests for the filter language used by list_cards."""
from __future__ import annotations
from datetime import datetime, timezone

import pytest

from kanban_shared import CardState
from kanban_mcp.filters import _split_key, card_matches, filter_cards


T0 = datetime(2026, 6, 1, tzinfo=timezone.utc)


def _state(card_id: str, status: str = "todo", archived: bool = False, **fields) -> CardState:
    return CardState(
        card_id=card_id,
        status=status,
        fields=fields,
        created_at=T0,
        updated_at=T0,
        archived=archived,
    )


class TestSplitKey:
    @pytest.mark.parametrize("k,expected", [
        ("client",            ("client", "eq")),
        ("month__contains",   ("month", "contains")),
        ("hours__gte",        ("hours", "gte")),
        ("hours__lte",        ("hours", "lte")),
        ("lane__in",          ("lane", "in")),
        ("client__icontains", ("client", "icontains")),
    ])
    def test_split(self, k, expected):
        assert _split_key(k) == expected


class TestCardMatches:
    def test_status_match(self):
        s = _state("c1", status="ready", client="acme")
        assert card_matches(s, status="ready") is True
        assert card_matches(s, status="done") is False

    def test_archived_hidden_by_default(self):
        s = _state("c1", status="done", archived=True)
        assert card_matches(s) is False
        assert card_matches(s, include_archived=True) is True

    def test_exact_field_match(self):
        s = _state("c1", client="acme", lane="W")
        assert card_matches(s, field_filters={"client": "acme"}) is True
        assert card_matches(s, field_filters={"client": "other"}) is False

    def test_contains(self):
        s = _state("c1", note="please reply")
        assert card_matches(s, field_filters={"note__contains": "reply"}) is True
        assert card_matches(s, field_filters={"note__contains": "REPLY"}) is False
        assert card_matches(s, field_filters={"note__icontains": "REPLY"}) is True

    def test_gte_lte(self):
        s = _state("c1", hours=100)
        assert card_matches(s, field_filters={"hours__gte": 50}) is True
        assert card_matches(s, field_filters={"hours__gte": 200}) is False
        assert card_matches(s, field_filters={"hours__lte": 200}) is True

    def test_in(self):
        s = _state("c1", lane="W")
        assert card_matches(s, field_filters={"lane__in": ["W", "E"]}) is True
        assert card_matches(s, field_filters={"lane__in": ["E", "P"]}) is False

    def test_missing_field_fails_relational_ops(self):
        s = _state("c1", client="acme")
        # No hours field at all → gte/lte against None falls through to False
        assert card_matches(s, field_filters={"hours__gte": 0}) is False


class TestFilterCards:
    def test_limit_and_offset(self):
        states = [_state(f"c{i}", x=i) for i in range(10)]
        first = filter_cards(states, limit=3)
        assert [s.card_id for s in first] == ["c0", "c1", "c2"]
        page2 = filter_cards(states, limit=3, offset=3)
        assert [s.card_id for s in page2] == ["c3", "c4", "c5"]

    def test_combined_filters(self):
        states = [
            _state("c1", status="ready", lane="W", hours=100),
            _state("c2", status="ready", lane="E", hours=200),
            _state("c3", status="done",  lane="W", hours=300),
        ]
        result = filter_cards(
            states,
            status="ready",
            field_filters={"lane": "W"},
        )
        assert [s.card_id for s in result] == ["c1"]
