import { useParams, useNavigate } from "react-router-dom";
import useSWR from "swr";
import { api } from "@/api/client";
import { EmbeddedKanbanBoard } from "@/embed/EmbeddedKanbanBoard";

/**
 * Standalone app's board page — now a THIN ADAPTER over the shared, embeddable
 * {@link EmbeddedKanbanBoard} package surface (DRY: one board implementation,
 * shared by both the standalone app and embedding hosts). This file owns only
 * the app-specific wiring: URL-driven selection (React Router) + live data
 * (SWR). The board rendering — header, status columns, detail pane — lives once
 * in EmbeddedKanbanBoard.
 *
 * Route is either /board/:name OR /board/:name/card/:handle. `handle` (when
 * present) is the selected card — a card_id uuid or a human card_number
 * ("INVOICE-042"), both resolved by the backend. Selection lives in the URL so
 * refresh / shareable links work.
 */
export function BoardView() {
  const { name, handle } = useParams<{ name: string; handle?: string }>();
  const navigate = useNavigate();

  const { data: schema } = useSWR(
    name ? ["schema", name] : null,
    () => api.boardSchema(name!),
  );
  const { data: cards } = useSWR(
    name ? ["cards", name] : null,
    () => api.listCards(name!),
    { refreshInterval: 3_000 },
  );

  if (!name) return null;

  if (!schema) {
    return (
      <div className="flex-1 grid place-items-center text-kmutedfg">
        loading board…
      </div>
    );
  }

  return (
    <EmbeddedKanbanBoard
      boardName={name}
      schema={schema}
      cards={cards ?? []}
      selectedCardId={handle ?? null}
      onCardSelect={(h) => navigate(`/board/${name}/card/${h}`)}
      onCardClear={() => navigate(`/board/${name}`)}
    />
  );
}
