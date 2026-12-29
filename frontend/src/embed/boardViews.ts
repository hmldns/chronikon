import type { BoardViewConfig, CardView, ColumnViewConfig } from "../types";

export function sortViewCards(cards: CardView[], view: BoardViewConfig): CardView[] {
  const field = view.sort_by ?? "updated_at";
  const direction = view.sort_direction === "asc" ? 1 : -1;
  return [...cards].sort((a, b) =>
    direction * String(a[field] ?? "").localeCompare(String(b[field] ?? ""), undefined, { numeric: true })
    || a.card_id.localeCompare(b.card_id));
}

export interface CardGroup { key: string; label: string; cards: CardView[] }

/** Projection only: one card object may appear in several groups; no copies/writes. */
export function groupColumnCards(cards: CardView[], config: ColumnViewConfig): CardGroup[] {
  const groups = new Map<string, CardGroup>();
  for (const card of cards) {
    const value = card.fields?.[config.group_by ?? ""];
    const values = (Array.isArray(value) ? value : [value]).filter(v =>
      (typeof v === "string" && v.trim() !== "") || typeof v === "boolean" || (typeof v === "number" && Number.isFinite(v)));
    const keys = new Map(values.map(v => [JSON.stringify([typeof v, v]), String(v)]));
    if (!keys.size) keys.set("empty", config.empty_label ?? "Unlabeled");
    for (const [key, label] of keys) {
      if (!groups.has(key)) groups.set(key, { key, label, cards: [] });
      groups.get(key)!.cards.push(card);
    }
  }
  return [...groups.values()].sort((a, b) => {
    if (a.key === "empty" || b.key === "empty") return a.key === "empty" ? 1 : -1;
    return (config.group_order === "desc" ? -1 : 1) * a.label.localeCompare(b.label, undefined, { numeric: true });
  });
}
