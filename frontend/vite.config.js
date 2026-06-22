import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev server proxies API calls to the FastAPI backend so the frontend can use
// same-origin relative paths (no CORS juggling during development).
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5180,
    proxy: {
      "/suggest": "http://127.0.0.1:8099",
      "/search": "http://127.0.0.1:8099",
      "/trending": "http://127.0.0.1:8099",
      "/cache": "http://127.0.0.1:8099",
      "/metrics": "http://127.0.0.1:8099",
    },
  },
});
