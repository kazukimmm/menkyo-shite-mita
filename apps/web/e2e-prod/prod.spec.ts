import { expect, test, type Page, type TestInfo } from "@playwright/test";

import { fillInput, noSideScroll, openDemos, playWeek, skipToResult, START, todoIsShort } from "../e2e/helpers";

// 公開したサイトで、本物のデータだけで最後まで動くこと。見本（SAMPLE）の帯が一度も出ないこと。
const PLACE = process.env.E2E_PLACE ?? "";
const MUNICIPALITY = process.env.E2E_MUNICIPALITY ?? "";

interface Health {
  status: string;
  region: { uncovered_rail: string | null };
  components: Record<string, { active: string; is_fake: boolean }>;
  datasets: { name: string; is_sample: boolean; count: number | null }[];
  unimplemented: string[];
}

async function shot(page: Page, info: TestInfo, name: string) {
  await page.screenshot({ path: `../../var/prod-check/${info.project.name}-${name}.png`, fullPage: true });
}

const noSampleBanner = (page: Page) => expect(page.getByText(/サンプルデータで表示中|見本の結果/)).toHaveCount(0);

test("全部の部品が本物・実装済み・データあり", async ({ request }) => {
  const res = await request.get("/api/health");
  expect(res.ok()).toBeTruthy();
  const health = (await res.json()) as Health;
  expect(health.status).toBe("ok");
  expect(Object.entries(health.components).filter(([, c]) => c.is_fake).map(([name]) => name)).toEqual([]);
  expect(health.datasets.filter((d) => d.is_sample || d.count === 0).map((d) => d.name)).toEqual([]);
  expect(health.unimplemented).toEqual([]);
});

test("家を選ぶ → 用事 → 結果 → 内訳 → 印刷", async ({ page }, info) => {
  test.skip(!PLACE, "E2E_PLACE が空");
  await fillInput(page, PLACE, MUNICIPALITY);
  await noSampleBanner(page);
  await shot(page, info, "1-input");
  await page.getByRole("button", { name: START }).click();
  await expect(page.getByRole("heading", { name: /「車なしの1週間」/ })).toBeVisible({ timeout: 120_000 });
  await noSampleBanner(page);
  await playWeek(page, /今日はやめる/);
  await noSampleBanner(page);
  await page.getByRole("button", { name: "地図を開く" }).click();
  const map = page.locator("[data-map-kind]").first();
  await expect(map).toHaveAttribute("data-map-kind", "maplibre");
  await page.locator(".cost__lines button[aria-pressed]").first().click();
  await expect(map).toHaveAttribute("data-highlighted-legs", /.+/);
  await noSideScroll(page);
  await shot(page, info, "2-result");
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".print-sheet")).toBeVisible();
});

test("いつも行く所を自分で選ぶと、そこへ行く1週間になる", async ({ page }, info) => {
  test.skip(!PLACE, "E2E_PLACE が空");
  // 1つ目は「おまかせ」。いちばん近い所ではなく、2番目の所を選ぶ
  await fillInput(page, PLACE, MUNICIPALITY);
  for (let i = 0; i < 3; i += 1) await page.getByRole("button", { name: "戻る" }).click();
  const names: string[] = [];
  const question = page.locator("#question");
  while ((await question.innerText()).startsWith("いつも")) {
    const place = page.locator(".place-list__item").nth(2);
    names.push(await place.locator("span").first().innerText());
    await place.click();
    await expect(place).toHaveAttribute("aria-pressed", "true");
    await noSideScroll(page);
    await shot(page, info, `6-place-${names.length}`);
    await page.getByRole("button", { name: "戻る" }).click();
  }
  expect(names.length).toBeGreaterThan(1);
  while (await page.getByRole("button", { name: "次へ" }).isVisible()) await page.getByRole("button", { name: "次へ" }).click();
  await page.getByRole("button", { name: START }).click();
  await skipToResult(page, 120_000);
  for (const name of names) await expect(page.locator("main")).toContainText(name);
});

test("市民センターと老人福祉センターを行き先に選んで、結果まで行ける", async ({ page }) => {
  test.skip(!PLACE, "E2E_PLACE が空");
  const next = page.getByRole("button", { name: "次へ" });
  await page.goto("/#/input");
  if (MUNICIPALITY) await page.getByRole("button", { name: MUNICIPALITY, exact: true }).click();
  await page.getByRole("button", { name: PLACE, exact: true }).click();
  await next.click();
  for (const [day, kind] of [["水曜日", "市民センター・公民館"], ["木曜日", "老人福祉センター"]] as const) {
    await page.getByRole("button", { name: `${day}に予定を入れる` }).click();
    await page.getByRole("dialog").getByRole("button", { name: kind }).click();
    await page.getByRole("button", { name: "この予定を入れる" }).click();
  }
  await next.click();
  const names: string[] = [];
  for (const question of [/市民センターや公民館は？/, /老人福祉センターは？/]) {
    await expect(page.getByRole("heading", { name: question })).toBeVisible();
    const place = page.locator(".place-list__item").nth(1);
    names.push(await place.locator("span").first().innerText());
    await place.click();
    await next.click();
  }
  while (await next.isVisible()) await next.click();
  await page.getByRole("button", { name: START }).click();
  await skipToResult(page, 120_000);
  for (const name of names) await expect(page.locator("main")).toContainText(name);
  await expect(page.locator(".verdict__yen")).toContainText(/この1週間の移動のお金は [\d,]+円/);
  await expect(page.locator("main")).not.toContainText("1か月");
});

test("自治体向けの地図", async ({ page }, info) => {
  await page.goto("/#/area");
  await expect(page.getByRole("heading", { name: "市町村の地区ごとの地図" })).toBeVisible({ timeout: 60_000 });
  await noSampleBanner(page);
  if (MUNICIPALITY) await page.locator("#municipality").selectOption({ label: MUNICIPALITY });
  await expect(page.locator("[data-map-kind]").first()).toBeVisible();
  const counts = await page.locator(".area__table tbody tr td:nth-of-type(1)").allInnerTexts();
  expect(counts.reduce((sum, t) => sum + Number(t), 0)).toBeGreaterThan(0);
  // 開いた直後は色だけ。押した所へ寄ると、地区ごとの印が出る
  const map = page.locator("[data-map-kind]").first();
  const marks = page.locator(".map-marker--mesh");
  await expect(map).toHaveAttribute("data-mesh-labels", "off");
  await expect(marks.first()).toBeHidden();
  await page.waitForTimeout(3000);
  await shot(page, info, "3-area-far");
  await map.click();
  await expect(map).toHaveAttribute("data-mesh-labels", "on");
  await noSideScroll(page);
  await page.waitForTimeout(3000); // 地図の画像が出そろうのを待って撮る
  await shot(page, info, "3-area");
});

test("問い合わせ先が「使っているデータについて」に出て、どの画面からも開ける（CONTACT が空なら失敗）", async ({ page }) => {
  for (const hash of ["#/", "#/input", "#/area"]) {
    await page.goto(`/${hash}`);
    await expect(page.locator(".footer").getByRole("link", { name: "使っているデータについて" })).toBeVisible();
  }
  await page.goto("/#/about");
  await expect(page.locator(".about .contact a"), "応募規約24。.env の CONTACT を入れて、画面をビルドし直してください").toBeVisible();
});

test("見本の住所の結果：やること・タクシー代・鉄道の注記", async ({ page, request }, info) => {
  const health = (await (await request.get("/api/health")).json()) as Health;
  const { demos } = (await (await request.get("/api/demos")).json()) as { demos: { ready: boolean }[] };
  expect(demos.length).toBeGreaterThan(0);
  expect(demos.every((d) => d.ready), "見本の結果が、いまの版で計算されていない（make precompute-demos）").toBe(true);
  const links = await openDemos(page);
  const count = await links.count();
  for (let i = 0; i < count; i += 1) {
    await openDemos(page);
    const answered = page.waitForResponse((r) => r.url().endsWith("/api/rehearsal"));
    await links.nth(i).click();
    const result = (await (await answered).json()) as {
      week_cost: { taxi: { rides: unknown[]; estimated_trips: number }; high_cost: { reason: string | null } };
    };
    await skipToResult(page);
    await todoIsShort(page);
    const { taxi, high_cost: high } = result.week_cost;
    await expect(page.locator(".cost__taxi li")).toHaveCount(taxi.rides.length);
    await expect(page.getByText(/一部は道のりが分からず概算です/)).toHaveCount(taxi.estimated_trips > 0 ? 1 : 0);
    await expect(page.locator(".cost__reason")).toHaveCount(high.reason ? 1 : 0);
    await expect(page.getByText(/鉄道は計算に含まれていません/)).toHaveCount(health.region.uncovered_rail ? 1 : 0);
    await noSideScroll(page);
    await page.waitForTimeout(1500); // 地図の画像を待って撮る
    await shot(page, info, `4-demo-${i + 1}`);
  }
});

test("「バスや列車に合わせる案」を押すと、書いてあるとおりの結果がすぐ出る", async ({ page, request }) => {
  const { demos } = (await (await request.get("/api/demos")).json()) as { demos: { home_id: string; outcome: { reachable: number; total: number } }[] };
  const home = demos.find((d) => d.outcome.reachable < d.outcome.total);
  test.skip(!home, "見本の家が、どこも全部行ける");
  await page.goto(`/#/demo/${home!.home_id}`);
  await page.getByRole("button", { name: "結果だけ見る" }).click();
  const option = page.locator(".try-option").first();
  // 何曜日の、何時の便に乗るかが書いてある。家族やタクシーに頼む案は出さない
  await expect(option).toContainText(/\d{2}:\d{2}発の(バス|列車)/);
  await expect(page.locator(".try-options")).not.toContainText(/家族|タクシー|まとめて/);
  const promised = /1週間の移動費 [\d,]+円 → ([\d,]+円)/.exec(await option.innerText())![1]!;
  await option.click();
  // 前もって計算してあるので、待たせない
  await expect(page.locator(".compare")).toContainText(promised, { timeout: 5_000 });
  await noSideScroll(page);
  await page.getByRole("button", { name: "元に戻す" }).click();
  await expect(page.locator(".compare")).toHaveCount(0);
});

test("期限切れの時刻表は、データ一覧に「対象外」と書かれ、結果には出ない", async ({ page, request }, info) => {
  const { feeds } = (await (await request.get("/api/feeds")).json()) as { feeds: { name: string; status: string }[] };
  const expired = feeds.filter((f) => f.status === "expired").map((f) => f.name);
  await page.goto("/#/about");
  await expect(page.locator(".feeds li")).toHaveCount(feeds.length);
  // 本物のデータを「架空」と書かない
  await expect(page.locator("body")).not.toContainText("架空");
  await expect(page.locator(".feeds li", { hasText: "対象外（時刻表の期限切れ）" })).toHaveCount(expired.length);
  await noSideScroll(page);
  await shot(page, info, "5-about");
  const { demos } = (await (await request.get("/api/demos")).json()) as { demos: { request: unknown }[] };
  for (const demo of demos) {
    const text = await (await request.post("/api/rehearsal", { data: demo.request })).text();
    for (const name of expired) expect(text.includes(name), name).toBe(false);
  }
});
