import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import hill from "../../../data/fixtures/demo/home-hill_SAMPLE.json";
import { App } from "./App";
import type { RehearsalResponse } from "./api/client";
import type { AppConfig } from "./config";
import { recorded } from "./test/fakeMap";

vi.mock("./map/MapLibreProvider", async () => {
  const { FakeMapProvider } = await import("./test/fakeMap");
  return { MapLibreProvider: FakeMapProvider };
});

const demoConfig: AppConfig = {
  apiBaseUrl: null,
  mapMode: "maplibre",
  googleMapsApiKey: null,
  googleMapId: null,
  meshGeojsonUrl: null,
  contact: null,
};

beforeEach(() => {
  window.location.hash = "";
  recorded.current = null;
});
afterEach(cleanup);

const go = (hash: string) =>
  act(() => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });

const press = (name: string | RegExp) => fireEvent.click(screen.getAllByRole("button", { name })[0]!);
/** 見本を開いて、体験をとばして結果を出す */
const openResult = async (hash: string) => {
  go(hash);
  await screen.findByText(/「車なしの1週間」/);
  press("結果だけ見る");
};

describe("App（デモモード）", () => {
  it("トップに説明と見本の家3軒のボタン、デモモードの帯を出す", async () => {
    render(<App config={demoConfig} />);
    expect(screen.getByRole("heading", { name: /免許返納してみた/ })).toBeTruthy();
    expect(screen.getByRole("link", { name: "はじめる" }).getAttribute("href")).toBe("#/input");
    await screen.findByText("見本の結果をすぐ見る");
    expect(screen.queryByText(/こんなにちがう/)).toBeNull();
    const links = [...document.querySelectorAll(".demo-button")];
    expect(links.map((l) => l.getAttribute("href"))).toEqual([
      "#/demo/home-station",
      "#/demo/home-hill",
      "#/demo/home-hamlet",
    ]);
    expect(screen.getAllByRole("status")[0]?.textContent).toContain("サンプルデータで表示中");
    // 出典は最初の画面に並べず、「使っているデータについて」へのリンクだけにする
    const footer = screen.getByRole("contentinfo");
    expect(within(footer).getAllByRole("link").map((l) => l.getAttribute("href"))).toEqual(["#/area", "#/about"]);
    expect(footer.textContent).not.toContain("国土地理院");
    go("#/about");
    expect(screen.getByRole("heading", { name: "使っているデータについて" })).toBeTruthy();
    expect(screen.getByRole("main").textContent).toContain("国土地理院");
    expect(screen.getByRole("main").textContent).toContain("不動産情報ライブラリ");
  });

  it("デモボタン → 結果（数字3つ・目安・基準週・データの時点）→ 内訳を押すと区間が光る", async () => {
    render(<App config={demoConfig} />);
    await openResult("#/demo/home-hill");
    const res = hill.response;
    expect(screen.getByText(/^1週間の移動費（/).nextElementSibling?.textContent).toBe(
      `${res.week_cost.with_support.toLocaleString("ja-JP")}円`,
    );
    expect(screen.getAllByText(/時刻表と公示運賃にもとづく/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/基準週/).length).toBeGreaterThan(0);
    expect(screen.getByText(/時刻表（GTFS）/)).toBeTruthy();
    expect(screen.getAllByText(/サンプルデータで表示中/).length).toBeGreaterThan(0);
    // 色だけに頼らない
    expect(screen.getAllByText("タクシー").length).toBeGreaterThan(0);

    press("地図を開く");
    await vi.waitFor(() => expect(recorded.current).not.toBeNull());
    const taxi = res.week_cost.items.find((i) => i.label === "タクシー代")!;
    fireEvent.click(screen.getByRole("button", { name: /タクシー代/ }));
    await vi.waitFor(() => expect(recorded.current?.highlighted).toEqual(taxi.leg_ids));
    fireEvent.click(screen.getByRole("button", { name: /タクシー代/ }));
    await vi.waitFor(() => expect(recorded.current?.highlighted).toBeNull());
  });

  it("時間割の用事を押すと、その日の往復だけを描き、標高のグラフと「1日をたどる」を出す", async () => {
    render(<App config={demoConfig} />);
    await openResult("#/demo/home-hill");
    const table = screen.getByRole("table", { name: /1週間の時間割/ });
    fireEvent.click(within(table).getAllByRole("button")[0]!);
    await vi.waitFor(() => expect(recorded.current).not.toBeNull());
    expect(await screen.findByText(/歩く区間の標高/)).toBeTruthy();
    expect(screen.getByLabelText(/1日をたどる/)).toBeTruthy();
    const draws = recorded.current!.calls.filter((c) => c.name === "drawRoute");
    const last = draws[draws.length - 1]!.args[0] as { legId: string }[];
    const visit = (hill.response as unknown as RehearsalResponse).week.flatMap((d) => d.visits)[0]!;
    const ids = [...visit.outbound.leg_ids, ...visit.return_trip.leg_ids];
    expect(new Set(last.map((l) => l.legId))).toEqual(new Set(ids));
  });

  it("URL の # から入力を読み、結果を出す（サーバーには保存しない）", async () => {
    const { encodeShare } = await import("./share");
    render(<App config={demoConfig} />);
    go(encodeShare({ request: hill.request as never, label: "川の近くの家" }));
    expect(await screen.findByText("川の近くの家の「車なしの1週間」")).toBeTruthy();
  });

  it("体験：バスで帰れない日は、どうするかを自分で選び、最後に結果のまとめが出る", async () => {
    render(<App config={demoConfig} />);
    go("#/demo/home-hill");
    await screen.findByText(/今日、免許を返しました/);
    press("1週間を体験する");
    expect(screen.getByText("行きは自分で行けますが、帰りの手段がありません")).toBeTruthy();
    press(/タクシーを呼ぶ/);
    for (let i = 0; i < 60 && !screen.queryByText("あなたの選んだ1週間"); i += 1) {
      press(screen.queryByText(/どうしますか？$/) ? /家族に頼む/ : /^(つぎへ|つぎの日へ|つぎの用事へ|結果を見る)$/);
    }
    const played = screen.getByText("あなたの選んだ1週間").closest("section")!;
    expect(played.textContent).toContain("タクシーに1回乗った");
    expect(played.textContent).toContain("家族に3回送ってもらった");
    expect(screen.getByText(/バスや列車と歩きで行けたのは/).textContent).toContain("0回");
    // 結果を人に送るボタンは置かない。下のボタンは、いまの予定を入れたまま入力に戻る
    expect(screen.queryByText(/送る$/)).toBeNull();
    expect(screen.getByRole("link", { name: "予定を変える" }).getAttribute("href")).toMatch(/^#\/edit\//);
  });

  it("入力：家 → 予定 → 行き先 → 歩く → 年齢 → 手伝い、と1つずつ聞き、入れた予定で計算する", async () => {
    render(<App config={demoConfig} />);
    go("#/input");
    const next = () => press(/^(次へ|免許を返してみる)$/);
    expect((screen.getByRole("button", { name: "次へ" }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(await screen.findByRole("button", { name: "坂の上の家" }));
    next();
    // 予定は、はじめは空
    expect(screen.queryAllByRole("button", { name: /押すと直せます/ })).toHaveLength(0);
    expect((screen.getByRole("button", { name: "次へ" }) as HTMLButtonElement).disabled).toBe(true);
    // 予定：月曜の10時から、病院
    press("月曜日に予定を入れる");
    const sheet = screen.getByRole("dialog", { name: "予定を入れる" });
    fireEvent.click(within(sheet).getByRole("button", { name: "木曜日" }));
    fireEvent.click(within(sheet).getByRole("button", { name: "時刻を決める" }));
    fireEvent.change(within(sheet).getByLabelText("始まる時刻"), { target: { value: "09:30" } });
    fireEvent.click(within(sheet).getByRole("button", { name: "この予定を入れる" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getAllByRole("button", { name: /病院、9:30から/ })).toHaveLength(2);
    next();
    expect(screen.getByRole("heading", { name: "いつも行く病院は？" })).toBeTruthy();
    next();
    fireEvent.click(screen.getByRole("radio", { name: /8分くらい/ }));
    next();
    next();
    press("土曜日");
    press("日曜日");
    next();
    const { decodeShare } = await import("./share");
    const sent = decodeShare(window.location.hash)?.request;
    expect(sent).toMatchObject({
      errands: [{ category: "hospital", weekdays: ["mon", "thu"], window: { start: "09:30", end: "11:30" }, stay_minutes: 120 }],
      walk: { max_meters: 500 },
      family_pickup_days: ["sat", "sun"],
    });
  });

  it("予定を変える：前の入力が入ったまま、予定の画面が開く", async () => {
    render(<App config={demoConfig} />);
    await openResult("#/demo/home-hill");
    go(screen.getByRole("link", { name: "予定を変える" }).getAttribute("href")!);
    expect(await screen.findByRole("heading", { name: "1週間の予定は？" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: /押すと直せます/ })).toHaveLength(hill.request.errands.length);
    fireEvent.click(screen.getAllByRole("button", { name: /病院、/ })[0]!);
    press("消す");
    expect(screen.getAllByRole("button", { name: /押すと直せます/ })).toHaveLength(hill.request.errands.length - 1);
  });

  it("開けないリンク", () => {
    window.location.hash = "#/r/xxx";
    render(<App config={demoConfig} />);
    expect(screen.getByRole("alert").textContent).toContain("開けませんでした");
  });

  it("問い合わせ先を「使っているデータについて」に出し、どの画面からも開ける。空なら何も出さない", () => {
    const { unmount } = render(<App config={demoConfig} />);
    expect(screen.queryByText(/問い合わせ先/)).toBeNull();
    unmount();
    const contact = { text: "a@example.com", href: "mailto:a@example.com" };
    render(<App config={{ ...demoConfig, contact }} />);
    for (const hash of ["#/", "#/input", "#/area", "#/r/xxx"]) {
      go(hash);
      expect(within(screen.getByRole("contentinfo")).getByRole("link", { name: "使っているデータについて" }).getAttribute("href")).toBe("#/about");
    }
    go("#/about");
    expect(document.querySelector(".about .contact")?.textContent).toBe("問い合わせ先：a@example.com");
  });
});
