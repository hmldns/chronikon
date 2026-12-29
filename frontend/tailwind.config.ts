import type { Config } from "tailwindcss";

// ── Themeable token vocabulary ───────────────────────────────────────
// The Kanban UI paints itself with a *named, neutral* set of color
// tokens (the `k*` family below) rather than hardcoded hex. The values
// here are the DEFAULT (standalone) dark theme — visually identical to
// the original shadcn-ish palette this config replaced.
//
// A host embedding the board (see `src/embed/`) can redefine these same
// token names with its own values in its Tailwind preset and scan the
// kanban source via `content`, so the embedded board renders in the
// host's theme without forking any component. Only rename palette →
// token; never bake a raw hex into a component class.
const tokens = {
  kbg: "#0a0a0a", // app background
  kfg: "#fafafa", // primary foreground
  kmuted: "#171717", // muted surface (panels, cards)
  kmutedfg: "#a1a1aa", // muted/secondary text
  kborder: "#262626", // dividers + outlines
  kaccent: "#1f1f1f", // hover / active surface
  // status lane tints — soft, tinted per board status order
  klane1: "#3b82f6",
  klane2: "#a855f7",
  klane3: "#f59e0b",
  klane4: "#22c55e",
  klane5: "#6b7280",
} as const;

export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        ...tokens,
        // Legacy aliases — kept so any external/older consumer of this
        // shared package that still references the original palette
        // names keeps compiling. New code uses the `k*` tokens above.
        background: tokens.kbg,
        foreground: tokens.kfg,
        muted: tokens.kmuted,
        "muted-foreground": tokens.kmutedfg,
        border: tokens.kborder,
        accent: tokens.kaccent,
        "lane-1": tokens.klane1,
        "lane-2": tokens.klane2,
        "lane-3": tokens.klane3,
        "lane-4": tokens.klane4,
        "lane-5": tokens.klane5,
      },
      fontFamily: {
        sans: ["Inter", "system-ui", "sans-serif"],
        mono: ["JetBrains Mono", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
} satisfies Config;
