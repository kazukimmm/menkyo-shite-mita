import { expect, test } from "@playwright/test";

import { accessible, fillInput, openDemos, skipToResult, START, todoIsShort } from "../e2e/helpers";

// 結合テスト：家を選ぶ → 用事 → 結果 → 内訳タップ → 印刷画面。結果画面でアクセシビリティも確かめる。
// 架空町の見本の住所（SAMPLE）を使う。API は本物の OTP（架空町のグラフ）で計算する。

test("API は本物の OTP で計算する状態", async ({ request }) => {
  const res = await request.get("/api/health");
  expect(res.ok()).toBeTruthy();
  const health = (await res.json()) as { components: { routing: { active: string } } };
  expect(health.components.routing.active).toBe("otp");
});

test("家を選ぶ → 用事 → 結果 → 内訳 → 印刷", async ({ page }) => {
  await fillInput(page, "坂の上の家");
  await page.getByRole("button", { name: START }).click();
  await skipToResult(page, 60_000);
  // 計算した結果（見本の結果ではない）
  await expect(page.getByText(/見本の結果/)).toHaveCount(0);

  await todoIsShort(page);

  await accessible(page);

  // 内訳を押すと地図の区間が光る
  const item = page.locator(".cost__lines button[aria-pressed]").first();
  await item.click();
  await expect(item).toHaveAttribute("aria-pressed", "true");
  const map = page.locator("[data-map-kind]").first();
  await expect(map).toHaveAttribute("data-highlighted-legs", /.+/);

  // 印刷：ボタンで印刷を呼び、印刷用の表示では本人用の1枚だけが見える
  // （この設定は DOM の型を持たないので、ページの中の window は globalThis として扱う）
  type PrintSpy = { printed: number; print: () => void };
  await page.evaluate(() => {
    const w = globalThis as unknown as PrintSpy;
    w.printed = 0;
    w.print = () => {
      w.printed += 1;
    };
  });
  await page.getByRole("button", { name: /本人用に印刷する/ }).click();
  expect(await page.evaluate(() => (globalThis as unknown as PrintSpy).printed)).toBe(1);
  await page.emulateMedia({ media: "print" });
  await expect(page.locator(".print-sheet")).toBeVisible();
  await expect(page.getByRole("button", { name: /本人用に印刷する/ })).toBeHidden();
});

test("問い合わせ先が「使っているデータについて」にリンクで出る", async ({ page }) => {
  // 本番の組み立て（deploy/e2e.env に CONTACT がある）のときだけ
  test.skip(!process.env.E2E_EXPECT_CONTACT, "CONTACT を入れていない起動");
  await page.goto("/");
  await page.getByRole("link", { name: "使っているデータについて" }).click();
  await expect(page.locator(".about .contact a")).toBeVisible();
});

test("自分で決めた曜日と時刻の予定が、そのとおりに計算される", async ({ page }) => {
  await fillInput(page, "坂の上の家");
  for (let i = 0; i < 3; i += 1) await page.getByRole("button", { name: "戻る" }).click();
  await page.locator(".plan-item").first().waitFor();
  await page.getByRole("button", { name: "水曜日に予定を入れる" }).click();
  const sheet = page.getByRole("dialog");
  await sheet.getByRole("button", { name: "買い物" }).click();
  await sheet.getByText("くわしく決める").click();
  await sheet.getByRole("button", { name: "時刻を決める" }).click();
  await sheet.getByLabel("始まる時刻").fill("10:30");
  await sheet.getByRole("button", { name: "この予定を入れる" }).click();
  for (let i = 0; i < 3; i += 1) await page.getByRole("button", { name: "次へ" }).click();
  await page.getByRole("button", { name: START }).click();
  await skipToResult(page, 60_000);
  const wednesday = page.locator(".timetable tr", { has: page.locator(".timetable__weekday", { hasText: "水" }) });
  await expect(wednesday.locator(".visit")).toHaveText(/10:30〜.*買い物/);
});

test("見本の住所を選ぶと、1秒以内に結果が出る（歩ける距離を変えても）", async ({ page }) => {
  // 前もって計算した結果は、データの版（compose.prod.yml で起動したとき）にだけ入っている
  test.skip(!process.env.E2E_BASE_URL, "データの版を使わない起動");
  const LIMIT_MS = 1000;
  const heading = page.getByRole("heading", { name: /「車なしの1週間」/ });
  const count = await (await openDemos(page)).count();
  for (let i = 0; i < count; i += 1) {
    const link = (await openDemos(page)).nth(i);
    const start = Date.now();
    await link.click();
    await expect(heading).toBeVisible({ timeout: LIMIT_MS });
    expect(Date.now() - start).toBeLessThan(LIMIT_MS);
  }
  await skipToResult(page);
  const answered = page.waitForResponse((r) => r.url().endsWith("/api/rehearsal"));
  const start = Date.now();
  await page.getByLabel("歩ける距離").selectOption("1500");
  expect((await answered).ok()).toBeTruthy();
  expect(Date.now() - start).toBeLessThan(LIMIT_MS);
});

test("自由入力で、順番待ちと進み具合が出て、最後に結果が出る", async ({ page, request }) => {
  // 毎回ちがう歩ける距離にして、前の結果が使い回されないようにする
  const base = 2000 + Math.floor(Math.random() * 900);
  const input = (extra: number) => ({
    home: { lat: 0, lon: 0 },
    errands: [
      { category: "hospital", times_per_week: 1 },
      { category: "supermarket", times_per_week: 2 },
      { category: "clinic", times_per_week: 1 },
    ],
    walk: { max_meters: base + extra },
    age_group: "75_84",
  });
  const found = await request.get("/api/geocode", { params: { q: "坂上3-5" } });
  const { candidates } = (await found.json()) as { candidates: { lat: number; lon: number }[] };
  const home = { lat: candidates[0]!.lat, lon: candidates[0]!.lon };

  await fillInput(page, "坂の上の家");
  await page.route("**/api/rehearsal/jobs", (route) => {
    const body = route.request().postDataJSON() as ReturnType<typeof input>;
    return route.continue({ postData: { ...body, walk: { max_meters: base } } });
  });

  // 先に来た人たち（10件）で列を作ってから、画面で始める
  const others = await Promise.all(
    Array.from({ length: 10 }, (_, i) =>
      request.post("/api/rehearsal/jobs", { data: { ...input(i + 1), home } }),
    ),
  );
  expect(others.map((r) => r.status())).toEqual(others.map(() => 202));
  await page.getByRole("button", { name: START }).click();
  await expect(page.getByText(/順番待ち \d+番目/)).toBeVisible();
  await expect(page.getByRole("progressbar", { name: "計算の進み具合" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /「車なしの1週間」/ })).toBeVisible({ timeout: 100_000 });
});
