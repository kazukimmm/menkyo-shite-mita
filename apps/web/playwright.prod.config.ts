import { defineConfig } from "@playwright/test";

// 公開したサイトの確認（make e2e-prod BASE_URL=https://… ADDRESS="…" MUNICIPALITY="…"）。
// 住所は公共の建物（役場など）を使う。スクリーンショットは var/prod-check/ に置く（コミットしない）。
const baseURL = process.env.E2E_BASE_URL;
if (!baseURL) throw new Error("E2E_BASE_URL に公開した URL を入れてください");

export default defineConfig({
  testDir: "e2e-prod",
  outputDir: "../../var/prod-check/test-results",
  timeout: 180_000,
  workers: 1, // 本番に同時の負荷をかけない（負荷は make perf で測る）
  reporter: "list",
  use: {
    baseURL,
    channel: process.env.PW_CHANNEL || "msedge",
    locale: "ja-JP",
  },
  projects: [
    { name: "pc", use: { viewport: { width: 1280, height: 900 } } },
    { name: "phone", use: { viewport: { width: 375, height: 812 }, isMobile: true, hasTouch: true } },
  ],
});
