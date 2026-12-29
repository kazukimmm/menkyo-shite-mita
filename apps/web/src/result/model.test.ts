import { describe, expect, it } from "vitest";

import hill from "../../../../data/fixtures/demo/home-hill_SAMPLE.json";
import hamlet from "../../../../data/fixtures/demo/home-hamlet_SAMPLE.json";
import station from "../../../../data/fixtures/demo/home-station_SAMPLE.json";
import { minuteOfDay } from "../format";
import { REASON_TEXT, STATUS_LABEL } from "../reasons";
import { changedLegIds, costLines, legsById, summarize, traceAt, traceSteps, type Response } from "./model";

const r = (d: { response: unknown }) => d.response as Response;

describe("summarize（いちばん上の数字3つ）", () => {
  it("費用は支援のあり・なしで切り替わり、内訳の合計と合う", () => {
    const res = r(hill);
    expect(summarize(res, true).weekYen).toBe(res.week_cost.with_support);
    expect(summarize(res, false).weekYen).toBe(res.week_cost.without_support);
    const sum = (lines: { yen: number }[]) => lines.reduce((s, l) => s + l.yen, 0);
    expect(sum(costLines(res, false))).toBe(res.week_cost.without_support);
    expect(sum(costLines(res, true))).toBe(res.week_cost.with_support);
  });

  it("タクシーが要る用事の数。家族の車で行く用事は数えない", () => {
    const h = summarize(r(hamlet), true);
    const visits = r(hamlet).week.flatMap((d) => d.visits);
    const byFamily = visits.filter((v) => v.status === "FAMILY");
    expect(byFamily.length).toBeGreaterThan(0);
    expect(h.pickups).toBe(byFamily.length * 2);
    expect(h.reachable).toBe(byFamily.length);
    expect(h.unreachableErrands).toBe(new Set(visits.filter((v) => [v.outbound.by, v.return_trip.by].includes("taxi")).map((v) => v.errand_id)).size);
    expect(summarize(r(station), true).unreachableErrands).toBeLessThan(h.unreachableErrands);
  });
});

describe("changedLegIds（再計算で変わった区間）", () => {
  it("前が無ければ空、同じ結果なら空", () => {
    expect(changedLegIds(null, r(hill))).toEqual([]);
    expect(changedLegIds(r(hill), r(hill))).toEqual([]);
  });

  it("時刻が変わった区間だけを返す", () => {
    const before = r(hill);
    const leg = before.legs[0]!;
    const after = { ...before, legs: [{ ...leg, start_time: leg.start_time.replace(/T(\d\d)/, "T05") }, ...before.legs.slice(1)] };
    expect(changedLegIds(before, after)).toEqual([leg.id]);
  });
});

describe("1日をたどる", () => {
  const res = r(hill);
  const visit = res.week.flatMap((d) => d.visits).find((v) => v.outbound.by === "transit")!;
  const steps = traceSteps(visit, legsById(res), null);

  it("家を出てから帰るまで、時刻の順に並ぶ", () => {
    expect(steps.length).toBeGreaterThan(1);
    for (let i = 1; i < steps.length; i++) expect(steps[i]!.start).toBeGreaterThanOrEqual(steps[i - 1]!.start);
    expect(steps.some((s) => s.kind === "errand")).toBe(true);
  });

  it("歩いている時刻には「◯◯まで◯分歩く」、点は線の上を動く", () => {
    const walk = steps.find((s) => s.kind === "walk")!;
    const at = traceAt(steps, (walk.start + walk.end) / 2);
    expect(at.message).toMatch(/まで\d+分歩く$/);
    expect(at.position).not.toEqual(walk.path[0]);
    expect(traceAt(steps, walk.start - 600).message).toBe("家にいる");
  });

  it("用事の時刻には用事", () => {
    expect(traceAt(steps, minuteOfDay(visit.errand_start) + 1).message).toContain("で用事");
  });
});

describe("車の道がつながらないタクシーの区間", () => {
  it("線が無くてもたどれて、料金は概算と分かる", () => {
    const res = structuredClone(r(hamlet));
    const taxi = res.legs.filter((l) => l.mode === "TAXI");
    expect(taxi.length).toBeGreaterThan(0);
    for (const l of taxi) Object.assign(l, { fare_estimated: true, geometry: "" });
    const visit = res.week.flatMap((d) => d.visits).find((v) => v.outbound.by === "taxi" || v.return_trip.by === "taxi")!;
    const steps = traceSteps(visit, legsById(res), null);
    const step = steps.find((s) => s.kind === "taxi")!;
    expect(step.message).toContain("料金は概算");
    expect(traceAt(steps, (step.start + step.end) / 2).message).toContain("タクシーで");
  });
});

describe("言葉の表", () => {
  it("理由コードと状態は、すべて文章と文字がある（色だけに頼らない）", () => {
    for (const text of Object.values(REASON_TEXT)) expect(text.length).toBeGreaterThan(5);
    expect(Object.values(STATUS_LABEL).map((s) => s.text)).toEqual(["行ける", "タクシー", "家族の車", "行けない"]);
  });
});
