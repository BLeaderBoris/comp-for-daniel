/// <reference types="vitest" />
import path from "node:path";
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

// In production the app calls /api on its own origin and CloudFront forwards
// it to API Gateway, adding the API key. Locally, the dev server plays that
// role: it proxies /api to API_PROXY_TARGET and attaches API_KEY server-side,
// so the key never ends up in the bundle. Set both in frontend/.env.local.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "");
  const target = env.API_PROXY_TARGET; // e.g. https://abc123.execute-api.eu-west-1.amazonaws.com/prod
  return {
    plugins: [react()],
    resolve: { alias: { "@": path.resolve(__dirname, "src") } },
    server: {
      port: 5173,
      proxy: target
        ? {
            // AI interview owner-answer page: the public (no login) API Gateway resource keeps its path.
            "/api-public": {
              target,
              changeOrigin: true,
              headers: (env.API_KEY ? { "x-api-key": env.API_KEY } : {}) as Record<string, string>,
            },
            "/api": {
              target,
              changeOrigin: true,
              rewrite: (p) => p.replace(/^\/api/, ""),
              headers: (env.API_KEY ? { "x-api-key": env.API_KEY } : {}) as Record<string, string>,
            },
          }
        : undefined,
    },
    build: {
      sourcemap: false,
      target: "es2020",
      rollupOptions: {
        output: {
          // Long-lived vendor chunks: app deploys don't bust the framework cache.
          manualChunks: {
            react: ["react", "react-dom", "react-router-dom", "@tanstack/react-query"],
            ui: [
              "@radix-ui/react-dialog",
              "@radix-ui/react-alert-dialog",
              "@radix-ui/react-tooltip",
              "@radix-ui/react-select",
              "sonner",
            ],
            markdown: ["react-markdown", "remark-gfm", "rehype-highlight"],
          },
        },
      },
    },
    test: {
      environment: "jsdom",
      globals: true,
      setupFiles: ["./src/test/setup.ts"],
      // The AI Initiative tab talks to the in-browser mock in tests (the real API is the default in builds).
      env: { VITE_INTERVIEW_MOCK: "1" },
    },
  };
});
