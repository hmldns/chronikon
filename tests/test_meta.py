"""Unit tests for BoardMeta + the meta_to_doc / parse_meta round-trip."""
from __future__ import annotations
import pytest
from pydantic import ValidationError

from kanban_shared import META_DOC_ID, BoardMeta, meta_to_doc, parse_meta


def _minimal_meta(**overrides) -> BoardMeta:
    base = dict(name="invoice", json_schema={"type": "object"})
    base.update(overrides)
    return BoardMeta(**base)


class TestBoardMeta:
    def test_defaults(self):
        m = _minimal_meta()
        assert m.name == "invoice"
        assert m.version == 1
        assert m.statuses == ["todo", "in_progress", "done", "archived"]
        assert m.initial_status == "todo"
        assert m.transitions == {}
        assert m.preview_fields == []

    def test_statuses_must_be_nonempty(self):
        with pytest.raises(ValidationError):
            _minimal_meta(statuses=[])

    def test_version_must_be_positive(self):
        with pytest.raises(ValidationError):
            _minimal_meta(version=0)

    def test_transition_allowed_without_fsm(self):
        m = _minimal_meta(statuses=["todo", "done"], transitions={})
        # Empty transitions = any transition between known statuses allowed
        assert m.is_transition_allowed("todo", "done") is True
        assert m.is_transition_allowed("done", "todo") is True
        # Unknown status always rejected
        assert m.is_transition_allowed("todo", "BOGUS") is False

    def test_transition_allowed_with_fsm(self):
        m = _minimal_meta(
            statuses=["todo", "active", "done"],
            transitions={"todo": ["active"], "active": ["done"], "done": []},
        )
        assert m.is_transition_allowed("todo", "active") is True
        assert m.is_transition_allowed("active", "done") is True
        assert m.is_transition_allowed("done", "todo") is False
        assert m.is_transition_allowed("todo", "done") is False  # skip not allowed


class TestSerialization:
    def test_meta_to_doc_includes_id_and_doc_type(self):
        m = _minimal_meta()
        doc = meta_to_doc(m)
        assert doc["_id"] == META_DOC_ID
        assert doc["_doc_type"] == "meta"
        assert doc["name"] == "invoice"
        assert doc["version"] == 1

    def test_round_trip(self):
        m = _minimal_meta(
            statuses=["a", "b", "c"],
            transitions={"a": ["b"], "b": ["c"], "c": []},
            preview_fields=["x", "y"],
            registered_from="/some/path/file.py",
        )
        doc = meta_to_doc(m)
        doc["_id"] = META_DOC_ID  # Mongo would set this
        m2 = parse_meta(doc)
        assert m2.name == m.name
        assert m2.statuses == m.statuses
        assert m2.transitions == m.transitions
        assert m2.preview_fields == m.preview_fields
        assert m2.registered_from == m.registered_from
