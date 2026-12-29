import { pathToFileURL } from "node:url";

import { expect, test } from "@playwright/test";

import { accessible, noSideScroll, openDemos, playWeek, skipToResult, todoIsShort } from "./helpers";

const SCREENSHOT = "../../docs/screenshots/result.png";

test("デモボタン → 結果表示 → 内訳を押すと区間が光る", async ({ page }) => {
  await openDemos(page);
  await page.getByRole("link", { name: /坂の上の家/ }).click();

  await skipToResult(page);
  await expect(page.getByText("サンプルデータで表示中").first()).toBeVisible();
  await expect(page.getByText(/時刻表と公示運賃にもとづく目安/).first()).toBeVisible();

  await page.getByRole("button", { name: "地図を開く" }).click();
  // 鍵が空なので地理院地図（MapLibre）。出典「国土地理院」
  const map = page.locator('[data-map-kind="maplibre"]').first();
  await expect(map).toHaveAttribute("data-map-ready", "true");
  await expect(map.getByText("国土地理院")).toBeVisible();

  const taxi = page.getByRole("button", { name: /タクシー代/ });
  await taxi.click();
  await expect(taxi).toHaveAttribute("aria-pressed", "true");
  await expect(map).toHaveAttribute("data-highlighted-legs", /ret-taxi/);

  // 地図のタイル（外部）を待ってから撮る。外の都合で終わらないことがあるので、待つのは10秒まで
  await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {});
  await page.getByRole("heading", { name: /「車なしの1週間」/ }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: SCREENSHOT, fullPage: true });
});

test("山あいの見本の結果では、困るところと、効き目のある次の手がすぐ見える", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const homes = await openDemos(page);
  await noSideScroll(page);
  await homes.last().click();
  await page.getByRole("button", { name: "結果だけ見る" }).click();
  // 「くわしく見る」を開かなくても見える
  await expect(page.locator(".troubles li").first()).toBeVisible();
  await expect(page.locator(".troubles .basis").first()).toBeVisible();
  await expect(page.locator(".try-option").first()).toContainText(/1週間の移動費 [\d,]+円 → [\d,]+円/);
  await noSideScroll(page);
});

test("見本の結果：やること・タクシー代の内訳が出て、スマホの幅でもはみ出さない", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  const links = await openDemos(page);
  const count = await links.count();
  let taxi = 0;
  for (let i = 0; i < count; i += 1) {
    await openDemos(page);
    await links.nth(i).click();
    await skipToResult(page);
    await todoIsShort(page);
    await noSideScroll(page);
    const rides = page.locator(".cost__taxi li");
    if ((await rides.count()) > 0) {
      taxi += 1;
      await expect(rides.first()).toHaveText(/\d+回 × 1回あたり[\d,]+円（約[\d.]+km/);
      await page.screenshot({ path: "../../docs/screenshots/result-phone.png", fullPage: true });
    }
  }
  expect(taxi).toBeGreaterThan(0);
  await page.goto("/#/about");
  await expect(page.locator(".feeds li").first()).toBeVisible();
  // CONTACT が空の画面
  await expect(page.locator(".about")).not.toContainText("問い合わせ先");
  await expect(page.locator(".about")).toContainText("すべて架空です");
  await noSideScroll(page);
});

test("スマホで1週間を体験する：選ぶボタンが画面に収まり、最後に結果が出る", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  await page.goto("/#/demo/home-hill");
  await page.getByRole("button", { name: "1週間を体験する" }).click();
  // 3つの選び方が、動かさなくても全部見えて押せる
  for (const name of [/タクシーを呼ぶ/, /家族に頼む/, /今日はやめる/]) {
    const box = await page.getByRole("button", { name }).boundingBox();
    expect(box!.y + box!.height).toBeLessThanOrEqual(667);
  }
  await page.screenshot({ path: "../../docs/screenshots/play-choice-phone.png" });
  await page.getByRole("button", { name: /タクシーを呼ぶ/ }).click();
  await noSideScroll(page);
  await page.screenshot({ path: "../../docs/screenshots/play-phone.png" });
  await page.goto("/#/");
  await page.goto("/#/demo/home-hill");
  await playWeek(page, /家族に頼む/);
  await noSideScroll(page);
});

test("どの画面にも、アクセシビリティの重大な違反が無い（トップ・入力・予定・体験・結果）", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 667 });
  // 動きの途中の薄い色を拾わないよう、動きを止めて調べる
  await page.emulateMedia({ reducedMotion: "reduce" });
  const next = page.getByRole("button", { name: "次へ" });
  await page.goto("/");
  await expect(page.getByRole("link", { name: "はじめる" })).toBeVisible();
  await accessible(page);
  await page.getByRole("link", { name: "はじめる" }).click();
  await accessible(page);
  await page.getByRole("button", { name: "坂の上の家" }).click();
  await accessible(page);
  await next.click();
  await page.getByRole("button", { name: "月曜日に予定を入れる" }).click();
  await accessible(page);
  // スマホの幅でも、用事の名前がボタンからはみ出さない
  await page.setViewportSize({ width: 360, height: 740 });
  const spill = await page.locator(".chip--tile").evaluateAll((all) => all.filter((e) => e.scrollWidth > e.clientWidth).map((e) => e.textContent));
  expect(spill).toEqual([]);
  await page.getByRole("dialog").screenshot({ path: "../../var/sheet.png" });
  await page.getByRole("button", { name: "この予定を入れる" }).click();
  while (await next.isVisible()) {
    await accessible(page);
    await next.click();
  }
  await accessible(page);
  await page.goto("/#/demo/home-hill");
  await page.getByRole("button", { name: "1週間を体験する" }).click();
  await accessible(page);
  await page.getByRole("button", { name: /タクシーを呼ぶ/ }).click();
  await accessible(page);
  await page.getByRole("button", { name: "結果だけ見る" }).click();
  await expect(page.locator(".verdict")).toBeVisible();
  await accessible(page);
});

test("説明サイト：写真が全部出て、スマホの幅でもはみ出さず、重大な違反が無い", async ({ page }) => {
  await page.goto(pathToFileURL("../../docs/guide/index.html").href);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  for (const width of [375, 800, 1280]) {
    await page.setViewportSize({ width, height: 800 });
    await noSideScroll(page);
    await accessible(page);
  }
  // 画面の外の写真は、見えてから読み込まれる
  for (const img of await page.locator("img").all()) {
    await img.scrollIntoViewIfNeeded();
    await expect.poll(() => img.evaluate((el) => (el as unknown as { naturalWidth: number }).naturalWidth)).toBeGreaterThan(0);
  }
  for (const id of ["use", "good", "data", "stack", "arch"]) await expect(page.locator(`nav a[href="#${id}"]`)).toHaveCount(1);
});

test("行けない用事がある家には、予約の乗合タクシーの案内がいちばん上に出る。全部行ける家には出ない", async ({ page }) => {
  const first = page.locator(".todo > li").first();
  await page.goto("/#/demo/home-hamlet");
  await skipToResult(page);
  await expect(first).toContainText("予約制の乗合タクシー（SAMPLE）が使えるか確かめる");
  await expect(first).toContainText("問い合わせ");
  await page.goto("/#/demo/home-station");
  await skipToResult(page);
  await expect(first).toBeVisible();
  await expect(page.getByText("使えるか確かめる").filter({ hasText: "乗合タクシー" })).toHaveCount(0);
});

test("行き先の長い名前でも、狭いスマホの右へはみ出さない", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 780 });
  await page.goto("/#/input");
  const next = page.getByRole("button", { name: "次へ" });
  await page.locator(".home-list__item").first().click();
  await next.click();
  await page.getByRole("button", { name: /よくある予定を入れてみる/ }).click();
  await next.click();
  const name = page.locator(".place-list__item span").first();
  await name.waitFor();
  await name.evaluate((el) => (el.textContent = "架空町国民健康保険架空中央地区総合診療所附属分院"));
  await noSideScroll(page);
});
