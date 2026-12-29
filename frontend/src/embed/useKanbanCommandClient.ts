import { useMemo } from "react";
import type {
  BoardMeta,
  CardView,
  CardWithHistory,
} from "../types";

/**
 * Injectable, READ-ONLY Kanban API client for embedded use.
 *
 * The standalone app talks to the backend via `src/api/client.ts` with a
 * hardcoded `/api` base. When the board is embedded in a host, the host
 * may serve the Kanban API under a different prefix, or want to route the
 * request through its own authenticated `fetch`. This hook makes both
 * injectable while defaulting to the exact same behavior as the app
 * client (relative `/api`, global `fetch`).
 *
 * No mutations in this slice — read paths only (`boardSchema`,
 * `listCards`, `getCard`).
 */

/** Minimal fetch signature the hook depends on. */
type FetchLike = (
  input: string,
  init?: RequestInit,
) => Promise<Response>;

export interface KanbanCommandClientOptions {
  /**
   * Base URL the Kanban API is mounted at. Defaults to the same value the
   * standalone client uses: `VITE_BACKEND_URL` (build-time) + `/api`,
   * falling back to relative `/api`. A host can pass e.g.
   * `"/integrations/kanban/api"`.
   */
  baseUrl?: string;
  /**
   * Custom fetch implementation (e.g. one that injects auth headers).
   * Defaults to the global `fetch`.
   */
  fetch?: FetchLike;
}

export interface KanbanCommandClient {
  /** GET `/boards/{name}/schema` → board metadata. */
  boardSchema: (name: string) => Promise<BoardMeta>;
  /** GET `/boards/{name}/cards[?status=…]` → cards. */
  listCards: (name: string, status?: string) => Promise<CardView[]>;
  /**
   * GET `/boards/{name}/cards/{handle}?include_history=…`. `handle` is a
   * card_id (uuid) or card_number ("INVOICE-042"); backend resolves both.
   */
  getCard: (
    name: string,
    cardHandle: string,
    includeHistory?: boolean,
  ) => Promise<CardWithHistory>;
}

// Mirrors `api/client.ts`: VITE_BACKEND_URL (baked in for prod; empty in
// dev where Vite proxies /api) + "/api".
function defaultBaseUrl(): string {
  return (import.meta.env.VITE_BACKEND_URL ?? "") + "/api";
}

/**
 * Build a command client without React (for non-component callers / SWR
 * fetchers). {@link useKanbanCommandClient} wraps this with `useMemo`.
 */
export function createKanbanCommandClient(
  options: KanbanCommandClientOptions = {},
): KanbanCommandClient {
  const base = options.baseUrl ?? defaultBaseUrl();
  const doFetch: FetchLike = options.fetch ?? ((i, init) => fetch(i, init));

  async function fetchJSON<T>(path: string): Promise<T> {
    const r = await doFetch(base + path);
    if (!r.ok) {
      throw new Error(`${r.status} ${r.statusText} on ${path}`);
    }
    return (await r.json()) as T;
  }

  return {
    boardSchema: (name) => fetchJSON<BoardMeta>(`/boards/${name}/schema`),
    listCards: (name, status) =>
      fetchJSON<CardView[]>(
        `/boards/${name}/cards${
          status ? `?status=${encodeURIComponent(status)}` : ""
        }`,
      ),
    getCard: (name, cardHandle, includeHistory = true) =>
      fetchJSON<CardWithHistory>(
        `/boards/${name}/cards/${encodeURIComponent(
          cardHandle,
        )}?include_history=${includeHistory}`,
      ),
  };
}

/**
 * React hook returning a memoized, injectable READ-ONLY Kanban API client.
 * Re-memoizes only when `baseUrl` / `fetch` identity changes.
 */
export function useKanbanCommandClient(
  options: KanbanCommandClientOptions = {},
): KanbanCommandClient {
  const { baseUrl, fetch: fetchImpl } = options;
  return useMemo(
    () => createKanbanCommandClient({ baseUrl, fetch: fetchImpl }),
    [baseUrl, fetchImpl],
  );
}
