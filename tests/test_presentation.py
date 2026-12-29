"""Presentation is validated metadata, carried through CLI/repository/API without card changes."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel, ValidationError

from kanban_shared import BoardMeta, meta_to_doc, parse_meta
from kanban_cli.schema_cmd import _meta_from_module


class Source(BaseModel):
    title: str = ""
    labels: list[str] = []
    source_url: str = ""
    metadata: dict = {}


PRESENTATION = {
    "default_view": "labels",
    "views": [{"id": "board", "label": "Board"},
              {"id": "labels", "label": "Done by label", "columns": {"done": {"group_by": "labels"}}}],
    "fields": {"source_url": {"renderer": "x_post"}},
}


def meta(presentation=None):
    return BoardMeta(name="x", json_schema=Source.model_json_schema(), statuses=["inbox", "done"],
                     presentation=PRESENTATION if presentation is None else presentation)


def test_cli_loads_python_presentation_and_roundtrips():
    module = SimpleNamespace(KANBAN_PRESENTATION=PRESENTATION, KANBAN_STATUSES=["inbox", "done"])
    registered = _meta_from_module(module, Source, "x", Path("source.py"))
    restored = parse_meta(meta_to_doc(registered))
    assert restored.presentation.default_view == "labels"
    assert restored.presentation.views[1].columns["done"].group_by == "labels"
    assert restored.presentation.fields["source_url"].renderer == "x_post"


def test_legacy_metadata_keeps_plain_view():
    legacy = BoardMeta(name="invoice", json_schema={"type": "object"})
    assert legacy.presentation.views == [] and legacy.presentation.fields == {}


@pytest.mark.parametrize("change", [
    lambda p: p.update(default_view="missing"),
    lambda p: p["views"].append(p["views"][0]),
    lambda p: p["views"][1].update(columns={"missing": {"group_by": "labels"}}),
    lambda p: p["views"][1].update(columns={"done": {"group_by": "missing"}}),
    lambda p: p["views"][1].update(columns={"done": {"group_by": "metadata"}}),
    lambda p: p["views"][1].update(preview_fields=["missing"]),
    lambda p: p["fields"].update(labels={"renderer": "x_post"}),
    lambda p: p["fields"].update(source_url={"renderer": "arbitrary_html"}),
    lambda p: p["views"][0].update(layout="unimplemented-layout"),
])
def test_invalid_configuration_is_rejected(change):
    value = deepcopy(PRESENTATION)
    change(value)
    with pytest.raises(ValidationError):
        meta(value)


async def test_api_exposes_presentation_without_changing_events(http_kanban_factory):
    harness = await http_kanban_factory(meta())
    await harness.call("create_card", fields={"title": "One source", "labels": ["a:b", "a:c"]})
    before = await harness.repo.list_all_card_states()
    response = await harness.http.get("/api/boards/x/schema")
    assert response.status_code == 200
    assert response.json()["presentation"]["default_view"] == "labels"
    assert response.json()["presentation"]["fields"]["source_url"]["renderer"] == "x_post"
    assert await harness.repo.list_all_card_states() == before
