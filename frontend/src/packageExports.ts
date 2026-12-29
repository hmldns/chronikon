// ── Public package surface ───────────────────────────────────────────
//
// `chronikon-frontend` is consumed two ways:
//   1. As a standalone SPA (App.tsx + Router) — unaffected by this file.
//   2. As a SOURCE package an embedding host imports and
//      re-themes. Hosts import ONLY from here.
//
// This barrel is the contract. It exports the embeddable, Router-free
// board, its extension-slot types, the external-schema adapters, the
// injectable read-only API hook, and the public data types. Everything
// renders with the host's `k*` Tailwind tokens (see tailwind.config.ts),
// so the host re-themes by redefining those tokens — no component fork.

// ── Embeddable board ─────────────────────────────────────────────────
export { EmbeddedKanbanBoard } from "./embed/EmbeddedKanbanBoard";
export type { EmbeddedKanbanBoardProps } from "./embed/EmbeddedKanbanBoard";

// ── Extension slot contract ──────────────────────────────────────────
export type {
  KanbanExtensionSlots,
  CardExtensionContext,
  ColumnExtensionContext,
} from "./embed/KanbanExtensionSlots";

// ── External board-schema adapters ───────────────────────────────────
export {
  toBoardMeta,
  toCardView,
  toCardViews,
  groupCardsByStatus,
} from "./embed/boardSchemaAdapters";
export type {
  ExternalBoardSchema,
  ExternalCard,
} from "./embed/boardSchemaAdapters";

// ── Injectable read-only API client ──────────────────────────────────
export {
  useKanbanCommandClient,
  createKanbanCommandClient,
} from "./embed/useKanbanCommandClient";
export type {
  KanbanCommandClient,
  KanbanCommandClientOptions,
} from "./embed/useKanbanCommandClient";

// ── Public data types (re-exported from the generated OpenAPI aliases) ─
export type {
  BoardMeta,
  CardView,
  CardWithHistory,
  KanbanEvent,
  BoardSummary,
  CardComment,
  CardLink,
  BoardPresentation,
  BoardViewConfig,
  ColumnViewConfig,
  FieldPresentation,
} from "./types";
