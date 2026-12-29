# `kanban_core` — application command & query services

Transport-agnostic application layer sitting above `kanban_shared` storage
protocols and below FastAPI (`kanban_backend`), the Python SDK (`chronikon`),
CLI (`kanban_cli`), and MCP (`kanban_mcp`).

## Files

| file | role |
|---|---|
| `commands.py` | `CommandService` (create, update, change_status, add_comment, link_card, archive_card, delete_card, `import_card_events`) + `CommandError` hierarchy (`FieldValidationError`, `UnknownFieldError`, `InvalidStatusError`, `TransitionNotAllowedError`, `CardNotFoundError`, `PermissionDeniedError`). |
| `queries.py` | `QueryService` (board discovery with access filtering, schema, list/filter/search cards, find cards, get card by UUID or display number, list raw events). |
| `schemas.py` | `CardResult` canonical write DTO. |

## Invariants

- Both `CommandService` and `QueryService` accept storage protocols
  (`AsyncBoardRepository` / `AsyncBoardStore`), working identically on SQLite
  and MongoDB.
- Every write runs inside `async with repo.write_transaction():` so SQLite
  `dedupe_on` + counter allocation + event append execute atomically.
- Handle resolution accepts both UUID `card_id` and display `card_number`
  (including custom unpadded prefixes such as `I-7`).
- Never import FastAPI, HTTP, MCP, pymongo, or sqlite3 here.
