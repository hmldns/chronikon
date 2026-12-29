# `examples/` — reference board schemas

Each `.py` file is a board schema you can register via the CLI:

```bash
kanban schema register examples/invoice.py --collection invoice
```

## Schema authoring convention

A schema file has **two** things:

1. **One** `pydantic.BaseModel` subclass. The CLI auto-detects it.
   - Field types and `pydantic.Field` constraints become the JSON Schema stored
     in the board's `_meta` document.
   - `Annotated[..., Field(pattern=..., ge=..., description=...)]` is the
     idiomatic form; constraints flow through into command validation and
     `get_board_schema` introspection.

2. **Optional `KANBAN_*` module-level constants**:
   - `KANBAN_STATUSES: tuple[str, ...]` — column order in the dashboard.
   - `KANBAN_TRANSITIONS: dict[str, tuple[str, ...]]` — FSM; empty means all
     transitions between known statuses are allowed.
   - `KANBAN_PREVIEW_FIELDS: tuple[str, ...]` — fields shown on the collapsed
     card in the dashboard.
   - `KANBAN_PRESENTATION: dict` — optional named views, per-column grouping,
     sorting, view-specific visible fields, and property renderers (validated
     against the schema on `schema register` / `schema diff`).

If any constant is absent, the CLI uses sensible defaults
(`["todo", "in_progress", "done", "archived"]`, all transitions allowed, all
fields shown, flat default view).

## Defaults vs required

- Mark fields populated later in the workflow as
  `Annotated[str | None, Field(default=None, ...)]`. They are optional at
  create time and validated when later updated.
- Required-at-create fields omit a default.

## Where schemas live in real projects

`examples/invoice.py` is a self-contained reference schema for quick starts and
tests. When consuming `chronikon` from another repository, keep your
domain board schemas in that consumer repository (versioned alongside your
agent prompts/skills or host app) and register them from there:

```bash
kanban schema register /path/to/your-project/schemas/my_board.py --collection my_board
```

The CLI records the registered source path on `_meta.registered_from`.
