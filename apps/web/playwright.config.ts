import { defineConfig } from "@playwright/test";

// 画面の通しテスト。デモモード（VITE_API_BASE_URL も地図の鍵も空）で、地理院地図を使って動かす。
// ブラウザはこの PC に入っている Microsoft Edge を使う（PW_CHANNEL で chrome などに変えられる）。
const port = 5180;

export default defineConfig({
  testDir: "e2e",
  timeout: 60_000,
  reporter: "list",
  use: {
    baseURL: `http://127.0.0.1:${port}`,
    channel: process.env.PW_CHANNEL || "msedge",
    viewport: { width: 1280, height: 900 },
    locale: "ja-JP",
  },
  webServer: {
    command: `npx vite --port ${port} --strictPort --host 127.0.0.1 --bypass-lock`,
    url: `http://127.0.0.1:${port}`,
    reuseExistingServer: false,
    env: { CONTACT: "", VITE_API_BASE_URL: "", VITE_GOOGLE_MAPS_API_KEY: "", VITE_GOOGLE_MAP_ID: "", VITE_MESH_GEOJSON_URL: "" },
    timeout: 120_000,
  },
});
