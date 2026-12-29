import { useState } from "react";
import type { BoardPresentation, BoardViewConfig } from "../types";

interface Preferences { view?: string; collapsed: string[] }
const FALLBACK: BoardViewConfig[] = [{ id: "board", label: "Board", layout: "kanban", sort_by: "updated_at", sort_direction: "desc" }];

function load(key: string): Preferences {
  try {
    const parsed = JSON.parse(window.localStorage.getItem(key) ?? "null");
    return { view: typeof parsed?.view === "string" ? parsed.view : undefined,
      collapsed: Array.isArray(parsed?.collapsed) ? parsed.collapsed.filter((v: unknown) => typeof v === "string").slice(0, 2000) : [] };
  } catch { return { collapsed: [] }; }
}

export function useBoardView(namespace: string, board: string, presentation?: BoardPresentation) {
  const key = `kanban.views.v1:${encodeURIComponent(namespace)}:${encodeURIComponent(board)}`;
  const [stored, setStored] = useState(() => ({ key, preferences: load(key) }));
  const preferences = stored.key === key ? stored.preferences : load(key);
  const views = presentation?.views?.length ? presentation.views : FALLBACK;
  const defaultView = views.find(v => v.id === presentation?.default_view) ?? views[0];
  const view = views.find(v => v.id === preferences.view) ?? defaultView;
  function save(next: Preferences) {
    setStored({ key, preferences: next });
    try { window.localStorage.setItem(key, JSON.stringify(next)); } catch { /* privacy/quota mode: in-memory still works */ }
  }
  const groupKey = (status: string, group: string) => JSON.stringify([view.id, status, view.columns?.[status]?.group_by, group]);
  return {
    views, view,
    choose: (id: string) => { if (views.some(v => v.id === id)) save({ ...preferences, view: id }); },
    reset: () => save({ collapsed: [] }),
    collapsed: (status: string, group: string) => preferences.collapsed.includes(groupKey(status, group)),
    toggle: (status: string, group: string) => {
      const id = groupKey(status, group);
      save({ ...preferences, collapsed: preferences.collapsed.includes(id)
        ? preferences.collapsed.filter(v => v !== id) : [...preferences.collapsed, id].slice(-2000) });
    },
  };
}
