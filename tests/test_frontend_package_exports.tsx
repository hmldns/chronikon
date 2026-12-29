// Frontend package-export test.
//
// Proves the `chronikon-frontend` SOURCE package's public barrel
// (`frontend/src/packageExports.ts`) is consumable by an embedding host:
//
//   1. the documented runtime exports exist and are callable,
//   2. <EmbeddedKanbanBoard> smoke-renders from a tiny inline fixture
//      (board schema + cards) without needing a Kanban backend, and
//   3. the package `exports` map exposes ONLY the public entry points —
//      no internal component/embed paths leak through to consumers.
//
// Run by Vitest (frontend/vitest.config.ts), NOT pytest — it lives in this
// repo-root tests/ dir and is matched solely by the `.tsx`
// glob, so the sibling Python suite is untouched. It is additive: it does
// not import or mutate any embed/barrel/app source, only reads it.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

// Import EVERYTHING through the public barrel — the host's only entry point.
import {
  EmbeddedKanbanBoard,
  toBoardMeta,
  toCardView,
  toCardViews,
  groupCardsByStatus,
  useKanbanCommandClient,
  createKanbanCommandClient,
} from "../frontend/src/packageExports";
import type { BoardMeta, CardView } from "../frontend/src/packageExports";

describe("chronikon-frontend package barrel", () => {
  it("exposes the documented runtime exports as callables", () => {
    expect(typeof EmbeddedKanbanBoard).toBe("function");
    expect(typeof toBoardMeta).toBe("function");
    expect(typeof toCardView).toBe("function");
    expect(typeof toCardViews).toBe("function");
    expect(typeof groupCardsByStatus).toBe("function");
    expect(typeof useKanbanCommandClient).toBe("function");
    expect(typeof createKanbanCommandClient).toBe("function");
  });

  it("smoke-renders <EmbeddedKanbanBoard> from an inline fixture (no selection)", () => {
    // Minimal BoardMeta + cards built through the public adapters — exactly
    // how a host translates its own board vocabulary into the Kanban shapes.
    const schema: BoardMeta = toBoardMeta({
      name: "Content",
      statuses: ["todo", "in_progress", "done"],
      previewFields: ["title"],
    });
    const cards: CardView[] = toCardViews([
      { id: "card-1", status: "todo", fields: { title: "Draft the landing page" } },
      { id: "card-2", status: "done", fields: { title: "Ship the changelog" } },
    ]);

    // The adapters must produce the strict public shapes.
    const sample: CardView = toCardView({ id: "card-3", status: "todo" });
    expect(sample.card_id).toBe("card-3");
    expect(groupCardsByStatus(schema, cards).todo.map((c) => c.card_id)).toEqual([
      "card-1",
    ]);

    // Render WITHOUT a selected card: CardDetail (which touches matchMedia /
    // localStorage) is intentionally not mounted, keeping the smoke test on
    // the columns + summaries surface only.
    render(
      <EmbeddedKanbanBoard
        boardName="content"
        schema={schema}
        cards={cards}
      />,
    );

    // A status-column heading renders. "todo" has no underscore, so the
    // <h3> column heading's accessible name is exactly "todo" (the board
    // name <h1> is a different heading), uniquely targeting the column.
    expect(
      screen.getByRole("heading", { name: "todo" }),
    ).toBeInTheDocument();

    // A card title renders (first preview field with a value → the summary
    // title line).
    expect(screen.getByText("Draft the landing page")).toBeInTheDocument();
    expect(screen.getByText("Ship the changelog")).toBeInTheDocument();
  });

  it("publishes ONLY public entry points in package `exports` (no internal paths)", () => {
    // Read the frontend manifest. Vitest runs with cwd = the config root
    // (frontend/, per vitest.config.ts), so the manifest is cwd/package.json.
    const pkgPath = path.resolve(process.cwd(), "package.json");
    const pkg = JSON.parse(readFileSync(pkgPath, "utf-8")) as {
      name?: string;
      exports?: Record<string, unknown>;
    };

    // Guard: we are inspecting the frontend package's own manifest.
    expect(pkg.name).toBe("chronikon-frontend");
    expect(pkg.exports).toBeDefined();
    const keys = Object.keys(pkg.exports ?? {});

    // The package root MUST be exported …
    expect(keys).toContain(".");

    // … and the ONLY other permitted public subpath is the Tailwind preset.
    // Any other key (e.g. "./embed/EmbeddedKanbanBoard",
    // "./src/components/CardDetail") would let consumers reach unstable
    // internals through the package boundary — assert none exist.
    const ALLOWED = new Set([".", "./tailwind.config"]);
    for (const key of keys) {
      expect(ALLOWED.has(key)).toBe(true);
    }

    // Defensive: no exported subpath should resolve into the internal
    // component/embed source tree.
    for (const target of Object.values(pkg.exports ?? {})) {
      if (typeof target === "string") {
        expect(target).not.toMatch(/\/(components|embed)\//);
      }
    }
  });
});
