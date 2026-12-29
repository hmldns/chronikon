// CardSummary uniform-layout test.
//
// Proves the structural invariants that keep Kanban cards equal-height down a
// column (so a board reads as a tidy grid, not a ragged stack):
//
//   1. the title always renders (via FitText's fixed-height box), and
//   2. EVERY non-title preview field reserves a row — a card missing a value
//      shows a placeholder ("—") instead of collapsing the row, so it stays the
//      same height as a card that has the value.
//
// jsdom doesn't lay out, so we assert the DOM structure that produces equal
// height rather than measuring pixels. Run by Vitest (frontend/vitest.config.ts),
// matched by the `../tests/**/*.tsx` glob.
import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

import { CardSummary } from "../frontend/src/components/CardSummary";
import { toCardView } from "../frontend/src/packageExports";

describe("CardSummary uniform layout", () => {
  // Two preview fields: `title` is the pinned title slot, `owner` is the one
  // reserved value row.
  const previewFields = ["title", "owner"];

  it("renders the title and a row for each populated preview field", () => {
    const card = toCardView({
      id: "c1",
      status: "todo",
      fields: { title: "Write the launch brief", owner: "alice" },
    });
    render(
      <CardSummary card={card} previewFields={previewFields} active={false} onClick={() => {}} />,
    );
    expect(screen.getByText("Write the launch brief")).toBeInTheDocument();
    expect(screen.getByText("owner:")).toBeInTheDocument();
    expect(screen.getByText("alice")).toBeInTheDocument();
  });

  it("reserves an empty field's row with a placeholder so cards stay equal-height", () => {
    // Same schema, but `owner` is absent. The row must still render — label +
    // a "—" placeholder — so this card is as tall as one that has an owner.
    const card = toCardView({
      id: "c2",
      status: "todo",
      fields: { title: "No owner assigned yet" },
    });
    render(
      <CardSummary card={card} previewFields={previewFields} active={false} onClick={() => {}} />,
    );
    expect(screen.getByText("No owner assigned yet")).toBeInTheDocument();
    expect(screen.getByText("owner:")).toBeInTheDocument(); // row label still present
    expect(screen.getByText("—")).toBeInTheDocument(); // placeholder fills the value
  });
});
