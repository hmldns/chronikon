"""Declarative board views. Presentation never changes cards or workflow state."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ColumnView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    group_by: str | None = Field(default=None, description="Scalar or scalar-array card field. Each distinct array value gets the same card reference.")
    group_order: Literal["asc", "desc"] = "asc"
    empty_label: str = Field(default="Unlabeled", min_length=1, max_length=100)


class BoardView(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    label: str = Field(min_length=1, max_length=100)
    layout: Literal["kanban"] = "kanban"
    columns: dict[str, ColumnView] = Field(default_factory=dict)
    preview_fields: list[str] | None = None
    detail_fields: list[str] | None = None
    sort_by: Literal["updated_at", "created_at", "card_number"] = "updated_at"
    sort_direction: Literal["asc", "desc"] = "desc"


class FieldPresentation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    renderer: Literal["auto", "x_post"] = "auto"
    label: str | None = Field(default=None, max_length=100)
    theme: Literal["light", "dark"] = "dark"


class BoardPresentation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    views: list[BoardView] = Field(default_factory=list, max_length=20)
    default_view: str | None = None
    fields: dict[str, FieldPresentation] = Field(default_factory=dict)

    def validate_for_board(self, schema: dict, statuses: list[str]):
        properties = schema.get("properties", {})
        ids = [view.id for view in self.views]
        if len(ids) != len(set(ids)):
            raise ValueError("Presentation view IDs must be unique")
        if self.default_view is not None and self.default_view not in ids:
            raise ValueError("default_view must refer to a declared view")

        def branches(field):
            if field not in properties:
                raise ValueError(f"Presentation references unknown field: {field}")
            prop = properties[field]
            return [v for v in prop.get("anyOf", [prop]) if v.get("type") != "null"]

        scalar = {"string", "number", "integer", "boolean"}
        for field, config in self.fields.items():
            types = branches(field)
            if config.renderer == "x_post" and any(p.get("type") != "string" for p in types):
                raise ValueError("x_post requires a string URL or post-ID field")
        for view in self.views:
            for field in [*(view.preview_fields or []), *(view.detail_fields or [])]:
                branches(field)
            for status, column in view.columns.items():
                if status not in statuses:
                    raise ValueError(f"Presentation references unknown status: {status}")
                if column.group_by is not None:
                    for prop in branches(column.group_by):
                        if prop.get("type") not in scalar and not (
                            prop.get("type") == "array" and prop.get("items", {}).get("type") in scalar
                        ):
                            raise ValueError("group_by requires a scalar or scalar-array field")
