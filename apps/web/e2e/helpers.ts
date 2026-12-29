import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

/** 「返す前にやること」を、はじめから見せる数の上限 */
export const MAX_TODO = 6;

/** 横にはみ出さない（スマホで横に動かさなくてよい） */
export async function noSideScroll(page: Page) {
  const over = await page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth");
  expect(over).toBeLessThanOrEqual(1);
}

/** アクセシビリティ：重大・深刻な違反が無いこと */
export async function accessible(page: Page) {
  const axe = await new AxeBuilder({ page }).exclude(".maplibregl-canvas").analyze();
  const serious = axe.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(serious.map((v) => `${v.id}: ${v.help}（${v.nodes.map((n) => n.target.join(" ")).join(" / ")}）`)).toEqual([]);
}

/** 見えている「やること」は 6 件以下で、どれにも出た理由がある。残りは折りたたむ */
export async function todoIsShort(page: Page) {
  const items = page.locator(".todo > li:visible");
  await expect(items.first()).toBeVisible();
  const count = await items.count();
  expect(count).toBeLessThanOrEqual(MAX_TODO);
  await expect(page.locator(".todo > li:visible .todo__reason")).toHaveCount(count);
}

/** 入力の画面を、文字を打たずに進める（予定は「よくある予定」、条件ははじめから入っているもの）。town は選べる市町村が2つ以上のとき */
export async function fillInput(page: Page, place: string, town?: string) {
  const next = page.getByRole("button", { name: "次へ" });
  await page.goto("/#/input");
  if (town) await page.getByRole("button", { name: town, exact: true }).click();
  const home = page.getByRole("button", { name: place, exact: true });
  await home.click();
  await expect(home).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("textbox")).toHaveCount(0);
  await next.click();
  // 予定は空から始まる
  await expect(page.locator(".plan-item")).toHaveCount(0);
  await page.getByRole("button", { name: /よくある予定を入れてみる/ }).click();
  await expect(page.locator(".plan-item").first()).toBeVisible();
  await next.click();
  // 予定に入れた種類ごとに「いつも行く所」を聞く。打たずに「次へ」だけで進める
  const walk = page.getByRole("heading", { name: "どのくらい歩けますか？" });
  for (let i = 0; i < 5 && !(await walk.isVisible()); i += 1) {
    await expect(page.getByRole("heading", { name: /^いつも/ })).toBeVisible();
    await next.click();
  }
  await next.click();
  await next.click();
}
export const START = "免許を返してみる";

/** トップの「見本の結果をすぐ見る」を開いて、見本のリンクを返す */
export async function openDemos(page: Page) {
  await page.goto("/#/");
  const summary = page.getByText("見本の結果をすぐ見る");
  await summary.waitFor();
  const links = page.locator(".demo-button");
  if (!(await links.first().isVisible())) await summary.click();
  await links.first().waitFor();
  return links;
}

/** 結果の「くわしく見る」を開く */
async function openMore(page: Page) {
  await page.getByText("くわしく見る", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "1週間のようす" })).toBeVisible();
}

/** 体験をとばして、結果を出す */
export async function skipToResult(page: Page, timeout = 15_000) {
  await expect(page.getByRole("heading", { name: /「車なしの1週間」/ })).toBeVisible({ timeout });
  await page.getByRole("button", { name: "結果だけ見る" }).click();
  await expect(page.locator(".verdict")).toBeVisible();
  await openMore(page);
}

/** 1週間を最後まで体験する。バスで行けない日は choice を選ぶ */
export async function playWeek(page: Page, choice: RegExp) {
  await page.getByRole("button", { name: "1週間を体験する" }).click();
  const option = page.getByRole("button", { name: choice });
  const forward = page.locator(".play .bottom-bar .button--primary");
  for (let i = 0; i < 200; i += 1) {
    await expect(option.or(forward).first()).toBeVisible();
    if (await option.isVisible()) await option.click();
    else {
      const end = (await forward.innerText()) === "結果を見る";
      await forward.click();
      if (end) break;
    }
  }
  await expect(page.locator(".played")).toBeVisible();
  await openMore(page);
}
