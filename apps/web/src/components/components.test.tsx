import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import hill from "../../../../data/fixtures/demo/home-hill_SAMPLE.json";
import meshRaw from "../../../../data/fixtures/mesh_map_sample.geojson?raw";
import { AreaPage, areaSummary, municipalities, type MeshCollection } from "../pages/AreaPage";
import type { Response } from "../result/model";
import { CostBreakdown, OneTimeSupports } from "./CostBreakdown";
import { ElevationChart } from "./ElevationChart";
import { PrintSheet } from "./PrintSheet";
import { StatusBadge } from "./StatusBadge";
import { SummaryNumbers } from "./SummaryNumbers";
import { TODO_VISIBLE, TodoList } from "./TodoList";
import { Timetable } from "./Timetable";
import { summarize, traceSteps, legsById } from "../result/model";

// 地図の部品は別のテストで見る。ここでは、渡した印とメッシュの文字だけを出す
type Labelled = { id: string; label: string }[];
vi.mock("../map/MapView", () => ({
  MapView: ({ markers = [], meshes = [] }: { markers?: Labelled; meshes?: Labelled }) => (
    <ul aria-label="地図">
      {[...meshes, ...markers].map((m) => (
        <li key={m.id}>{m.label}</li>
      ))}
    </ul>
  ),
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
const res = hill.response as unknown as Response;

describe("StatusBadge", () => {
  it("色と一緒に文字と記号を出す", () => {
    render(
      <>
        <StatusBadge status="GREEN" />
        <StatusBadge status="YELLOW" />
        <StatusBadge status="RED" />
      </>,
    );
    expect(screen.getByText("行ける")).toBeTruthy();
    expect(screen.getByText("タクシー")).toBeTruthy();
    expect(screen.getByText("行けない")).toBeTruthy();
  });
});

describe("Timetable", () => {
  it("曜日ごとに用事・時刻・状態の文字を出し、押すと選ぶ", () => {
    const onSelect = vi.fn();
    render(<Timetable week={res.week} selected={null} changed={new Set()} onSelect={onSelect} />);
    for (const w of ["月", "火", "水", "木", "金", "土", "日"]) expect(screen.getByText(w)).toBeTruthy();
    const first = screen.getAllByRole("button")[0]!;
    fireEvent.click(first);
    expect(onSelect).toHaveBeenCalledWith(expect.stringMatching(/^\d{4}-\d\d-\d\d\|/));
  });

  it("再計算で変わった区間を含む用事は点滅させる", () => {
    const visit = res.week.flatMap((d) => d.visits)[0]!;
    render(<Timetable week={res.week} selected={null} changed={new Set(visit.outbound.leg_ids)} onSelect={() => {}} />);
    expect(document.querySelectorAll(".blink").length).toBeGreaterThan(0);
  });
});

describe("OneTimeSupports", () => {
  it("1回だけもらえる補助を、1週間の移動費と分けて出す。無ければ何も出さない", () => {
    const { container, rerender } = render(<OneTimeSupports supports={[]} />);
    expect(container.textContent).toBe("");
    rerender(<OneTimeSupports supports={[{ support_id: "a", label: "架空市：利用券", yen: 7500 }]} />);
    expect(container.textContent).toContain("1回だけもらえる補助：7,500円分");
    expect(container.textContent).toContain("1週間の移動費には入っていません");
    expect(screen.getByText("架空市：利用券")).toBeTruthy();
  });
});

describe("CostBreakdown", () => {
  const ride = { place_name: "架空病院", trips: 8, yen_per_trip: 4150, distance_km: 11.3, estimated: false, leg_ids: ["x"] };
  const taxi = { rides: [ride], trips: 8, estimated_trips: 0 };
  const props = { lines: [], total: 1, active: null, onSelect: vi.fn() };

  it("タクシー代に回数・1回の額・距離を出し、概算があるときだけそう書く", () => {
    const { rerender } = render(<CostBreakdown {...props} taxi={taxi} />);
    expect(screen.getByText("架空病院：8回 × 1回あたり4,150円（約11.3km）")).toBeTruthy();
    expect(screen.queryByText(/概算です/)).toBeNull();
    const estimated = { rides: [ride, { ...ride, estimated: true }], trips: 16, estimated_trips: 8 };
    rerender(<CostBreakdown {...props} taxi={estimated} />);
    expect(screen.getByRole("note").textContent).toContain("一部は道のりが分からず概算です（16回のうち8回");
    rerender(<CostBreakdown {...props} taxi={{ rides: [], trips: 0, estimated_trips: 0 }} />);
    expect(screen.queryByText(/タクシー代の内訳/)).toBeNull();
  });

  it("費用が大きい理由があるときだけ1行で出す", () => {
    const { rerender } = render(<CostBreakdown {...props} />);
    expect(screen.queryByText(/費用が大きい理由/)).toBeNull();
    rerender(<CostBreakdown {...props} highCostReason="架空の理由" />);
    expect(screen.getByText("費用が大きい理由：架空の理由")).toBeTruthy();
  });

  it("行を押すとその行を渡し、もう一度押すと外す", () => {
    const onSelect = vi.fn();
    const lines = res.week_cost.items;
    const { rerender } = render(<CostBreakdown lines={lines} total={1} active={null} onSelect={onSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /タクシー代/ }));
    expect(onSelect).toHaveBeenLastCalledWith(lines.find((l) => l.label === "タクシー代"));
    rerender(<CostBreakdown lines={lines} total={1} active="fare|taxi|" onSelect={onSelect} />);
    fireEvent.click(screen.getByRole("button", { name: /タクシー代/ }));
    expect(onSelect).toHaveBeenLastCalledWith(null);
  });
});

describe("運賃不明の区間", () => {
  // 1本目のバスの運賃が分からない結果（運賃ファイルの無い路線）
  const bus = res.legs.find((l) => l.mode === "BUS")!;
  const unknown: Response = {
    ...res,
    legs: res.legs.map((l) => (l.id === bus.id ? { ...l, fare_yen: null } : l)),
    week_cost: { ...res.week_cost, fare_unknown: true, fare_unknown_leg_ids: [bus.id] },
  };

  it("1週間の移動費と内訳に「運賃不明」と出し、0円の区間のように見せない", () => {
    render(<SummaryNumbers summary={summarize(unknown, true)} withSupport />);
    expect(screen.getByText(/運賃不明の区間あり/)).toBeTruthy();
    cleanup();
    render(
      <CostBreakdown lines={unknown.week_cost.items} total={1} active={null} onSelect={vi.fn()} fareUnknownLegs={1} />,
    );
    expect(screen.getByRole("note").textContent).toContain("運賃不明の区間が 1 区間");
    expect(screen.getByText(/＋運賃不明の区間/)).toBeTruthy();
  });

  it("分からないのが鉄道なら「鉄道運賃不明」、要確認の区間は小さく書く", () => {
    render(
      <CostBreakdown lines={[]} total={1} active={null} onSelect={vi.fn()} fareUnknownLegs={1} notes={{ railUnknown: 1, review: ["甲〜乙"] }} />,
    );
    expect(screen.getByRole("note").textContent).toContain("鉄道運賃不明の区間が 1 区間");
    expect(screen.getByText("要確認：甲〜乙の運賃").className).toBe("cost__review");
  });

  it("運賃が分かる結果には出さない", () => {
    render(<SummaryNumbers summary={summarize(res, true)} withSupport />);
    expect(screen.queryByText(/運賃不明/)).toBeNull();
    cleanup();
    render(<CostBreakdown lines={res.week_cost.items} total={1} active={null} onSelect={vi.fn()} />);
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("1日をたどると、その区間に「運賃不明」と書く", () => {
    const visit = unknown.week.flatMap((d) => d.visits).find((v) => v.outbound.leg_ids.includes(bus.id))!;
    const steps = traceSteps(visit, legsById(unknown), null);
    expect(steps.find((s) => s.legId === bus.id)?.message).toContain("運賃不明");
  });
});

describe("ElevationChart", () => {
  const leg = res.legs.find((l) => l.elevation && l.elevation.length > 3)!;

  it("距離と標高のグラフに、キーボードで値を読める", () => {
    render(<ElevationChart leg={leg} title="歩く区間" />);
    const chart = screen.getByRole("img");
    fireEvent.keyDown(chart, { key: "ArrowRight" });
    expect(screen.getByText(/始まりから 0m：標高/)).toBeTruthy();
    expect(screen.getByRole("table")).toBeTruthy();
  });

  it("急な坂の部分は文字でも示す", () => {
    const steep = { ...leg, steep_sections: [{ start_m: 10, end_m: 60, max_grade_percent: 13.6, grade_percent: 12 }] };
    render(<ElevationChart leg={steep} title="歩く区間" />);
    expect(screen.getByText("急な坂 14%")).toBeTruthy();
    expect(screen.getByText(/急な坂 1か所/)).toBeTruthy();
  });
});

describe("PrintSheet", () => {
  it("曜日ごとに何時のどのバスかだけを出す", () => {
    const legs = new Map(res.legs.map((l) => [l.id, l]));
    const { container } = render(<PrintSheet title="印刷" week={res.week} legs={legs} />);
    expect(container.textContent).toMatch(/\d\d:\d\d .+（.+ → .+）/);
    expect(container.textContent).toContain("曜");
  });
});

describe("市町村の地図", () => {
  const data = JSON.parse(meshRaw) as MeshCollection;

  it("見本のメッシュは架空（SAMPLE）と書いてある", () => {
    expect(data.features.every((f) => f.properties.is_sample)).toBe(true);
    expect(municipalities(data)[0]?.name).toContain("SAMPLE");
  });

  it("大きな数字は、家族なしでは暮らせない地区（RED）に住む75歳以上の合計", () => {
    const summary = areaSummary(data.features);
    const red = data.features.filter((f) => f.properties.status === "RED");
    expect(summary.headline).toBe(red.reduce((s, f) => s + (f.properties.pop_75plus ?? 0), 0));
    expect(summary.by.GREEN.meshes + summary.by.YELLOW.meshes + summary.by.RED.meshes).toBe(data.features.length);
  });

  const withPopulation = (change: (i: number) => number | null | undefined): MeshCollection => ({
    ...data,
    features: data.features.map((f, i) => {
      const people = change(i);
      return people === undefined ? f : { ...f, properties: { ...f.properties, pop_75plus: people } };
    }),
  });
  const show = async (shown: MeshCollection) => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue({ ok: true, json: () => Promise.resolve(shown) }));
    render(<AreaPage url="/mesh.geojson" />);
    await screen.findByText("メッシュ数");
  };

  it("人口が不明なら人数の集計を隠し、色分けだけ出す（0人と出さない）", async () => {
    await show(withPopulation(() => null));
    expect(screen.getByText(/色分けだけを表示/)).toBeTruthy();
    expect(screen.queryByText(/家族なしでは暮らせない地区に住む75歳以上の人/)).toBeNull();
    expect(screen.queryByText("75歳以上")).toBeNull();
    expect(document.body.textContent).not.toMatch(/\d人|null/);
    // 色分け（地区ごとのメッシュ数）は出る
    const red = data.features.filter((f) => f.properties.status === "RED").length;
    expect(screen.getByRole("row", { name: new RegExp(`家族なしでは暮らせない ${red}$`) })).toBeTruthy();
  });

  it("一部だけ不明なら、分かる分を足し、不明のメッシュ数を書く", async () => {
    const some = withPopulation((i) => (i === 0 ? null : undefined));
    await show(some);
    expect(screen.getByText(/人口がとても少ない 1 個のメッシュ/)).toBeTruthy();
    const summary = areaSummary(some.features);
    expect(summary.unknown).toBe(1);
    expect(summary.populationHidden).toBe(false);
  });

  it("その色のメッシュが全部不明なら、0 ではなく不明にする", () => {
    const redUnknown = withPopulation((i) => (data.features[i]!.properties.status === "RED" ? null : undefined));
    expect(areaSummary(redUnknown.features).headline).toBeNull();
  });
});

describe("TodoList", () => {
  const item = (n: number): Response["todo"][number] => ({
    kind: "apply_support",
    title: `支援${n}`,
    detail: "",
    reason: "架空町にお住まいのため",
    needs_review: n === 1,
    support_id: `s${n}`,
    errand_id: null,
    place_id: null,
    source_url: null,
  });
  const items = (n: number) => Array.from({ length: n }, (_, i) => item(i + 1));

  it("6件まで見せ、残りは「ほかに◯件」に折りたたむ", () => {
    const { container, rerender } = render(<TodoList todo={items(8)} />);
    expect(container.querySelectorAll(":scope > .todo > li").length).toBe(TODO_VISIBLE);
    expect(screen.getByText("ほかに2件")).toBeTruthy();
    expect(container.querySelector("details")?.open).toBe(false);
    rerender(<TodoList todo={items(6)} />);
    expect(screen.queryByText(/ほかに/)).toBeNull();
  });

  it("出た理由を1行添え、確認中の支援にだけ印を付ける", () => {
    render(<TodoList todo={items(2)} />);
    expect(screen.getAllByText("架空町にお住まいのため").length).toBe(2);
    expect(screen.getAllByText("内容を確認中").length).toBe(1);
  });
});
