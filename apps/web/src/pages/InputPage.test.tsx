import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { DemoLink, RehearsalApi } from "../api/port";
import { decodeShare } from "../share";
import { InputPage } from "./InputPage";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// 選べる家の一覧が無いとき（手元の開発など）は、住所や地図から選ぶ
const setup = async (places: () => Promise<unknown[]>) => {
  vi.stubGlobal("navigator", {
    geolocation: { getCurrentPosition: (ok: (p: unknown) => void) => ok({ coords: { latitude: 1, longitude: 2 } }) },
  });
  const api = { mode: "api", region: () => Promise.resolve({ name: "架空県" }), demos: () => Promise.resolve([]), places } as unknown as RehearsalApi;
  render(<InputPage api={api} />);
  fireEvent.click(await screen.findByRole("button", { name: /いまいる場所/ }));
};
const next = () => screen.getByRole("button", { name: "次へ" }) as HTMLButtonElement;

it("いまいる場所の近くに行き先が無ければ、その場で伝えて先に進ませない", async () => {
  await setup(() => Promise.resolve([]));
  expect(await screen.findByText(/この場所の近くは、まだ使えません/)).toBeTruthy();
  expect(next().disabled).toBe(true);
});

it("行き先があれば、家として選べる。確かめられなかったときも止めない", async () => {
  await setup(() => Promise.resolve([{}]));
  await screen.findByText(/^家：/);
  expect(next().disabled).toBe(false);
  cleanup();
  await setup(() => Promise.reject(new Error("x")));
  await screen.findByText(/^家：/);
});

const HOMES = [
  ["a", "架空駅前（甲市）", "甲市", 1],
  ["b", "架空橋（甲市）", "甲市", 2],
  ["c", "架空役場前（乙町）", "乙町", 3],
].map(
  ([home_id, label, municipality, lat]): DemoLink => ({
    home_id: String(home_id),
    label: String(label),
    reading: "かくう",
    municipality: String(municipality),
    municipality_reading: "よみ",
    address: "",
    expected: "",
    outcome: null,
    request: {
      home: { lat: Number(lat), lon: 135 },
      errands: [{ category: "hospital", weekdays: ["tue"], window: { start: "06:00", end: "12:00" } }],
      walk: { max_meters: 800, avoid_steep: true },
      age_group: "75_84",
      family_pickup_days: [],
    },
  }),
);
const withHomes = () => {
  const api = { mode: "api", region: () => Promise.resolve({ name: "架空県" }), demos: () => Promise.resolve(HOMES) } as unknown as RehearsalApi;
  render(<InputPage api={api} />);
};
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

it("予定は空から始まる。文字を打たず「よくある予定」と「次へ」だけでも、前もって計算した条件のまま結果へ行ける", async () => {
  withHomes();
  expect(await screen.findByText(/選べるのは下に出る場所だけ/)).toBeTruthy();
  expect(screen.queryByRole("textbox")).toBeNull();
  press("甲市");
  expect(screen.queryByRole("button", { name: "架空役場前" })).toBeNull();
  expect(next().disabled).toBe(true);
  press("架空橋");
  press("次へ");
  expect(screen.queryByRole("button", { name: /押すと直せます/ })).toBeNull();
  expect(next().disabled).toBe(true);
  press(/よくある予定を入れてみる.*火曜に病院/);
  for (let i = 0; i < 4; i += 1) press("次へ");
  press("免許を返してみる");
  const sent = decodeShare(window.location.hash);
  expect(sent?.request).toEqual(HOMES[1]!.request);
  expect(sent?.label).toBe("架空橋（甲市）");
});

const SHOPS = Array.from({ length: 8 }, (_, i) => ({ id: `s${i}`, name: `架空スーパー${i}`, category: "supermarket", distance_m: 100 * (i + 1), open_windows: null }));
const withShops = (places: (home: unknown, category: string) => Promise<unknown>) => {
  const home = HOMES[2]!;
  const errands = [...home.request.errands, { category: "supermarket", weekdays: ["mon", "fri"] }];
  const demos = () => Promise.resolve([{ ...home, request: { ...home.request, errands } }]);
  render(<InputPage api={{ mode: "api", demos, places } as unknown as RehearsalApi} />);
};
const finish = () => {
  for (let i = 0; i < 3; i += 1) press("次へ");
  press("免許を返してみる");
  return decodeShare(window.location.hash)!.request.errands;
};

it("買い物に行くときは、近い店から選べる。はじめは6か所だけ見せ、選んだ店を計算に渡す", async () => {
  withShops((_, category) => Promise.resolve(category === "supermarket" ? SHOPS : []));
  fireEvent.click(await screen.findByRole("button", { name: "架空役場前" }));
  press("次へ");
  press(/よくある予定/);
  press("次へ");
  expect(screen.getByRole("heading", { name: "いつも行く病院は？" })).toBeTruthy();
  press("次へ");
  await screen.findByRole("button", { name: /架空スーパー5/ });
  expect(screen.queryByRole("button", { name: /架空スーパー6/ })).toBeNull();
  press(/もっと見る（あと2か所）/);
  press(/架空スーパー7/);
  expect(screen.getByRole("button", { name: /架空スーパー7/ }).getAttribute("aria-pressed")).toBe("true");
  const errands = finish();
  expect(errands.find((e) => e.category === "supermarket")?.place_id).toBe("s7");
  expect(errands.find((e) => e.category === "hospital")?.place_id).toBeUndefined();
});

it("店を読み込めなくても、おまかせのまま進める", async () => {
  withShops(() => Promise.reject(new Error("x")));
  fireEvent.click(await screen.findByRole("button", { name: "架空役場前" }));
  press("次へ");
  press(/よくある予定/);
  for (let i = 0; i < 2; i += 1) press("次へ");
  expect(await screen.findByText(/いまは選べる所がありません/)).toBeTruthy();
  expect(finish().find((e) => e.category === "supermarket")?.place_id).toBeUndefined();
});

it("家を選び直しても、自分で入れた予定は残す", async () => {
  withHomes();
  fireEvent.click(await screen.findByRole("button", { name: "甲市" }));
  press("架空駅前");
  press("次へ");
  press("水曜日に予定を入れる");
  press("この予定を入れる");
  press("戻る");
  press("ほかの市や町にする");
  press("乙町");
  press("架空役場前");
  press("次へ");
  expect(screen.getAllByRole("button", { name: /病院、午前（押すと直せます/ })).toHaveLength(1);
});
