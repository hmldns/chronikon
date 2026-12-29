# kanban-e2e — end-to-end Docker Compose stack

This self-contained stack verifies the full kanban flow end-to-end:

```
kanban MCP (HTTP client)  →  backend HTTP API  →  kanban_core.CommandService  →  Mongo
```

It combines the base `compose.yaml` (Mongo + backend + frontend), a one-shot
schema-init container, and an example MCP-enabled agent container wired over
HTTP (`KANBAN_API_BASE_URL` + `KANBAN_API_TOKEN`).

## 1. Automated end-to-end pytest (no credentials)

The fast, CI-friendly suite drives the **real MCP tools → HTTP API →
CommandService → Mongo** in-process and walks a card through an invoice
lifecycle (`todo → in_progress → sent → done`), plus wire-format parity,
bearer auth, idempotency, schema-init ordering, and standalone vs embedded
shared-Mongo hosting:

```bash
make test
uv run --extra test pytest tests/test_command_boundary.py -v
```

### Against a real MongoDB (unique collection per run, no drops)

The same lifecycle also runs against a real MongoDB using a unique collection
per run. It skips unless `KANBAN_MONGO_URL` is set:

```bash
KANBAN_MONGO_URL=mongodb://127.0.0.1:27017 \
  uv run --extra test pytest tests/test_command_boundary.py -m integration -v
```

## 2. Full-stack Docker Compose run

```bash
# from the chronikon repo root
docker compose -f e2e/compose.yaml up -d
# backend HTTP API on 127.0.0.1:8765 (bearer = $KANBAN_API_TOKEN, default e2e-token)
# dashboard UI on     127.0.0.1:4321
# agent dashboard on  127.0.0.1:9111
```

- `kanban-schema-init-e2e` registers `e2e/schemas/e2e_invoice.py` as board
  `e2e_invoice` before the agent starts.
- `e2e-agent` boots an example agent container (`nousresearch/hermes-agent`)
  with `kanban-mcp` wired over HTTP (`e2e/agent-config/config.yaml`). A live
  agentic run needs an LLM key — uncomment `ANTHROPIC_API_KEY` in
  `e2e/compose.yaml`. Without a key the container still boots and the MCP
  handshake succeeds; you can drive the HTTP API directly or run pytest.

Tear down:

```bash
docker compose -f e2e/compose.yaml down
```
