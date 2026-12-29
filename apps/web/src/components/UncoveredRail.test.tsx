import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import hill from "../../../../data/fixtures/demo/home-hill_SAMPLE.json";
import type { Assumptions, Feed, RegionSummary } from "../api/client";
import type { RehearsalApi } from "../api/port";
import { AboutPage } from "../pages/AboutPage";
import { UncoveredRailNotice } from "./UncoveredRail";

afterEach(cleanup);

const base = hill.response.assumptions as Assumptions;
const region: RegionSummary = { ...base.region, uncovered_rail: "架空鉄道（SAMPLE）" };
const FEEDS: Feed[] = [
  { id: "a", name: "架空バス（SAMPLE）", status: "used", valid_from: "2026-04-01", valid_to: "2027-03-31", is_sample: true },
  { id: "b", name: "架空の空港行き（SAMPLE）", status: "expired", valid_from: "2026-04-01", valid_to: "2026-12-31", is_sample: true },
];
const apiWith = (load: () => Promise<RegionSummary>, feeds = async () => FEEDS) =>
  ({ mode: "api", region: load, feeds }) as unknown as RehearsalApi;

describe("計算に入っていない鉄道", () => {
  it("鉄道が入っていない地域では結果に必ず出し、駅が近ければ駅名も書く。入っていれば出さない", () => {
    const { rerender, container } = render(
      <UncoveredRailNotice assumptions={{ ...base, region, near_uncovered_station: "架空" }} />,
    );
    expect(screen.getByRole("note").textContent).toContain(
      "鉄道は計算に含まれていません（架空鉄道（SAMPLE）の時刻表データが無いため）。",
    );
    expect(screen.getByRole("note").textContent).toContain("架空駅");
    rerender(<UncoveredRailNotice assumptions={{ ...base, region, near_uncovered_station: null }} />);
    expect(screen.getByRole("note").textContent).toContain("鉄道は計算に含まれていません");
    expect(screen.getByRole("note").textContent).not.toContain("家の近く");
    rerender(<UncoveredRailNotice assumptions={{ ...base, region: { ...region, uncovered_rail: null }, near_uncovered_station: null }} />);
    expect(container.textContent).toBe("");
  });

  it("「使っているデータについて」には、いつも書く", async () => {
    render(<AboutPage mapKind="maplibre" api={apiWith(async () => region)} contact={null} />);
    expect(await screen.findByText(/鉄道は計算に含まれていません/)).toBeTruthy();
  });

  it("一部の鉄道だけを手で作った地域では「一部の鉄道」と書き、説明と出典を出す", async () => {
    const handmade = {
      ...region,
      handmade_rail: {
        text: "当チームが作成しました（SAMPLE）。",
        station_attribution: "駅の出典（SAMPLE）",
        sources: [{ operator: "架空社", title: "架空の時刻表", revised: "2026年3月", url: "https://example.com/a.pdf", used_for: "全部" }],
      },
    };
    render(<UncoveredRailNotice assumptions={{ ...base, region: handmade, near_uncovered_station: null }} />);
    expect(screen.getByRole("note").textContent).toContain("一部の鉄道は計算に含まれていません（架空鉄道（SAMPLE））。");
    cleanup();
    render(<AboutPage mapKind="maplibre" api={apiWith(async () => handmade)} contact={null} />);
    expect(await screen.findByText(/当チームが作成しました/)).toBeTruthy();
    expect(screen.getByText(/駅の出典（SAMPLE）/)).toBeTruthy();
    expect(screen.getByRole("link", { name: "架空の時刻表" }).getAttribute("href")).toBe("https://example.com/a.pdf");
  });

  it("地域の情報を読めないときは、読めなかったと書く", async () => {
    render(<AboutPage mapKind="maplibre" api={apiWith(async () => Promise.reject(new Error("x")))} contact={null} />);
    expect((await screen.findByRole("alert")).textContent).toContain("読み込めませんでした");
  });

  it("データ一覧に、期限切れの時刻表を「対象外」と書く", async () => {
    render(<AboutPage mapKind="maplibre" api={apiWith(async () => region)} contact={null} />);
    const row = (await screen.findByText(/架空の空港行き/)).closest("li");
    expect(row?.textContent).toContain("対象外（時刻表の期限切れ）");
    expect(screen.getByText(/架空バス/).closest("li")?.textContent).not.toContain("対象外");
  });

  it("問い合わせ先を出す。空なら何も出さない", () => {
    const api = apiWith(async () => region);
    const { rerender } = render(<AboutPage mapKind="maplibre" api={api} contact={null} />);
    expect(screen.queryByText(/問い合わせ先/)).toBeNull();
    rerender(<AboutPage mapKind="maplibre" api={api} contact={{ text: "a@example.com", href: "mailto:a@example.com" }} />);
    expect(screen.getByRole("link", { name: "a@example.com" }).getAttribute("href")).toBe("mailto:a@example.com");
  });
});
