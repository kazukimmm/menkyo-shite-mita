import { defineConfig } from "@playwright/test";

// 結合テスト：本物の OTP（架空町）・API・画面をつないで通す（make e2e-full）。
// - E2E_BASE_URL があれば、すでに動いている画面を使う（docker compose の web など。CI はこちら）
// - 無ければ、ここで API（ROUTING_ENGINE=otp）と画面（/api を API へ中継）を起動する。
//   OTP は先に起動しておく（make otp-build-sample → make otp-up。OTP_URL、既定 http://localhost:8080）
const external = process.env.E2E_BASE_URL;
const webPort = 5182;
const apiPort = 8010;
const otpUrl = process.env.OTP_URL || "http://localhost:8080";

export default defineConfig({
  testDir: "e2e-full",
  timeout: 120_000,
  reporter: "list",
  use: {
    baseURL: external || `http://127.0.0.1:${webPort}`,
    channel: process.env.PW_CHANNEL || "msedge",
    viewport: { width: 1280, height: 900 },
    locale: "ja-JP",
  },
  webServer: external
    ? undefined
    : [
        {
          command: `uv run uvicorn rehearsal.main:app --host 127.0.0.1 --port ${apiPort} --app-dir services/api/src`,
          cwd: "../..",
          url: `http://127.0.0.1:${apiPort}/health`,
          reuseExistingServer: false,
          env: { ROUTING_ENGINE: "otp", OTP_URL: otpUrl, DATA_MODE: "fixture", GEOCODER: "fixture", RESULT_CACHE: "none" },
          timeout: 120_000,
        },
        {
          command: `npx vite --port ${webPort} --strictPort --host 127.0.0.1 --bypass-lock`,
          url: `http://127.0.0.1:${webPort}`,
          reuseExistingServer: false,
          env: {
            VITE_API_BASE_URL: "/api",
            API_PROXY_TARGET: `http://127.0.0.1:${apiPort}`,
            VITE_GOOGLE_MAPS_API_KEY: "",
            VITE_GOOGLE_MAP_ID: "",
            VITE_MESH_GEOJSON_URL: "",
          },
          timeout: 120_000,
        },
      ],
});
