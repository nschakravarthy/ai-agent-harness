import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// `/api/*` is proxied to the backend so the browser only ever talks to the
// dev server — no CORS, and the same relative URLs work behind a reverse proxy
// in production. Inside docker compose, VITE_API_TARGET points at the
// `backend` service instead of localhost.
export default defineConfig(({ mode }) => {
  const env = { ...loadEnv(mode, process.cwd(), ""), ...process.env };
  const target = env.VITE_API_TARGET || "http://localhost:8000";

  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        "/api": { target, changeOrigin: true },
      },
    },
  };
});
