// Ergonomic aliases over the auto-generated OpenAPI types in ./api.ts.
//
// Backend is the canonical schema. Regenerate api.ts whenever any
// kanban_backend Pydantic response model changes:
//
//   (in chronikon repo root)
//   make gen-types
//
// or two steps manually:
//   uv run python tools/dump_openapi.py
//   cd frontend && npm run gen:types
//
// If a backend field changes and you don't regenerate, this file will
// keep compiling (TS only checks what's referenced), but actual usage in
// components/api/client.ts will start failing — fix by regenerating.

import type { components } from "./api";

export type BoardSummary = components["schemas"]["BoardSummary"];
export type BoardMeta = components["schemas"]["BoardSchemaResponse"];
export type BoardPresentation = components["schemas"]["BoardPresentation"];
export type BoardViewConfig = components["schemas"]["BoardView"];
export type ColumnViewConfig = components["schemas"]["ColumnView"];
export type FieldPresentation = components["schemas"]["FieldPresentation"];
// CardView = CardState + the dashboard-public card_url. The backend
// always wraps state in a CardView before responding (kanban_backend
// inlines CardState into CardView in the emitted OpenAPI, so there is
// no separate CardState alias here — frontend doesn't need one).
export type CardView = components["schemas"]["CardView"];
export type CardComment = components["schemas"]["CardComment"];
export type CardLink = components["schemas"]["CardLink"];
export type CardWithHistory = components["schemas"]["CardWithHistory"];

// Raw kanban events — the events endpoint returns a discriminated union
// that doesn't generate cleanly via openapi-typescript (Pydantic
// discriminator metadata is dropped in the OpenAPI emission). Kept
// handwritten; mirror src/kanban_shared/events.py.
export interface KanbanEvent {
  event_id: string;
  card_id: string;
  type:
    | "created"
    | "field_updated"
    | "status_changed"
    | "commented"
    | "linked"
    | "archived";
  actor: string | null;
  ts: string;
  fields?: Record<string, unknown>;
  initial_status?: string;
  from_status?: string;
  to_status?: string;
  reason?: string | null;
  comment?: string;
  author?: string | null;
  related_card_id?: string;
  relation?: string;
}
