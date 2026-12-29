import type {
  BoardMeta,
  BoardSummary,
  CardView,
  CardWithHistory,
  KanbanEvent,
} from "../types";

// Dev mode: Vite proxies /api → backend (relative URL works).
// Prod mode: `vite preview` doesn't proxy, so we need an absolute URL.
// VITE_BACKEND_URL is baked in at build time via the compose build arg;
// empty string falls back to relative ("/api"), which is fine in dev.
const BASE = (import.meta.env.VITE_BACKEND_URL ?? "") + "/api";

async function fetchJSON<T>(path: string): Promise<T> {
  const r = await fetch(BASE + path);
  if (!r.ok) {
    throw new Error(`${r.status} ${r.statusText} on ${path}`);
  }
  return r.json() as Promise<T>;
}

export const api = {
  listBoards: () => fetchJSON<BoardSummary[]>("/boards"),
  boardSchema: (name: string) => fetchJSON<BoardMeta>(`/boards/${name}/schema`),
  listCards: async (name: string, status?: string) => {
    const cards = new Map<string, CardView>();
    for (let offset = 0; ; offset += 1000) {
      const query = new URLSearchParams({ limit: "1000", offset: String(offset) });
      if (status) query.set("status", status);
      const page = await fetchJSON<CardView[]>(`/boards/${encodeURIComponent(name)}/cards?${query}`);
      for (const card of page) cards.set(card.card_id, card);
      if (page.length < 1000) return [...cards.values()];
    }
  },
  // ``cardHandle`` accepts either a card_id (uuid) or a card_number
  // (human-readable, e.g. "INVOICE-042"). Backend resolves both.
  getCard: (name: string, cardHandle: string, includeHistory = true) =>
    fetchJSON<CardWithHistory>(
      `/boards/${name}/cards/${encodeURIComponent(cardHandle)}?include_history=${includeHistory}`,
    ),
  cardEvents: (name: string, cardId: string) =>
    fetchJSON<KanbanEvent[]>(
      `/boards/${name}/events?card_id=${encodeURIComponent(cardId)}`,
    ),
};

// SWR fetcher — same shape across all queries.
export const swrFetcher = (path: string) => fetchJSON<unknown>(path);
