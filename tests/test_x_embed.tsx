import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { XPostEmbed } from "../frontend/src/components/XPostEmbed";
import { loadXWidgets, xPostReference } from "../frontend/src/lib/xEmbed";
import { EmbeddedKanbanBoard, toBoardMeta, toCardView } from "../frontend/src/packageExports";

vi.mock("../frontend/src/lib/xEmbed", async (original) => ({
  ...await original<typeof import("../frontend/src/lib/xEmbed")>(), loadXWidgets: vi.fn(),
}));
const loader = vi.mocked(loadXWidgets);
beforeEach(() => loader.mockReset());
afterEach(() => cleanup());

describe("native X property renderer", () => {
  it.each(["https://x.com/alice/status/123?s=20", "https://twitter.com/alice/status/123/video/1", "https://x.com/i/web/status/123", "123"])("accepts a regular link or post ID: %s", value => {
    expect(xPostReference(value)?.id).toBe("123");
  });
  it.each(["javascript:alert(1)", "https://x.com.evil/status/123", "https://evil@x.com/alice/status/123", "https://x.com/alice", "<script>bad</script>", "http://x.com/alice/status/123"])("does not embed an invalid reference: %s", value => {
    expect(xPostReference(value)).toBeNull();
    render(<XPostEmbed value={value} />);
    expect(loader).not.toHaveBeenCalled();
  });
  it("loads only the configured selected detail, retains the original link, and requests DNT", async () => {
    const createTweet = vi.fn(async () => document.createElement("iframe"));
    loader.mockResolvedValue({ createTweet });
    const schema = toBoardMeta({ name: "embed-test", statuses: ["done"], previewFields: ["title"],
      presentation: { fields: { source_url: { renderer: "x_post", theme: "dark", label: "X post" } } } });
    const card = toCardView({ id: "embed-fixture", number: "X-123", status: "done", fields: { title: "A source", source_url: "https://x.com/alice/status/123" } });
    const getCard = vi.fn(async () => ({ state: card, events: [] }));
    const result = render(<EmbeddedKanbanBoard boardName="embed-test" schema={schema} cards={[card]} getCard={getCard} />);
    expect(loader).not.toHaveBeenCalled();
    result.rerender(<EmbeddedKanbanBoard boardName="embed-test" schema={schema} cards={[card]} getCard={getCard} selectedCardId="X-123" />);
    await waitFor(() => expect(createTweet).toHaveBeenCalledTimes(1));
    expect(createTweet.mock.calls[0]).toEqual(["123", expect.any(HTMLElement), expect.objectContaining({ dnt: true, theme: "dark" })]);
    expect(screen.getByRole("link", { name: "Open post on X ↗" })).toHaveAttribute("href", card.fields?.source_url);
  });
  it("shows a recoverable fallback for an unavailable post", async () => {
    loader.mockResolvedValue({ createTweet: vi.fn().mockResolvedValue(undefined) });
    render(<XPostEmbed value="https://x.com/alice/status/123" />);
    await screen.findByRole("button", { name: "Retry embed" });
    expect(screen.getByRole("link", { name: "Open post on X ↗" })).toBeInTheDocument();
    loader.mockResolvedValue({ createTweet: vi.fn().mockResolvedValue(document.createElement("iframe")) });
    fireEvent.click(screen.getByRole("button", { name: "Retry embed" }));
    await waitFor(() => expect(screen.queryByRole("button", { name: "Retry embed" })).not.toBeInTheDocument());
  });
  it("detaches the prior post when switching cards while X is still loading", async () => {
    const targets: HTMLElement[] = [];
    const resolve: Array<(element: HTMLElement) => void> = [];
    const createTweet = vi.fn((_id: string, target: HTMLElement) => {
      targets.push(target);
      return new Promise<HTMLElement>(r => resolve.push(r));
    });
    loader.mockResolvedValue({ createTweet });
    const result = render(<XPostEmbed value="123" />);
    await waitFor(() => expect(targets).toHaveLength(1));
    result.rerender(<XPostEmbed value="456" />);
    await waitFor(() => expect(targets).toHaveLength(2));
    expect(targets[0].isConnected).toBe(false);
    targets[0].textContent = "Stale tweet";
    resolve[0](targets[0]);
    resolve[1](targets[1]);
    await waitFor(() => expect(screen.queryByRole("status")).not.toBeInTheDocument());
    expect(screen.queryByText("Stale tweet")).not.toBeInTheDocument();
  });
});
