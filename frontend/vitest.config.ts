import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
import path from "node:path";

// Additive test runner for the frontend SOURCE package. It does NOT touch
// the standalone SPA build (vite.config.ts) or its `build`/`dev` scripts —
// `vitest run` is a separate entry point.
//
// Frontend specs live in the repo-root `tests/` dir alongside the pytest
// suite. `include` is scoped to `.tsx` there so the Python
// test files in the SAME directory are never collected. The `@` → src alias
// mirrors vite.config.ts so the spec can import the barrel + its deep
// component tree exactly as a host would.
const REPO_ROOT = path.resolve(__dirname, "..");

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
      // The spec lives in repo-root tests/ (outside this root), so bare
      // imports from it would resolve against tests/'s (absent) node_modules.
      // Pin the spec's direct deps to frontend/node_modules. Transitive deps
      // (react-dom, @testing-library/dom, …) resolve from within node_modules
      // and need no alias.
      react: path.resolve(__dirname, "node_modules/react"),
      "react-dom": path.resolve(__dirname, "node_modules/react-dom"),
      "@testing-library/react": path.resolve(
        __dirname,
        "node_modules/@testing-library/react",
      ),
      "@testing-library/jest-dom": path.resolve(
        __dirname,
        "node_modules/@testing-library/jest-dom",
      ),
    },
  },
  server: {
    fs: {
      // The spec lives in the repo-root tests/ dir — ABOVE this config's
      // root (frontend/). Grant Vite's dev/transform server read access to
      // the repo root so it can load that file; without this Vite rejects
      // `../tests/*.tsx` with "Does the file exist?".
      allow: [REPO_ROOT],
    },
  },
  test: {
    // Root stays at frontend/ (so node_modules + the React/jsdom deps
    // resolve from here). The spec is reached via the `../tests` glob below.
    environment: "jsdom",
    globals: true,
    setupFiles: [path.resolve(__dirname, "vitest.setup.ts")],
    // Repo-root tests/ holds both this TSX spec and the pytest suite.
    // Match ONLY .tsx so *.py is never picked up.
    include: ["../tests/**/*.test.tsx", "../tests/**/*.tsx"],
  },
});
