import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { useEffect, useState } from "react";
import useSWR from "swr";
import { api } from "@/api/client";
import { BoardSwitcher } from "@/components/BoardSwitcher";
import Board from "@/pages/Board";

const SIDEBAR_KEY = "kanban.sidebarCollapsed";

function useSidebarCollapsed(): [boolean, () => void] {
  // Persist across reloads. Defaults to "expanded" on first visit.
  const [collapsed, setCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem(SIDEBAR_KEY) === "1";
    } catch {
      return false;
    }
  });
  const toggle = () => {
    setCollapsed((c) => {
      const next = !c;
      try {
        localStorage.setItem(SIDEBAR_KEY, next ? "1" : "0");
      } catch {
        /* localStorage blocked — collapsed only for this session */
      }
      return next;
    });
  };
  return [collapsed, toggle];
}

function Home() {
  // Redirect to the first board if any are registered; otherwise show a hint.
  const { data, isLoading, error } = useSWR("boards", api.listBoards);
  const navigate = useNavigate();
  useEffect(() => {
    if (data && data.length > 0) navigate(`/board/${data[0].name}`, { replace: true });
  }, [data, navigate]);
  if (isLoading) return <div className="p-6 text-kmutedfg">loading…</div>;
  if (error) return <div className="p-6 text-red-400">backend unreachable: {String(error)}</div>;
  return (
    <div className="p-6 space-y-3 max-w-prose">
      <h1 className="text-lg font-semibold">no boards registered yet</h1>
      <p className="text-sm text-kmutedfg">
        Register one via the kanban CLI:
      </p>
      <pre className="bg-kmuted/60 p-3 rounded text-sm font-mono overflow-x-auto">
        kanban schema register examples/invoice.py --collection invoice
      </pre>
    </div>
  );
}

export default function App() {
  const [sidebarCollapsed, toggleSidebar] = useSidebarCollapsed();
  return (
    <div className="h-full flex">
      <BoardSwitcher
        collapsed={sidebarCollapsed}
        onToggle={toggleSidebar}
      />
      <main className="flex-1 flex flex-col min-w-0">
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/board/:name" element={<Board />} />
          {/* Card detail by handle (card_id uuid or card_number like
              "INVOICE-042"). BoardView resolves the handle, opens the
              detail pane, and updates the URL when the user navigates. */}
          <Route path="/board/:name/card/:handle" element={<Board />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
