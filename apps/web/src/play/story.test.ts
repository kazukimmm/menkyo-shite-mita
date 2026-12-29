import { describe, expect, it } from "vitest";

import hamlet from "../../../../data/fixtures/demo/home-hamlet_SAMPLE.json";
import hill from "../../../../data/fixtures/demo/home-hill_SAMPLE.json";
import station from "../../../../data/fixtures/demo/home-station_SAMPLE.json";
import type { RehearsalRequest } from "../api/client";
import { minutes } from "../format";
import { mayBeClosed } from "../reasons";
import { legsById, type Response } from "../result/model";
import { buildStages, overlappingDays, stepsFor, tallyOf, troublesOf, verdictOf, type Choice, type VisitStage } from "./story";

const load = (d: unknown) => d as { request: RehearsalRequest; response: Response };
const stagesOf = (d: unknown) => {
  const { request, response } = load(d);
  const legs = legsById(response);
  const stages = buildStages(request, response, legs);
  return { request, response, legs, stages, visits: stages.filter((s): s is VisitStage => s.kind === "visit") };
};
const all = (visits: VisitStage[], choice: Choice) => Object.fromEntries(visits.map((v) => [v.key, choice]));

describe("体験の進み方", () => {
  it("月曜から日曜まで、どの曜日も1回は出る。続く休みの日は1つにまとめる", () => {
    const { stages } = stagesOf(hill);
    const days = stages.flatMap((s) => (s.kind === "rest" ? s.weekdays : [s.kind === "visit" ? s.day.weekday : s.weekday]));
    expect([...new Set(days)]).toEqual(["mon", "tue", "wed", "thu", "fri", "sat", "sun"]);
    expect(stages.some((s, i) => s.kind === "rest" && stages[i + 1]?.kind === "rest")).toBe(false);
  });

  it("バスと歩きで行ける日は、選ぶ場面が無い", () => {
    const { visits } = stagesOf(station);
    expect(visits.every((v) => v.gap === null)).toBe(true);
  });

  it("帰りだけ無い日は、行きの運賃とタクシー代を分けて数える", () => {
    const { visits, stages, response } = stagesOf(hill);
    const v = visits.find((x) => x.taxiYen !== null)!;
    expect(v.gap).toBe("return");
    const taxi = tallyOf([v], { [v.key]: "taxi" });
    const family = tallyOf([v], { [v.key]: "family" });
    expect(taxi.yen - family.yen).toBe(v.taxiYen);
    expect([taxi.taxiRides, taxi.familyRides]).toEqual([1, 0]);
    expect([family.taxiRides, family.familyRides]).toEqual([0, 1]);
    const skip = tallyOf(stages, all(visits, "skip"));
    expect(skip).toMatchObject({ done: 0, skipped: visits.length, yen: 0, walkMeters: 0 });
    expect(visits.length).toBe(response.week.flatMap((d) => d.visits).length);
  });

  it("選んだ行き方で、場面が変わる", () => {
    const { visits, legs } = stagesOf(hill);
    const v = visits.find((x) => x.taxiYen !== null)!;
    expect(stepsFor(v, "taxi", legs).map((s) => s.kind)).toContain("taxi");
    const family = stepsFor(v, "family", legs).map((s) => s.kind);
    expect(family).toContain("family");
    expect(family).not.toContain("taxi");
    expect(stepsFor(v, "skip", legs)).toEqual([]);
  });

  it("バスや列車で行ける日に変えると、その運賃だけを数える。変えた先は、ほかの用事と重ならない", () => {
    // 架空の奥集落には行ける日が無いので、作った値で確かめる
    const make = (weekday: "wed" | "thu", date: string) => ({ weekday, place_name: "架空の店", leaves_home_at: `${date}T09:00:00+09:00`, back_home_at: `${date}T12:00:00+09:00`, fare_yen: 400, fare_unknown: false, walk_distance_m: 200, wait_minutes: 10 });
    const days = [make("wed", "2027-01-20"), make("thu", "2027-01-21")];
    const original = load(hamlet);
    const response = { ...original.response, errands: original.response.errands.map((e) => ({ ...e, transit_days: days })) };
    const { visits, legs } = stagesOf({ ...original, response });
    const movable = visits.filter((v) => v.move !== null);
    expect(movable.length).toBeGreaterThan(0);
    const v = movable[0]!;
    expect(v.gap).not.toBeNull();
    expect(tallyOf([v], { [v.key]: "move" })).toMatchObject({ done: 1, moved: 1, yen: v.move!.fare_yen, taxiRides: 0, familyRides: 0 });
    expect(stepsFor(v, "move", legs)).toEqual([]);
    expect(movable.length).toBe(2); // 行ける日は2つ。3つ目の用事には空きが無い
    const spans = movable.map((m) => [m.move!.leaves_home_at, m.move!.back_home_at] as const).sort();
    spans.forEach((s, i) => expect(i === 0 || spans[i - 1]![1] <= s[0]).toBe(true));
    // 行ける日が無ければ、変える先も無い
    const none = { ...response, errands: response.errands.map((e) => ({ ...e, transit_days: [] })) };
    const stages = buildStages(load(hamlet).request, none, legs);
    expect(stages.every((s) => s.kind !== "visit" || s.move === null)).toBe(true);
  });

  it("決めた曜日に行き先が開いていなければ、その日に出す", () => {
    const { request, response, legs } = stagesOf(station);
    const errand = response.errands[0]!;
    const closed: Response = {
      ...response,
      week: response.week.map((d) => ({ ...d, visits: [] })),
      errands: [
        { ...errand, unassigned: 1, days: errand.days.map((d) => (d.weekday === "sun" ? { ...d, available: false } : d)) },
        ...response.errands.slice(1),
      ],
    };
    const chosen = { ...request, errands: [{ ...request.errands[0]!, weekdays: ["sun" as const] }, ...request.errands.slice(1)] };
    const stages = buildStages(chosen, closed, legs);
    expect(stages.map((s) => s.kind)).toEqual(["rest", "closed"]);
    expect(tallyOf(stages, {}).closed).toBe(1);
  });
});

describe("家族が送れる日", () => {
  const { visits, stages, legs } = stagesOf(hamlet);
  const byFamily = visits.filter((v) => v.visit.status === "FAMILY");

  it("どうするかは聞かず、行きも帰りも家族の車で進む。お金はかからない", () => {
    expect(byFamily.length).toBeGreaterThan(0);
    for (const v of byFamily) {
      expect([v.day.family_pickup, v.gap, v.taxiYen]).toEqual([true, null, null]);
      expect(stepsFor(v, null, legs).map((s) => s.kind)).toEqual(["family", "errand", "family"]);
      expect(tallyOf([v], {})).toMatchObject({ done: 1, yen: 0, familyRides: 2, taxiRides: 0 });
    }
  });

  it("ほかの日の用事を、家族が送れる日へは動かさない", () => {
    const { request, response } = load(hamlet);
    const day = { weekday: "sat" as const, place_name: "架空の店", leaves_home_at: "2027-01-23T06:00:00+09:00", back_home_at: "2027-01-23T07:00:00+09:00", fare_yen: 400, fare_unknown: false, walk_distance_m: 200, wait_minutes: 10 };
    const only = { ...response, errands: response.errands.map((e) => ({ ...e, transit_days: [day] })) };
    expect(stages.some((s) => s.kind === "visit" && s.gap !== null)).toBe(true);
    expect(buildStages(request, only, legs).every((s) => s.kind !== "visit" || s.move === null)).toBe(true);
  });
});

describe("結果のひとこと", () => {
  it("駅前は行ける、坂の上はむずかしい、奥集落は家族の車で行ける分がある", () => {
    expect(verdictOf(load(station).response)).toEqual({ level: "good", reachable: 4, byFamily: 0, total: 4, fitted: 4 });
    expect(verdictOf(load(hill).response).level).toBe("hard");
    expect(verdictOf(load(hamlet).response)).toMatchObject({ level: "some", reachable: 2, byFamily: 2 });
  });
  it("半分以上行ければ「手伝いがあれば」。入れられなかった用事も数える", () => {
    const r = load(station).response;
    const errands = r.errands.map((e, i) => (i === 0 ? { ...e, unassigned: 2 } : e));
    expect(verdictOf({ ...r, errands })).toEqual({ level: "some", reachable: 4, byFamily: 0, total: 6, fitted: 4 });
  });
});

describe("困るところ", () => {
  it("全部行けるときは空。行けない用事は、曜日をまとめて理由と根拠のデータを付ける", () => {
    expect(troublesOf(load(station).response)).toEqual([]);
    const { response } = load(hill);
    const troubles = troublesOf(response);
    const days = troubles.reduce((n, t) => n + t.weekdays.length, 0);
    const { reachable, total } = verdictOf(response);
    expect(days).toBe(total - reachable);
    expect(new Set(troubles.map((t) => t.key)).size).toBe(troubles.length);
    expect(troubles.flatMap((t) => t.reasons)).toContainEqual({ code: "TOO_STEEP", basis: "elevation" });
  });
});

it("同じ日の用事の時間が重なっていれば、その曜日を返す", () => {
  for (const d of [hamlet, hill, station]) expect(overlappingDays(load(d).response)).toEqual([]);
  // 同じ用事を同じ日にもう1つ入れて、わざと重ねる
  const response = structuredClone(load(hill).response);
  const busy = response.week.find((d) => d.visits.length > 0)!;
  busy.visits.push(structuredClone(busy.visits[0]!));
  expect(overlappingDays(response)).toEqual([busy.weekday]);
});

it("土日の病院や役場には、開いているか確かめるように書く（買い物には書かない）", () => {
  expect(mayBeClosed("city_office", "sun")).toBe(true);
  expect(mayBeClosed("hospital", "wed")).toBe(false);
  expect(mayBeClosed("supermarket", "sun")).toBe(false);
  expect([minutes(8), minutes(60), minutes(112)]).toEqual(["8分", "1時間", "1時間52分"]);
});
