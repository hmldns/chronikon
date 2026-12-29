import { NavLink } from "react-router-dom";
import useSWR from "swr";
import { api } from "@/api/client";
import { cn } from "@/lib/cn";
import type { BoardSummary } from "@/types";

interface Props {
  collapsed: boolean;
  onToggle: () => void;
}

// Two-letter board initials for the icon rail.
function initials(name: string): string {
  const parts = name.split(/[-_\s]+/).filter(Boolean);
  if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
  return name.slice(0, 2).toUpperCase();
}

export function BoardSwitcher({ collapsed, onToggle }: Props) {
  const { data, error, isLoading } = useSWR("boards", api.listBoards, {
    refreshInterval: 10_000,
  });

  return (
    <aside
      className={cn(
        "shrink-0 border-r border-kborder bg-kmuted/40 flex flex-col gap-2",
        "transition-[width] duration-200 ease-out",
        collapsed ? "w-12" : "w-56",
      )}
    >
      {/* Toggle row — hamburger always visible; section title hidden in rail mode */}
      <div
        className={cn(
          "flex items-center gap-2 px-2 pt-3",
          collapsed ? "justify-center" : "justify-between",
        )}
      >
        <button
          onClick={onToggle}
          aria-label={collapsed ? "show board names" : "hide board names"}
          title={collapsed ? "Expand" : "Collapse"}
          className={cn(
            "h-8 w-8 grid place-items-center rounded-md",
            "text-kmutedfg hover:text-kfg hover:bg-kaccent",
          )}
        >
          {/* Three-bar hamburger (rotates 90° when collapsed for an "expand" hint) */}
          <svg
            width="16"
            height="16"
            viewBox="0 0 16 16"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            className={cn(
              "transition-transform",
              collapsed && "rotate-90",
            )}
          >
            <path
              d="M2 4h12M2 8h12M2 12h12"
              stroke="currentColor"
              strokeWidth="1.5"
              strokeLinecap="round"
            />
          </svg>
        </button>
        {!collapsed && (
          <h2 className="text-xs uppercase tracking-wider text-kmutedfg">
            Boards
          </h2>
        )}
      </div>

      {!collapsed && isLoading && (
        <p className="text-sm text-kmutedfg px-3">loading…</p>
      )}
      {!collapsed && error && (
        <p className="text-sm text-red-400 px-3">backend unreachable</p>
      )}

      <nav className={cn("flex flex-col gap-1", collapsed ? "px-1" : "px-2")}>
        {data?.map((b: BoardSummary) => (
          <NavLink
            key={b.name}
            to={`/board/${b.name}`}
            title={collapsed ? `${b.name}  ·  ${b.card_count} cards` : undefined}
            className={({ isActive }) =>
              cn(
                "rounded-md text-sm hover:bg-kaccent",
                isActive && "bg-kaccent text-kfg",
                collapsed
                  ? "h-10 grid place-items-center"
                  : "px-2 py-1.5 flex justify-between items-center",
              )
            }
          >
            {collapsed ? (
              <span className="font-mono text-[11px] font-semibold">
                {initials(b.name)}
              </span>
            ) : (
              <>
                <span className="font-medium">{b.name}</span>
                <span className="text-xs text-kmutedfg">
                  {b.card_count}
                </span>
              </>
            )}
          </NavLink>
        ))}

        {!collapsed && data?.length === 0 && (
          <p className="text-xs text-kmutedfg px-2 italic">
            no boards yet — register one via the kanban CLI
          </p>
        )}
      </nav>
    </aside>
  );
}
