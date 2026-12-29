import { useState } from "react";
import { cn } from "../lib/cn";
import { FieldValue } from "./FieldValue";
import type { KanbanEvent } from "../types";

const TYPE_COLORS: Record<KanbanEvent["type"], string> = {
  created: "text-blue-400",
  field_updated: "text-amber-400",
  status_changed: "text-purple-400",
  commented: "text-green-400",
  linked: "text-cyan-400",
  archived: "text-zinc-500",
};

// One-line, width-bounded headline for the collapsed row. Designed to
// truncate gracefully via `truncate`. The full detail lives in
// `eventDetail` and is shown only when the row is expanded.
function eventHeadline(e: KanbanEvent): string {
  switch (e.type) {
    case "created":
      return `created (${Object.keys(e.fields || {}).length} fields)`;
    case "field_updated": {
      const keys = Object.keys(e.fields || {});
      if (keys.length === 0) return "fields updated";
      if (keys.length === 1) return `${keys[0]} updated`;
      return `${keys[0]} +${keys.length - 1} more updated`;
    }
    case "status_changed":
      return `${e.from_status} → ${e.to_status}`;
    case "commented":
      return `${e.author || "—"}: ${e.comment ?? ""}`;
    case "linked":
      return `${e.relation} → ${(e.related_card_id ?? "").slice(0, 8)}`;
    case "archived":
      return e.reason ? `archived — ${e.reason}` : "archived";
  }
}

// Per-type expanded detail. Word-breaks long values; uses pre-wrap so
// long JSON strings don't push horizontal scroll on the parent.
function eventDetail(e: KanbanEvent) {
  switch (e.type) {
    case "created":
    case "field_updated":
      return (
        <dl className="grid grid-cols-[max-content_1fr] gap-x-3 gap-y-1 text-xs">
          {Object.entries(e.fields || {}).map(([k, v]) => (
            <div key={k} className="contents group/row">
              <dt className="text-kmutedfg font-mono">{k}</dt>
              <dd className="break-words whitespace-pre-wrap min-w-0">
                <FieldValue value={v} />
              </dd>
            </div>
          ))}
        </dl>
      );
    case "status_changed":
      return (
        <div className="text-xs text-kmutedfg space-y-1">
          <div>
            <span className="font-mono">from:</span> {e.from_status}
          </div>
          <div>
            <span className="font-mono">to:</span> {e.to_status}
          </div>
          {e.reason && (
            <div className="break-words whitespace-pre-wrap italic">
              reason: {e.reason}
            </div>
          )}
        </div>
      );
    case "commented":
      return (
        <p className="text-xs whitespace-pre-wrap break-words">
          {e.comment}
        </p>
      );
    case "linked":
      return (
        <div className="text-xs">
          <span className="font-mono text-kmutedfg">relation:</span>{" "}
          {e.relation}
          <br />
          <span className="font-mono text-kmutedfg">related:</span>{" "}
          <code className="text-[11px]">{e.related_card_id}</code>
        </div>
      );
    case "archived":
      return e.reason ? (
        <p className="text-xs whitespace-pre-wrap break-words italic">
          {e.reason}
        </p>
      ) : null;
  }
}

// Compact disclosure caret. Rotates on expansion.
function Caret({ open }: { open: boolean }) {
  return (
    <svg
      width="10"
      height="10"
      viewBox="0 0 10 10"
      className={cn(
        "text-kmutedfg transition-transform shrink-0",
        open && "rotate-90",
      )}
    >
      <path d="M3 1.5L7 5L3 8.5" stroke="currentColor" strokeWidth="1.5" fill="none" />
    </svg>
  );
}

interface RowProps {
  event: KanbanEvent;
}

function EventRow({ event: e }: RowProps) {
  const [open, setOpen] = useState(false);
  const hasDetail = eventDetail(e) !== null;
  return (
    <li className="border-b border-kborder/40 last:border-b-0">
      <button
        onClick={() => hasDetail && setOpen((v) => !v)}
        disabled={!hasDetail}
        className={cn(
          "w-full text-left py-1.5 px-1 flex items-center gap-2 min-w-0",
          hasDetail && "hover:bg-kaccent/40 cursor-pointer rounded-sm",
        )}
      >
        <Caret open={open} />
        <time className="text-[11px] text-kmutedfg font-mono shrink-0">
          {new Date(e.ts).toLocaleString(undefined, {
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
          })}
        </time>
        <span
          className={cn(
            "text-[10px] font-semibold uppercase tracking-wide shrink-0",
            TYPE_COLORS[e.type],
          )}
        >
          {e.type.replace("_", " ")}
        </span>
        <span className="text-xs truncate min-w-0 flex-1 text-left">
          {eventHeadline(e)}
        </span>
      </button>
      {open && hasDetail && (
        <div className="pl-5 pr-1 pb-2 pt-0.5 min-w-0">{eventDetail(e)}</div>
      )}
    </li>
  );
}

export function EventTimeline({ events }: { events: KanbanEvent[] }) {
  if (events.length === 0) {
    return (
      <p className="text-xs text-kmutedfg italic">no events</p>
    );
  }
  return (
    <ol className="flex flex-col">
      {events.map((e) => (
        <EventRow key={e.event_id} event={e} />
      ))}
    </ol>
  );
}
