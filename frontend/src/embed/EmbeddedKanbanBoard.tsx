import { useMemo } from "react";
import type { BoardMeta, CardView, CardWithHistory } from "../types";
import { StatusColumn } from "../components/StatusColumn";
import { CardDetail } from "../components/CardDetail";
import { groupCardsByStatus } from "./boardSchemaAdapters";
import type { KanbanExtensionSlots } from "./KanbanExtensionSlots";
import { sortViewCards } from "./boardViews";
import { useBoardView } from "./useBoardView";

export interface EmbeddedKanbanBoardProps {
  /** Isolate local view preferences when a host embeds multiple backend instances. */
  preferenceNamespace?: string;
  /** Board identifier — used for the detail fetch + slot context. */
  boardName: string;
  /** Board metadata (status order, preview fields). */
  schema: BoardMeta;
  /** Cards to render, flat. Bucketed into columns by `schema.statuses`. */
  cards: CardView[];
  /**
   * Currently-selected card handle (card_id uuid or card_number), or null.
   * Selection is fully controlled by the host — this board renders the
   * detail pane for it but never owns the state.
   */
  selectedCardId?: string | null;
  /** Called with a card's handle when the user clicks a card summary. */
  onCardSelect?: (id: string) => void;
  /** Called when the user dismisses details (Esc / narrow-screen backdrop / ×). */
  onCardClear?: () => void;
  /** Host UI injected into card/column slots. Optional. */
  extensionSlots?: KanbanExtensionSlots;
  /**
   * Called when the host should navigate to a related entity (e.g. a
   * linked card / project / session surfaced via a slot). The board never
   * navigates on its own — it hands the target back to the host.
   */
  onCardNavigate?: (target: { type: string; id: string }) => void;
  /**
   * Injectable read-only detail loader passed to the detail pane. Defaults (via
   * CardDetail) to the standalone backend client; a host in fixture mode passes
   * one that resolves from local data — so embedding needs no Kanban backend.
   */
  getCard?: (
    boardName: string,
    cardHandle: string,
    includeHistory?: boolean,
  ) => Promise<CardWithHistory>;
}

/**
 * Props-driven, Router-free Kanban board for embedding in a host app.
 * It reuses the standalone app's leaf components
 * verbatim — {@link StatusColumn} (→ CardSummary) and {@link CardDetail} —
 * but takes data + selection via props/callbacks instead of `useParams` /
 * `useNavigate` / SWR. Theme follows whatever `k*` token values the host's
 * Tailwind preset defines.
 *
 * Read-only in this slice: card selection + detail viewing, no mutations.
 *
 * The standalone app keeps using `components/BoardView.tsx`; this is an
 * additive parallel entry point and does not touch it.
 */
export function EmbeddedKanbanBoard({
  boardName,
  schema,
  cards,
  selectedCardId = null,
  onCardSelect,
  onCardClear,
  extensionSlots,
  getCard,
  preferenceNamespace = "default",
}: EmbeddedKanbanBoardProps) {
  const preferences = useBoardView(preferenceNamespace, boardName, schema.presentation);
  const view = preferences.view;
  // Bucket cards into columns following the schema's status order. Memoized
  // so columns don't re-bucket on unrelated re-renders.
  const cardsByStatus = useMemo(
    () => groupCardsByStatus(schema, sortViewCards(cards, view)),
    [schema, cards, view],
  );

  const handleSelect = (handle: string) => onCardSelect?.(handle);
  const handleClear = () => onCardClear?.();

  return (
    <div className="flex-1 flex min-h-0 min-w-0 overflow-hidden">
      <div className="flex-1 flex flex-col min-w-0">
        <header className="shrink-0 px-4 py-3 border-b border-kborder flex flex-wrap items-center gap-3">
          <h1 className="font-semibold">{schema.name}</h1>
          <span className="text-xs text-kmutedfg">
            v{schema.version} · {cards.length} cards
          </span>
          {preferences.views.length > 1 && (
            <div className="ml-auto flex flex-wrap items-center gap-2 text-xs">
              <label className="flex items-center gap-2">
                <span className="text-kmutedfg">View</span>
                <select aria-label="Board view" value={view.id} onChange={e => preferences.choose(e.target.value)}
                  className="rounded border border-kborder bg-kmuted text-kfg px-2 py-1.5">
                  {preferences.views.map(v => <option key={v.id} value={v.id}>{v.label}</option>)}
                </select>
              </label>
              <button type="button" onClick={preferences.reset} className="text-kmutedfg hover:text-kfg underline underline-offset-2">
                Use board default
              </button>
            </div>
          )}
        </header>

        <div className="flex-1 flex overflow-x-auto p-3 gap-3 min-h-0">
          {schema.statuses.map((status) => (
            <StatusColumn
              key={status}
              status={status}
              cards={cardsByStatus[status] || []}
              previewFields={view.preview_fields ?? schema.preview_fields}
              config={view.columns?.[status]}
              isCollapsed={group => preferences.collapsed(status, group)}
              onToggleGroup={group => preferences.toggle(status, group)}
              selectedCardId={selectedCardId}
              onSelect={handleSelect}
              slots={extensionSlots}
              boardName={boardName}
            />
          ))}
        </div>
      </div>

      {selectedCardId && (
        <CardDetail
          boardName={boardName}
          cardHandle={selectedCardId}
          onClose={handleClear}
          getCard={getCard}
          fieldPresentation={schema.presentation?.fields}
          detailFields={view.detail_fields}
        />
      )}
    </div>
  );
}
