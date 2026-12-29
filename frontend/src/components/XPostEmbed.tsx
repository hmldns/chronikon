import { useEffect, useRef, useState } from "react";
import { loadXWidgets, xPostReference } from "../lib/xEmbed";
import { FieldValue } from "./FieldValue";

/** Mount only for the selected card's configured field, never every board tile. */
export function XPostEmbed({ value, theme = "dark" }: { value: unknown; theme?: "light" | "dark" }) {
  const reference = xPostReference(value);
  const id = reference?.id;
  const host = useRef<HTMLDivElement>(null);
  const [state, setState] = useState<"loading" | "ready" | "unavailable">("loading");
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!id || !host.current) return;
    let active = true;
    // A separate target per effect prevents a late response for an old selection
    // from attaching to the currently displayed card (including React StrictMode).
    const target = document.createElement("div");
    host.current.append(target);
    setState("loading");
    function unavailable() {
      if (!active) return;
      active = false;
      target.remove();
      setState("unavailable");
    }
    const timer = window.setTimeout(unavailable, 20000);
    loadXWidgets().then(widgets => {
      if (!active) return;
      return widgets.createTweet(id, target, { theme, dnt: true, conversation: "none", align: "center" });
    }).then(element => {
      if (!active) return;
      clearTimeout(timer);
      if (element) setState("ready"); else unavailable();
    }).catch(() => { clearTimeout(timer); unavailable(); });
    return () => { active = false; clearTimeout(timer); target.remove(); };
  }, [id, theme, attempt]);

  if (!reference) return <FieldValue value={value} />;
  return (
    <div className="min-w-0 space-y-2">
      <div className="flex items-center justify-between gap-2 text-xs">
        <a href={reference.href} target="_blank" rel="noopener noreferrer" className="text-blue-400 hover:underline">Open post on X ↗</a>
        <span className="text-kmutedfg">Embedded from X</span>
      </div>
      {state === "loading" && <p role="status" className="text-xs text-kmutedfg py-3">Loading post…</p>}
      {state === "unavailable" && <div className="rounded border border-kborder p-3 text-xs text-kmutedfg">
        <p>X couldn’t display this post. It may be unavailable, or embeds may be blocked in this browser.</p>
        <button type="button" className="mt-2 text-blue-400 hover:underline" onClick={() => setAttempt(n => n + 1)}>Retry embed</button>
      </div>}
      <div ref={host} className="min-w-0 max-w-full overflow-hidden [&_iframe]:max-w-full" />
    </div>
  );
}
