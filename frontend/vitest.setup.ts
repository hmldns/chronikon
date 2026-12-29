// jsdom test setup for the package-export tests.
//
// 1. Registers `@testing-library/jest-dom` matchers (toBeInTheDocument, …).
// 2. Stubs `window.matchMedia`, which jsdom does not implement. The embedded
//    board's CardDetail pane reads it (and localStorage) on mount; the export
//    smoke test deliberately renders WITHOUT a selected card so CardDetail is
//    never mounted, but stubbing matchMedia keeps the environment honest for
//    any future test that does exercise it.
import "@testing-library/jest-dom/vitest";

// Node 25's global Web Storage placeholder can shadow jsdom's real per-origin
// storage in Vitest 3. Use the test browser's implementation, not a hand-made mock.
const testBrowser = (globalThis as unknown as { jsdom?: { window: Window } }).jsdom;
if (testBrowser) {
  Object.defineProperty(window, "localStorage", { configurable: true, value: testBrowser.window.localStorage });
}

if (typeof window !== "undefined" && !window.matchMedia) {
  window.matchMedia = (query: string): MediaQueryList =>
    ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => {},
      removeListener: () => {},
      addEventListener: () => {},
      removeEventListener: () => {},
      dispatchEvent: () => false,
    }) as unknown as MediaQueryList;
}
