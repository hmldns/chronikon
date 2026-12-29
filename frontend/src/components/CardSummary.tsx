import { cn } from "../lib/cn";
import type { CardView } from "../types";
import type { KanbanExtensionSlots } from "../embed/KanbanExtensionSlots";
import { FitText } from "./FitText";

interface Props {
  card: CardView;
  previewFields: string[];
  active: boolean;
  onClick: () => void;
  // Host-injected, optional. When the board is embedded these let the
  // host decorate the card; the standalone app omits them (no-op).
  slots?: KanbanExtensionSlots;
  boardName?: string;
}

export function CardSummary({
  card,
  previewFields,
  active,
  onClick,
  slots,
  boardName = "",
}: Props) {
  // The OpenAPI schema marks `fields` as optional (Pydantic default_factory).
  // Defaulting here keeps the JSX clean.
  const fields = card.fields ?? {};
  // Per-card extension context, built once and shared by every card slot.
  const ext = { card, boardName, fields };
  // Title slot: the first preview field that actually has a value, else the
  // schema's first preview field. Pinning the slot (rather than "first non-empty")
  // keeps `rest` a CONSTANT length across cards, so every card reserves the same
  // field rows — a card missing a value shows a placeholder, not a shorter card.
  const hasValue = (v: unknown) => v !== undefined && v !== null && v !== "";
  const titleField =
    previewFields.find((f) => hasValue(fields[f])) ?? previewFields[0];
  const title = hasValue(fields[titleField])
    ? String(fields[titleField])
    : card.card_number ?? card.card_id.slice(0, 8);
  const rest = previewFields.filter((f) => f !== titleField);

  return (
    <button
      onClick={onClick}
      className={cn(
        "w-full text-left rounded-md border border-kborder bg-kmuted/50 p-2.5",
        "hover:bg-kaccent transition",
        active && "ring-1 ring-kfg/40",
      )}
    >
      {slots?.cardHeader?.(ext)}
      {/* Top row: card number (left) + host badges (right), both small + muted,
          so the title below gets the full card width — a long card_number no
          longer squeezes it to "Wh…". */}
      {(card.card_number || slots?.cardBadges) && (
        <div className="flex items-center justify-between gap-2 mb-1 min-w-0">
          {card.card_number ? (
            <span className="font-mono text-[10px] uppercase tracking-wide text-kmutedfg truncate">
              {card.card_number}
            </span>
          ) : (
            <span aria-hidden />
          )}
          {slots?.cardBadges ? (
            <div className="flex items-center gap-1 shrink-0">
              {slots.cardBadges(ext)}
            </div>
          ) : null}
        </div>
      )}
      {/* Title — fixed 2-line box; long titles auto-compress to fit instead of
          adding height, so every card's title block is the same size. */}
      <FitText className="font-medium text-kfg" title={title}>
        {title}
      </FitText>
      {/* Preview fields — one fixed row PER schema field (minus the title slot),
          so a missing value reserves its row (placeholder) rather than collapsing.
          This is what keeps cards equal-height down a column. */}
      {rest.length > 0 && (
        <dl className="mt-1 grid grid-cols-2 gap-x-2 gap-y-0.5 text-xs text-kmutedfg">
          {rest.map((f) => {
            const v = fields[f];
            const empty = !hasValue(v);
            return (
              <div key={f} className="contents">
                <dt className="opacity-60 truncate">{f}:</dt>
                <dd className={cn("truncate", empty && "opacity-30")}>
                  {empty ? "—" : String(v)}
                </dd>
              </div>
            );
          })}
        </dl>
      )}
      {/* Footer slot — when a host decorates cards with a footer (e.g. CS's
          Article/Timeline links) reserve its height on EVERY card so link-less
          cards stay the same height as linked ones. No slot ⇒ no reservation. */}
      {slots?.cardFooter && (
        <div className="min-h-[1.5rem]">{slots.cardFooter(ext)}</div>
      )}
    </button>
  );
}
