import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import type { KeyboardEvent as ReactKeyboardEvent, PointerEvent as ReactPointerEvent } from "react";
import useSWR from "swr";
import { api } from "../api/client";
import { cn } from "../lib/cn";
import { EventTimeline } from "./EventTimeline";
import { FieldValue } from "./FieldValue";
import { XPostEmbed } from "./XPostEmbed";
import type { CardWithHistory, FieldPresentation, KanbanEvent } from "../types";

interface Props {
  fieldPresentation?: Record<string, FieldPresentation>;
  detailFields?: string[] | null;
  boardName: string;
  // Either card_id (uuid) or card_number ("INVOICE-042"). Backend resolves both.
  cardHandle: string;
  onClose: () => void;
  /**
   * Injectable read-only detail loader. Defaults to the standalone app's
   * backend client (`api.getCard`); an embedding host (e.g. in
   * fixture mode) supplies one that resolves from local data, so there's no
   * backend dependency.
   */
  getCard?: (
    boardName: string,
    cardHandle: string,
    includeHistory?: boolean,
  ) => Promise<CardWithHistory>;
}

// ── Width persistence ────────────────────────────────────────────────
const WIDTH_KEY = "kanban.detailPanelWidth";
const WIDTH_MIN = 360;
const WIDTH_MAX = 1200;
const WIDTH_DEFAULT = 640;
const BOARD_MIN = 360;

function clampWidth(v: number): number {
  if (!Number.isFinite(v) || v <= 0) return WIDTH_DEFAULT;
  return Math.max(WIDTH_MIN, Math.min(WIDTH_MAX, v));
}

function loadStoredWidth(): number {
  try {
    const raw = localStorage.getItem(WIDTH_KEY);
    if (raw !== null) return clampWidth(Number(raw));
    // The old panel saved 384px even without user interaction. Upgrade that
    // default, while keeping other custom widths from the previous layout.
    const legacy = localStorage.getItem("kanban.detailWidth");
    return legacy !== null && Number(legacy) !== 384
      ? clampWidth(Number(legacy))
      : WIDTH_DEFAULT;
  } catch {
    return WIDTH_DEFAULT;
  }
}

export function CardDetail({ boardName, cardHandle, onClose, getCard = api.getCard, fieldPresentation, detailFields }: Props) {
  const { data, error, isLoading } = useSWR(
    ["card", boardName, cardHandle],
    () => getCard(boardName, cardHandle, true),
    { refreshInterval: 5_000 },
  );

  const panelId = useId();
  const panelRef = useRef<HTMLElement | null>(null);
  const resizeCleanup = useRef<(() => void) | null>(null);
  const [resizing, setResizing] = useState(false);
  const [width, setWidth] = useState<number>(loadStoredWidth);
  const [space, setSpace] = useState({ container: 0, viewport: 0 });

  // Measure the board container, not just the window: the sidebar and an
  // embedding host can both change how much space is actually available.
  useLayoutEffect(() => {
    const container = panelRef.current?.parentElement;
    if (!container) return;
    const measure = () => {
      const next = { container: container.clientWidth, viewport: window.innerWidth };
      setSpace((previous) => previous.container === next.container && previous.viewport === next.viewport
        ? previous : next);
    };
    measure();
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    observer?.observe(container);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, []);

  const docked = space.container >= WIDTH_MIN + BOARD_MIN;
  const maxWidth = docked
    ? Math.min(WIDTH_MAX, space.container - BOARD_MIN)
    : Math.max(0, space.viewport - 24);
  // A temporary viewport constraint never overwrites the saved preference.
  const visibleWidth = Math.min(width, maxWidth);

  // A docked pane stays open while the board is used. Narrow layouts have
  // an explicit backdrop; both layouts also support Escape and the × button.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
    };
  }, [onClose]);

  useEffect(() => {
    try {
      localStorage.setItem(WIDTH_KEY, String(width));
    } catch {
      /* localStorage blocked — width stays for this session only */
    }
  }, [width]);

  useEffect(() => () => resizeCleanup.current?.(), []);
  useEffect(() => {
    if (!docked) resizeCleanup.current?.();
  }, [docked]);

  const onResizePointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (!docked || e.button !== 0) return;
    e.preventDefault();
    e.stopPropagation();
    resizeCleanup.current?.();
    const handle = e.currentTarget;
    handle.focus();
    handle.setPointerCapture(e.pointerId);
    const startX = e.clientX;
    const startW = visibleWidth;
    const pointerId = e.pointerId;
    const previousCursor = document.body.style.cursor;
    const previousSelection = document.body.style.userSelect;
    setResizing(true);
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
    const onMove = (ev: PointerEvent) => {
      if (ev.pointerId !== pointerId) return;
      // Panel is right-anchored, so dragging LEFT widens it.
      setWidth(Math.max(WIDTH_MIN, Math.min(maxWidth, startW + startX - ev.clientX)));
    };
    const finish = () => {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      window.removeEventListener("pointercancel", onUp);
      window.removeEventListener("blur", finish);
      handle.removeEventListener("lostpointercapture", finish);
      if (handle.hasPointerCapture(pointerId)) handle.releasePointerCapture(pointerId);
      document.body.style.cursor = previousCursor;
      document.body.style.userSelect = previousSelection;
      resizeCleanup.current = null;
      setResizing(false);
    };
    const onUp = (ev: PointerEvent) => {
      if (ev.pointerId === pointerId) finish();
    };
    resizeCleanup.current = finish;
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
    window.addEventListener("pointercancel", onUp);
    window.addEventListener("blur", finish);
    handle.addEventListener("lostpointercapture", finish);
  };

  const onResizeKeyDown = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 96 : 24;
    const next = { ArrowLeft: visibleWidth + step, ArrowRight: visibleWidth - step, Home: WIDTH_MIN, End: maxWidth }[e.key];
    if (next === undefined) return;
    e.preventDefault();
    setWidth(Math.max(WIDTH_MIN, Math.min(maxWidth, next)));
  };

  // Prefer card_number for the prominent header; fall back to whatever
  // the URL handed us until the fetch lands.
  const headerLabel = data?.state.card_number ?? cardHandle;
  const subLabel = data?.state.card_id ?? "";

  return (
    <>
      {!docked && (
        <div
          onClick={onClose}
          aria-hidden
          className="fixed inset-0 z-30 bg-black/40 backdrop-blur-[1px]"
        />
      )}

      <section
        ref={panelRef}
        id={panelId}
        role={docked ? "region" : "dialog"}
        aria-modal={docked ? undefined : true}
        aria-label={`card ${headerLabel}`}
        data-layout={docked ? "docked" : "drawer"}
        style={{ width: visibleWidth }}
        className={cn(
          "z-40 border-l border-kborder bg-kmuted flex flex-col min-w-0 min-h-0 shrink-0",
          docked ? "relative self-stretch" : "fixed inset-y-0 right-0 shadow-2xl",
        )}
      >
        {docked && (
          <div
            role="separator"
            tabIndex={0}
            aria-label="Resize card details"
            aria-orientation="vertical"
            aria-controls={panelId}
            aria-valuemin={WIDTH_MIN}
            aria-valuemax={maxWidth}
            aria-valuenow={visibleWidth}
            aria-valuetext={`${Math.round(visibleWidth)} pixels`}
            title="Drag to resize. Double-click to reset."
            onPointerDown={onResizePointerDown}
            onKeyDown={onResizeKeyDown}
            onDoubleClick={() => setWidth(WIDTH_DEFAULT)}
            className={cn(
              "absolute inset-y-0 left-0 -ml-1.5 w-3 cursor-col-resize touch-none z-50 group/handle flex items-center justify-center",
              "focus-visible:outline-none focus-visible:bg-blue-400/20",
              resizing && "bg-blue-400/20",
            )}
          >
            <span className="h-12 w-1 rounded-full bg-kmutedfg/40 group-hover/handle:bg-blue-400 group-focus-visible/handle:bg-blue-400 transition-colors" />
          </div>
        )}

        <header className="shrink-0 px-4 py-3 border-b border-kborder flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="text-xs uppercase tracking-wide text-kmutedfg">
              card
            </div>
            <div className="font-mono text-base font-semibold truncate">
              {headerLabel}
            </div>
            {subLabel && (
              <div className="font-mono text-[10px] text-kmutedfg truncate">
                {subLabel}
              </div>
            )}
            {data?.state.card_url && (
              <a
                href={data.state.card_url}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-block text-xs text-blue-400 hover:underline"
              >
                public link ↗
              </a>
            )}
          </div>
          <button
            onClick={onClose}
            className="text-kmutedfg hover:text-kfg text-lg leading-none px-2"
            aria-label="close detail"
          >
            ×
          </button>
        </header>

        {/* Body: 70/30 vertical split between the values pane (status +
            fields + comments) and the history pane. Each pane scrolls
            internally so a card with many fields AND many events stays
            usable — the panes never push each other off-screen. */}
        <div className="flex-1 flex flex-col min-h-0 overflow-hidden">
          {isLoading && (
            <p className="p-4 text-sm text-kmutedfg">loading…</p>
          )}
          {error && (
            <p className="p-4 text-sm text-red-400">{String(error)}</p>
          )}

          {data &&
            (() => {
              // Pydantic default_factory fields render as optional in the
              // generated OpenAPI types. Default them here once for clean JSX.
              const fields = data.state.fields ?? {};
              const comments = data.state.comments ?? [];
              const events = (data.events ?? []) as unknown as KanbanEvent[];
              const fieldNames = detailFields ?? Object.keys(fields).sort((a, b) =>
                Number(fieldPresentation?.[b]?.renderer === "x_post") - Number(fieldPresentation?.[a]?.renderer === "x_post"));

              return (
                <>
                  {/* Values pane — 70% of body height, internal scroll. */}
                  <div
                    className="min-h-0 min-w-0 overflow-y-auto px-4 pt-4 pb-3 space-y-5"
                    style={{ flexBasis: "70%", flexGrow: 0, flexShrink: 0 }}
                  >
                    <section className="min-w-0">
                      <div className="text-xs uppercase tracking-wide text-kmutedfg mb-1">
                        status
                      </div>
                      <div className="font-medium">{data.state.status}</div>
                    </section>

                    <section className="min-w-0">
                      <div className="text-xs uppercase tracking-wide text-kmutedfg mb-1">
                        fields
                      </div>
                      <dl className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-x-3 gap-y-2 text-sm">
                        {fieldNames.map(k => fieldPresentation?.[k]?.renderer === "x_post" && fields[k] ? (
                          <div key={k} className="col-span-2 min-w-0 pb-3">
                            <dt className="text-kmutedfg text-xs uppercase tracking-wide mb-2">{fieldPresentation[k].label ?? k}</dt>
                            <dd><XPostEmbed value={fields[k]} theme={fieldPresentation[k].theme} /></dd>
                          </div>
                        ) : (
                          <div key={k} className="contents group">
                            <dt className="text-kmutedfg font-mono min-w-0 [overflow-wrap:anywhere]">
                              {fieldPresentation?.[k]?.label ?? k}
                            </dt>
                            <dd className="break-words min-w-0">
                              <FieldValue value={fields[k]} />
                            </dd>
                          </div>
                        ))}
                      </dl>
                    </section>

                    {comments.length > 0 && (
                      <section className="min-w-0">
                        <div className="text-xs uppercase tracking-wide text-kmutedfg mb-1">
                          comments
                        </div>
                        <ul className="space-y-2 text-sm">
                          {comments.map((c, i) => (
                            <li key={i} className="break-words group">
                              <span className="text-kmutedfg">
                                {c.author || "—"}:{" "}
                              </span>
                              <FieldValue value={c.comment} />
                            </li>
                          ))}
                        </ul>
                      </section>
                    )}
                  </div>

                  {/* History pane — 30% of body height, internal scroll. */}
                  <div
                    className="min-h-0 min-w-0 flex flex-col border-t border-kborder bg-kmuted/30"
                    style={{ flexBasis: "30%", flexGrow: 0, flexShrink: 0 }}
                  >
                    <div className="px-4 pt-3 pb-1 text-xs uppercase tracking-wide text-kmutedfg shrink-0">
                      history ({events.length})
                    </div>
                    <div className="flex-1 min-h-0 overflow-y-auto px-4 pb-3">
                      <EventTimeline events={events} />
                    </div>
                  </div>
                </>
              );
            })()}
        </div>
      </section>
    </>
  );
}
