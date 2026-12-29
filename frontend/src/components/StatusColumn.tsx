import type { CardView, ColumnViewConfig } from "../types";
import { groupColumnCards } from "../embed/boardViews";
import type { KanbanExtensionSlots } from "../embed/KanbanExtensionSlots";
import { CardSummary } from "./CardSummary";

interface Props {
  status: string;
  cards: CardView[];
  previewFields: string[];
  selectedCardId: string | null;
  onSelect: (id: string) => void;
  // Host-injected, optional. Forwarded to each CardSummary and used for
  // the columnHeader slot. Omitted by the standalone app (no-op).
  slots?: KanbanExtensionSlots;
  boardName?: string;
  config?: ColumnViewConfig;
  isCollapsed?: (key: string) => boolean;
  onToggleGroup?: (key: string) => void;
}

export function StatusColumn({
  status,
  cards,
  previewFields,
  selectedCardId,
  onSelect,
  slots,
  boardName = "",
  config,
  isCollapsed,
  onToggleGroup,
}: Props) {
  const renderCard = (c: CardView) => {
    const handle = c.card_number ?? c.card_id;
    return <CardSummary key={c.card_id} card={c} previewFields={previewFields}
      active={handle === selectedCardId || c.card_id === selectedCardId}
      onClick={() => onSelect(handle)} slots={slots} boardName={boardName} />;
  };
  const groups = config?.group_by ? groupColumnCards(cards, config) : null;
  return (
    <div className="w-72 shrink-0 flex flex-col h-full" data-status={status}>
      <div className="px-2 py-2 flex items-baseline justify-between border-b border-kborder">
        <h3 className="font-medium text-sm uppercase tracking-wide">
          {status.replace(/_/g, " ")}
        </h3>
        {/* columnHeader slot sits left of the count, in a shared wrapper —
            but ONLY when a host supplies it, so the standalone markup
            stays byte-identical (bare count span). */}
        {slots?.columnHeader ? (
          <div className="flex items-baseline gap-2">
            {slots.columnHeader({ status, boardName, cards })}
            <span className="text-xs text-kmutedfg">{cards.length}</span>
          </div>
        ) : (
          <span className="text-xs text-kmutedfg">{cards.length}</span>
        )}
      </div>
      {groups && <p className="px-2 pt-2 text-[11px] text-kmutedfg">By {config?.group_by} · {groups.length} groups · cards can appear in several</p>}
      <div className="flex-1 overflow-y-auto p-2 flex flex-col gap-2">
        {cards.length === 0 && (
          <p className="text-xs text-kmutedfg italic px-1 py-2">
            — no cards —
          </p>
        )}
        {groups ? groups.map(group => (
          <section key={group.key} aria-label={group.label} className="min-w-0">
            <button type="button" aria-expanded={!isCollapsed?.(group.key)}
              onClick={() => onToggleGroup?.(group.key)}
              className="sticky top-0 z-10 w-full flex items-start gap-2 py-2 px-1 text-xs bg-kbg border-b border-kborder text-left">
              <span aria-hidden="true">{isCollapsed?.(group.key) ? "▸" : "▾"}</span>
              <span className="font-mono min-w-0 break-words flex-1">{group.label}</span>
              <span className="text-kmutedfg">{group.cards.length}</span>
            </button>
            {!isCollapsed?.(group.key) && <div className="flex flex-col gap-2 py-2">{group.cards.map(renderCard)}</div>}
          </section>
        )) : cards.map(renderCard)}
      </div>
    </div>
  );
}
