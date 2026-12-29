// 説明サイト（docs/guide）の写真を撮り直す。本物のデータで動いている画面が要る。
//   E2E_BASE_URL=http://127.0.0.1:8088 E2E_MUNICIPALITY=<市町村> E2E_PLACE=<見本の家> node scripts/guide-shots.mjs
import process from "node:process";

import { chromium } from "@playwright/test";

const { E2E_BASE_URL: base, E2E_MUNICIPALITY: town, E2E_PLACE: place, PW_CHANNEL: channel = "msedge" } = process.env;
if (!base || !town || !place) throw new Error("E2E_BASE_URL・E2E_MUNICIPALITY・E2E_PLACE を入れてください");

const browser = await chromium.launch({ channel });
const phone = await browser.newPage({ viewport: { width: 390, height: 780 }, deviceScaleFactor: 2, locale: "ja-JP" });
const shot = async (page, name) => {
  await page.waitForTimeout(600);
  await page.screenshot({ path: `../../docs/guide/img/${name}.jpg`, type: "jpeg", quality: 78 });
};
/** 見せたい所を、画面の上から少し空けて置く */
const at = async (locator) => {
  await locator.first().waitFor();
  await locator.first().evaluate((el) => el.ownerDocument.defaultView.scrollBy(0, el.getBoundingClientRect().top - 12));
};
const press = (name) => phone.getByRole("button", { name, exact: true }).click();

// 入力
await phone.goto(`${base}/#/`);
await phone.locator(".how").waitFor();
await shot(phone, "top");
await phone.goto(`${base}/#/input`);
await press(town);
await press(place);
await shot(phone, "home");
await press("次へ");
// 予定は空から始まる。用事を入れる画面を撮ってから、よくある予定を入れる
await phone.getByRole("button", { name: "水曜日に予定を入れる" }).click();
await phone.getByRole("dialog").waitFor();
await shot(phone, "sheet");
await phone.getByRole("dialog").getByRole("button", { name: "閉じる" }).click();
await phone.getByRole("button", { name: /よくある予定を入れてみる/ }).click();
await phone.locator(".plan-item").first().waitFor();
await shot(phone, "plan");
await press("次へ");
await phone.locator(".place-list__item").first().waitFor();
await shot(phone, "place");
const walk = phone.getByRole("heading", { name: "どのくらい歩けますか？" });
while (!(await walk.isVisible())) await press("次へ");
await shot(phone, "walk");
await press("次へ");
await press("次へ");
await press("免許を返してみる");

// 体験。便に合わせて行ける場面と、バスや列車に乗る場面を撮る
await phone.getByRole("button", { name: "1週間を体験する" }).click({ timeout: 120_000 });
const choice = phone.getByRole("button", { name: /に合わせる|曜に変える/ });
const forward = phone.locator(".play .bottom-bar .button--primary");
let chosen = false;
for (let i = 0; i < 200; i += 1) {
  await choice.or(forward).first().waitFor();
  if (await choice.isVisible()) {
    await choice.click();
    if (!chosen) await shot(phone, "fit");
    chosen = true;
    continue;
  }
  // 3回進んだ場面は、列車に乗っているところ
  if (i === 3) await shot(phone, "ride");
  const last = (await forward.innerText()) === "結果を見る";
  await forward.click();
  if (last) break;
}

// 結果
await phone.locator(".verdict").waitFor();
await at(phone.locator(".verdict"));
await shot(phone, "result");
await at(phone.locator(".troubles"));
await shot(phone, "trouble");
await at(phone.locator("#options-title"));
await shot(phone, "options");
await at(phone.getByRole("heading", { name: "返す前にやること" }));
await shot(phone, "todo");
await phone.getByText("くわしく見る", { exact: true }).click();
await at(phone.getByRole("heading", { name: "1週間のようす" }));
await shot(phone, "week");
await phone.getByRole("button", { name: "地図を開く" }).click();
await phone.locator(".cost__lines button[aria-pressed]").first().click();
await at(phone.locator("[data-map-kind]"));
await phone.waitForTimeout(4000);
await shot(phone, "map");

// 市町村の地図（PC の幅）
const desk = await browser.newPage({ viewport: { width: 1180, height: 760 }, deviceScaleFactor: 1.5, locale: "ja-JP" });
await desk.goto(`${base}/#/area`);
await desk.locator("#municipality").selectOption({ label: town });
await at(desk.locator("[data-map-kind]"));
await desk.waitForTimeout(4000);
await desk.locator("[data-map-kind]").first().screenshot({ path: "../../docs/guide/img/area.jpg", type: "jpeg", quality: 78 });
await browser.close();
