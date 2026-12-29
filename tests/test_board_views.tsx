import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { EmbeddedKanbanBoard, toBoardMeta, toCardViews } from "../frontend/src/packageExports";
import { groupColumnCards } from "../frontend/src/embed/boardViews";
import type { BoardPresentation } from "../frontend/src/types";
import { api } from "../frontend/src/api/client";

const presentation: BoardPresentation = {
  default_view: "labels", views: [
    { id: "board", label: "Board", layout: "kanban", sort_by: "updated_at", sort_direction: "desc" },
    { id: "labels", label: "Done by label", layout: "kanban", sort_by: "updated_at", sort_direction: "desc",
      columns: { done: { group_by: "labels", group_order: "asc", empty_label: "Unlabeled" } } },
  ],
};
const schema = toBoardMeta({ name: "x", statuses: ["inbox", "done"], previewFields: ["title"], presentation });
const cards = toCardViews([
  { id: "one", number: "X-001", status: "done", fields: { title: "Shared source", labels: ["content:ideas", "design:style", "design:style"] } },
  { id: "two", status: "done", fields: { title: "No labels", labels: [] } },
  { id: "three", status: "inbox", fields: { title: "New source", labels: ["content:ideas"] } },
]);
beforeEach(() => window.localStorage.clear());
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe("reusable Python-declared views", () => {
  it("uses shared defaults, repeats one source across labels, and keeps other columns flat", () => {
    const select = vi.fn();
    render(<EmbeddedKanbanBoard boardName="x" schema={schema} cards={cards} onCardSelect={select} />);
    expect(screen.getByLabelText("Board view")).toHaveValue("labels");
    expect(screen.getAllByText("Shared source")).toHaveLength(2);
    expect(screen.getAllByText("New source")).toHaveLength(1);
    const group = screen.getByRole("region", { name: "design:style" });
    fireEvent.click(within(group).getByText("Shared source"));
    expect(select).toHaveBeenCalledWith("X-001");
    expect(screen.getByRole("region", { name: "Unlabeled" })).toHaveTextContent("No labels");
    expect(screen.getByText("v1 · 3 cards")).toBeInTheDocument();
    expect(cards[0].fields?.labels).toEqual(["content:ideas", "design:style", "design:style"]);
  });

  it("persists view and collapsed groups, isolates boards, and restores the code default", () => {
    const props = { boardName: "x", schema, cards };
    const first = render(<EmbeddedKanbanBoard {...props} />);
    fireEvent.click(within(screen.getByRole("region", { name: "design:style" })).getByRole("button", { expanded: true }));
    expect(screen.getAllByText("Shared source")).toHaveLength(1);
    fireEvent.change(screen.getByLabelText("Board view"), { target: { value: "board" } });
    first.unmount();
    const second = render(<EmbeddedKanbanBoard {...props} />);
    expect(screen.getByLabelText("Board view")).toHaveValue("board");
    fireEvent.change(screen.getByLabelText("Board view"), { target: { value: "labels" } });
    expect(screen.getAllByText("Shared source")).toHaveLength(1);
    second.rerender(<EmbeddedKanbanBoard {...props} boardName="another" />);
    expect(screen.getByLabelText("Board view")).toHaveValue("labels");
    expect(screen.getAllByText("Shared source")).toHaveLength(2);
    second.rerender(<EmbeddedKanbanBoard {...props} />);
    fireEvent.click(screen.getByRole("button", { name: "Use board default" }));
    expect(screen.getAllByText("Shared source")).toHaveLength(2);
  });

  it("handles corrupt/removed local views and unavailable storage without breaking switching", () => {
    window.localStorage.setItem("kanban.views.v1:default:x", '{"view":"removed","collapsed":42}');
    const write = vi.spyOn(Object.getPrototypeOf(window.localStorage), "setItem").mockImplementation(() => { throw new Error("blocked"); });
    render(<EmbeddedKanbanBoard boardName="x" schema={schema} cards={cards} />);
    expect(screen.getByLabelText("Board view")).toHaveValue("labels");
    fireEvent.change(screen.getByLabelText("Board view"), { target: { value: "board" } });
    expect(screen.getByLabelText("Board view")).toHaveValue("board");
    expect(write).toHaveBeenCalled();
  });

  it("retains legacy plain rendering and supports scalar groups with a separate empty bucket", () => {
    const plain = toBoardMeta({ name: "invoice", statuses: ["inbox", "done"], previewFields: ["title"] });
    render(<EmbeddedKanbanBoard boardName="invoice" schema={plain} cards={cards} />);
    expect(screen.queryByLabelText("Board view")).not.toBeInTheDocument();
    expect(screen.getAllByText("Shared source")).toHaveLength(1);
    const values = toCardViews([false, 0, "Unlabeled", null].map((tag, i) => ({ id: String(i), status: "done", fields: { tag } })));
    const groups = groupColumnCards(values, { group_by: "tag", group_order: "asc", empty_label: "Unlabeled" });
    expect(groups).toHaveLength(4);
    expect(groups.at(-1)?.key).toBe("empty");
  });

  it("loads beyond the API page limit so groups do not silently omit older cards", async () => {
    const first = Array.from({ length: 1000 }, (_, i) => ({ ...cards[0], card_id: String(i) }));
    const fetcher = vi.fn().mockResolvedValueOnce({ ok: true, json: async () => first })
      .mockResolvedValueOnce({ ok: true, json: async () => [{ ...cards[0], card_id: "last" }] });
    vi.stubGlobal("fetch", fetcher);
    const loaded = await api.listCards("x");
    expect(loaded).toHaveLength(1001);
    expect(loaded.at(-1)?.card_id).toBe("last");
    expect(fetcher.mock.calls[1][0]).toContain("offset=1000");
  });
});
