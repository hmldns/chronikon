import { useLayoutEffect, useRef, useState } from "react";

interface FitTextProps {
  children: string;
  /** How many lines tall the box is. Height is fixed to this many lines at `maxPx`. */
  lines?: number;
  /** Largest font size in px — used when the text is short enough to fit. */
  maxPx?: number;
  /** Smallest font size in px — text is clipped (overflow hidden) below this. */
  minPx?: number;
  /** Unitless line-height multiplier. */
  lineHeight?: number;
  className?: string;
  /** Native title attribute — shows the full text on hover when compressed. */
  title?: string;
}

/**
 * Renders text in a FIXED-height box (`lines` tall at `maxPx`) and shrinks the
 * font-size — between `minPx` and `maxPx` — to the largest value at which the
 * text still fits the box vertically. Short text renders at `maxPx`; long text
 * is "compressed" down a little so every box stays the SAME height. This is what
 * keeps Kanban card titles uniform: a one-word title and a long one occupy the
 * same vertical space instead of pushing the card taller.
 *
 * Re-fits on text change and on width change (ResizeObserver). Degrades cleanly
 * where layout isn't measured (jsdom) or ResizeObserver is absent: it simply
 * renders at `maxPx`.
 */
export function FitText({
  children,
  lines = 2,
  maxPx = 14,
  minPx = 10,
  lineHeight = 1.25,
  className,
  title,
}: FitTextProps) {
  const ref = useRef<HTMLDivElement>(null);
  const [fontPx, setFontPx] = useState(maxPx);
  // The box never changes height — that's the whole point. Pin it to `lines`
  // rendered at the max font size.
  const boxHeight = Math.round(lines * maxPx * lineHeight);

  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;

    const fit = () => {
      // Binary-search the largest font size in [minPx, maxPx] at which the
      // content does not overflow the fixed box (scrollHeight <= clientHeight).
      let lo = minPx;
      let hi = maxPx;
      let best = minPx;
      while (hi - lo > 0.5) {
        const mid = (lo + hi) / 2;
        el.style.fontSize = `${mid}px`;
        if (el.scrollHeight <= el.clientHeight) {
          best = mid;
          lo = mid;
        } else {
          hi = mid;
        }
      }
      // Settle the DOM on the chosen size now (no flicker) and mirror it into
      // state so React's next render agrees with the DOM.
      el.style.fontSize = `${best}px`;
      setFontPx(best);
    };

    fit();

    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [children, maxPx, minPx, boxHeight]);

  return (
    <div
      ref={ref}
      title={title}
      className={className}
      style={{ height: boxHeight, lineHeight, fontSize: fontPx, overflow: "hidden" }}
    >
      {children}
    </div>
  );
}
