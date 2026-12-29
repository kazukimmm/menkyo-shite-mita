import { readFile } from "node:fs/promises";
import { resolve, sep } from "node:path";

import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

// .env はリポジトリのルートに1つだけ置く（VITE_ で始まる値と、問い合わせ先の CONTACT だけが画面に渡る）
const envDir = "../..";

// VITE_API_BASE_URL が空のときは、開発サーバーの /api を手元の API へ中継する。
// docker-compose では API_PROXY_TARGET=http://api:8000 を渡す。
const apiProxyTarget = process.env.API_PROXY_TARGET || "http://127.0.0.1:8000";

// pipeline の成果物（var/storage）を開発サーバーの /pipeline/ で見せる（市町村の地図の GeoJSON など）。
// 例：VITE_MESH_GEOJSON_URL=/pipeline/sample/build/mesh/all.geojson
const pipelineDir = resolve(__dirname, "../../var/storage");

function servePipelineOutputs(): Plugin {
  const handler = async (url: string | undefined, res: import("node:http").ServerResponse, next: () => void) => {
    const path = decodeURIComponent((url ?? "").split("?")[0] ?? "");
    if (!path.startsWith("/pipeline/") || !path.endsWith(".geojson")) return next();
    const file = resolve(pipelineDir, path.slice("/pipeline/".length));
    if (!file.startsWith(pipelineDir + sep)) return next();
    try {
      const body = await readFile(file);
      res.setHeader("Content-Type", "application/geo+json; charset=utf-8");
      res.end(body);
    } catch {
      next();
    }
  };
  return {
    name: "serve-pipeline-outputs",
    configureServer(server) {
      server.middlewares.use((req, res, next) => void handler(req.url, res, next));
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, res, next) => void handler(req.url, res, next));
    },
  };
}

export default defineConfig({
  plugins: [react(), servePipelineOutputs()],
  envDir,
  envPrefix: ["VITE_", "CONTACT"],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: apiProxyTarget,
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ""),
      },
    },
  },
  test: {
    environment: "happy-dom",
    // Playwright（e2e/・e2e-full/）は vitest では動かさない
    exclude: ["e2e/**", "e2e-full/**", "e2e-prod/**", "node_modules/**"],
  },
});
