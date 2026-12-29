import type { ReactNode } from "react";
import type { CardView } from "../types";

/**
 * Extension slots — the contract an embedding host uses to
 * inject its own UI into the embedded Kanban board WITHOUT forking the
 * core leaf components. Every slot is optional and defaults to a no-op,
 * so the standalone app (which passes none) renders exactly as before.
 *
 * Slots are render functions, not elements: the board calls them with a
 * {@link CardExtensionContext} (or {@link ColumnExtensionContext}) so the
 * host can render per-card / per-column content — project links, session
 * badges, unresolved-comment counts, etc.
 */

/** What a host receives when rendering anything scoped to a single card. */
export interface CardExtensionContext {
  /** The full card the slot is being rendered for. */
  card: CardView;
  /** The board this card belongs to (the embedded board's `boardName`). */
  boardName: string;
  /**
   * The card's `fields` dict, defaulted to `{}` (the OpenAPI schema marks
   * `fields` optional). Convenience mirror of `card.fields` so hosts don't
   * re-default it.
   */
  fields: Record<string, unknown>;
}

/** What a host receives when rendering anything scoped to a status column. */
export interface ColumnExtensionContext {
  /** The status / column name (raw, e.g. `"in_progress"`). */
  status: string;
  /** The board this column belongs to. */
  boardName: string;
  /** The cards currently sitting in this column. */
  cards: CardView[];
}

/**
 * The full slot surface. All optional. A host fills in only the slots it
 * needs; unfilled slots render nothing.
 */
export interface KanbanExtensionSlots {
  /**
   * Small inline badges shown on a card summary (e.g. a session indicator
   * or an unresolved-count chip). Rendered in the card summary header row.
   */
  cardBadges?: (ctx: CardExtensionContext) => ReactNode;
  /**
   * Extra content rendered at the top of a card summary, above the title
   * row. Use for host banners / cross-domain context.
   */
  cardHeader?: (ctx: CardExtensionContext) => ReactNode;
  /**
   * Extra content rendered at the bottom of a card summary, below the
   * preview fields. Use for host links / actions.
   */
  cardFooter?: (ctx: CardExtensionContext) => ReactNode;
  /**
   * Extra content rendered in a status column's header, after the count.
   * Use for per-column host controls / counters.
   */
  columnHeader?: (ctx: ColumnExtensionContext) => ReactNode;
}
