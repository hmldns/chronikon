# `tools/` — build-time helper scripts

## `dump_openapi.py`

Imports the FastAPI app, dumps `app.openapi()` to disk. The frontend's
`openapi-typescript` step reads it. Means TS codegen doesn't need a
running backend.

```bash
uv run python tools/dump_openapi.py
# default → frontend/src/types/openapi.json

uv run python tools/dump_openapi.py /tmp/openapi.json
# explicit path
```

Wrapped by `make gen-types` (which also runs the npm codegen).

## When to add what

Scripts here are for codegen, snapshotting, schema dumps — things you run
to produce committed artifacts. Anything that's a runtime concern
(CLI, server, etc.) goes under `src/`.
