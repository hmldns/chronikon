import type { BoardMeta, BoardPresentation, CardView } from "../types";

/**
 * Adapters mapping a *generic external* board schema + card list onto the
 * Kanban core's strict `BoardMeta` / `CardView` shapes (which are the
 * backend's OpenAPI types). An embedding host describes its
 * boards in its own vocabulary; these helpers translate that into what
 * {@link EmbeddedKanbanBoard} consumes, filling required-but-missing
 * fields with sane defaults so the host doesn't have to mirror every
 * backend-only field (`registered_at`, `json_schema`, `transitions`, …).
 */

/** Loose, host-friendly board description. Only `name`+`statuses` required. */
export interface ExternalBoardSchema {
  name: string;
  /** Column order, left → right. */
  statuses: string[];
  /** Card fields surfaced in the collapsed summary. Defaults to `[]`. */
  previewFields?: string[];
  /** Optional schema version (defaults to 1). */
  version?: number;
  /** Optional allowed transitions per status. Defaults to `{}`. */
  transitions?: Record<string, string[]>;
  /** Optional JSON Schema for the card type. Defaults to `{}`. */
  jsonSchema?: Record<string, unknown>;
  presentation?: BoardPresentation;
  numberPrefix?: string | null;
  numberPadding?: number;
}

/** Loose, host-friendly card. `id` + `status` required; rest optional. */
export interface ExternalCard {
  /** Maps to `card_id`. */
  id: string;
  status: string;
  /** Human-readable handle → `card_number`. */
  number?: string | null;
  /** Arbitrary field bag → `fields`. */
  fields?: Record<string, unknown>;
  /** Public link → `card_url`. Defaults to "". */
  url?: string;
  comments?: CardView["comments"];
  links?: CardView["links"];
  createdAt?: string;
  updatedAt?: string;
  archived?: boolean;
  archivedReason?: string | null;
}

/**
 * Map an {@link ExternalBoardSchema} onto Kanban's `BoardMeta`. Required
 * backend-only fields the host can't reasonably know are defaulted.
 */
export function toBoardMeta(schema: ExternalBoardSchema): BoardMeta {
  return {
    _doc_type: "meta",
    name: schema.name,
    version: schema.version ?? 1,
    json_schema: schema.jsonSchema ?? {},
    statuses: schema.statuses,
    transitions: schema.transitions ?? {},
    preview_fields: schema.previewFields ?? [],
    presentation: schema.presentation,
    number_prefix: schema.numberPrefix ?? null,
    number_padding: schema.numberPadding ?? 3,
    registered_from: null,
    registered_at: new Date(0).toISOString(),
  };
}

/** Map one {@link ExternalCard} onto Kanban's `CardView`. */
export function toCardView(card: ExternalCard): CardView {
  const now = new Date(0).toISOString();
  return {
    card_id: card.id,
    card_number: card.number ?? null,
    status: card.status,
    fields: card.fields ?? {},
    comments: card.comments ?? [],
    links: card.links ?? [],
    created_at: card.createdAt ?? now,
    updated_at: card.updatedAt ?? now,
    archived: card.archived ?? false,
    archived_reason: card.archivedReason ?? null,
    deleted: false,
    deleted_reason: null,
    deleted_at: null,
    card_url: card.url ?? "",
  };
}

/** Convenience: map a list of external cards to `CardView[]`. */
export function toCardViews(cards: ExternalCard[]): CardView[] {
  return cards.map(toCardView);
}

/**
 * Group a flat `CardView[]` into columns keyed by the schema's status
 * order — the bucketing {@link EmbeddedKanbanBoard} does internally,
 * exposed so hosts can pre-compute / inspect column contents. Statuses
 * absent from the schema are dropped (kept off the board, same as the app).
 */
export function groupCardsByStatus(
  schema: Pick<BoardMeta, "statuses">,
  cards: CardView[],
): Record<string, CardView[]> {
  const byStatus: Record<string, CardView[]> = {};
  for (const s of schema.statuses) byStatus[s] = [];
  for (const c of cards) {
    if (byStatus[c.status]) byStatus[c.status].push(c);
  }
  return byStatus;
}
