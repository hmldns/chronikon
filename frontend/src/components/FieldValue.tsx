import { useState } from "react";
import { cn } from "../lib/cn";

/**
 * Shared renderer for any field value the user might see — fields dict on
 * a card, payloads inside an event, even comment authors. Two affordances:
 *
 *  - URL detection: values matching http(s)://… render as <a> with the
 *    standard new-tab + noreferrer pair. Non-URL strings render as plain
 *    text. JSON-shaped objects render as a `<code>` block.
 *
 *  - Compact copy button: a small icon that copies the value to the
 *    clipboard. Visible on hover (or always, on touch where hover is
 *    unreliable). Briefly flips to ✓ on success.
 *
 * Pass a stringified value in (consumers do the typeof checks); this
 * component is intentionally string-in / DOM-out.
 */

const URL_RE = /^https?:\/\/\S+$/i;

interface Props {
  value: unknown;
  // Tighten line-height / inline / "in a tight grid cell" vs. spread out.
  compact?: boolean;
}

export function FieldValue({ value }: Props) {
  if (value === null || value === undefined || value === "") {
    return <span className="text-kmutedfg italic">—</span>;
  }
  if (typeof value === "object") {
    const text = JSON.stringify(value);
    return (
      <span className="group inline-flex items-start gap-1 min-w-0 align-top">
        <code className="text-xs break-all min-w-0">{text}</code>
        <CopyButton text={text} />
      </span>
    );
  }
  const text = String(value);
  const isUrl = URL_RE.test(text.trim());
  return (
    <span className="group inline-flex items-start gap-1 min-w-0 align-top">
      {isUrl ? (
        <a
          href={text}
          target="_blank"
          rel="noreferrer"
          className="text-blue-400 hover:underline break-all min-w-0"
        >
          {text}
        </a>
      ) : (
        <span className="break-words min-w-0">{text}</span>
      )}
      <CopyButton text={text} />
    </span>
  );
}

// ── CopyButton ─────────────────────────────────────────────────────────

interface CopyProps {
  text: string;
}

function CopyButton({ text }: CopyProps) {
  const [copied, setCopied] = useState(false);
  const onClick = async (e: React.MouseEvent) => {
    e.stopPropagation();  // don't trigger any parent onClick (timeline expand)
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    } catch {
      // Fallback for non-https contexts where clipboard API is blocked.
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try {
        document.execCommand("copy");
        setCopied(true);
        setTimeout(() => setCopied(false), 1200);
      } catch {
        /* give up silently */
      }
      ta.remove();
    }
  };
  return (
    <button
      onClick={onClick}
      type="button"
      title={copied ? "copied" : "copy"}
      aria-label={copied ? "copied" : "copy value"}
      className={cn(
        "shrink-0 h-4 w-4 grid place-items-center rounded text-[10px]",
        "text-kmutedfg/60 hover:text-kfg hover:bg-kaccent",
        // Hide until the row is hovered, but stay visible briefly after copy
        // so the user sees the ✓ feedback even after their mouse moves.
        copied
          ? "opacity-100 text-emerald-400"
          : "opacity-0 group-hover:opacity-100 focus:opacity-100",
        "transition-opacity",
      )}
    >
      {copied ? (
        // Check
        <svg width="10" height="10" viewBox="0 0 10 10" fill="none">
          <path
            d="M1.5 5L4 7.5L8.5 2.5"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      ) : (
        // Two-rectangle copy glyph
        <svg width="10" height="10" viewBox="0 0 10 10" fill="none">
          <rect
            x="2.75"
            y="2.75"
            width="5.5"
            height="6"
            rx="1"
            stroke="currentColor"
            strokeWidth="1"
          />
          <path
            d="M1.5 7.5V2C1.5 1.45 1.95 1 2.5 1H7"
            stroke="currentColor"
            strokeWidth="1"
            strokeLinecap="round"
          />
        </svg>
      )}
    </button>
  );
}
