import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import path from "node:path";

const BACKEND = process.env.VITE_BACKEND_URL || "http://localhost:8765";

export default defineConfig({
  plugins: [react()],
  resolve: {
    alias: {
      "@": path.resolve(__dirname, "src"),
    },
  },
  server: {
    host: "0.0.0.0",
    port: Number(process.env.VITE_DEV_PORT || 4321),
    strictPort: true,
    // Proxy /api → backend during dev so the SPA can hit relative URLs
    // and CORS isn't a concern.
    proxy: {
      "/api": { target: BACKEND, changeOrigin: true },
    },
  },
  build: {
    outDir: "dist",
    // The built SPA gets copied into ../src/kanban_backend/static/ by
    // `make rebuild-frontend`; the FastAPI app then serves it at /.
    assetsDir: "static",
  },
});
