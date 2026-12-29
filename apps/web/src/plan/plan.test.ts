import { describe, expect, it } from "vitest";

import settings from "../../../../config/rehearsal.yaml?raw";
import { buildRequest, DEFAULT_PROFILE, detailText, fromErrand, profileOf, toErrand, WALK_SPEED_MPS, walkMinutes, whenText, type PlanItem } from "./plan";

const item = (change: Partial<PlanItem> = {}): PlanItem => ({
  category: "hospital",
  weekdays: ["mon"],
  when: { kind: "am" },
  timesPerWeek: 1,
  place: null,
  ...change,
});

describe("予定 → 計算の入力", () => {
  it("曜日・時刻・場所を、そのまま入力にする", () => {
    const errand = toErrand(item({ weekdays: ["thu", "mon"], when: { kind: "at", time: "09:30", stay: 120 }, place: { id: "h1", name: "病院" } }));
    expect(errand).toEqual({
      category: "hospital",
      weekdays: ["mon", "thu"],
      window: { start: "09:30", end: "11:30" },
      stay_minutes: 120,
      place_id: "h1",
    });
  });

  it("「いつでもいい」は曜日を送らず、行きやすい日に入れてもらう", () => {
    expect(toErrand(item({ weekdays: [], when: { kind: "any" }, timesPerWeek: 2 }))).toEqual({ category: "hospital", times_per_week: 2 });
  });

  it("入力から予定に戻せる（予定を変えてやり直すため）", () => {
    const items = [
      item({ weekdays: ["mon", "thu"], when: { kind: "at", time: "09:30", stay: 60 } }),
      item({ when: { kind: "pm" } }),
      item({ weekdays: [], when: { kind: "any" }, timesPerWeek: 3 }),
    ];
    expect(items.map(toErrand).map(fromErrand)).toEqual(items);
    // 選べる形に当てはまらない時間帯も、消さずに持つ
    const errand = { category: "clinic", times_per_week: 1, window: { start: "15:00", end: "18:00" } } as const;
    expect(toErrand(fromErrand(errand))).toEqual(errand);
    const request = buildRequest({ lat: 1, lon: 2, label: "x" }, items, { ...DEFAULT_PROFILE, family: ["sun", "mon"] });
    expect(request.family_pickup_days).toEqual(["mon", "sun"]);
    expect(profileOf(request)).toEqual({ ...DEFAULT_PROFILE, family: ["mon", "sun"] });
  });

  it("画面の言葉", () => {
    expect(whenText({ kind: "at", time: "09:30", stay: 60 })).toBe("9:30から");
    expect(detailText(item())).toBe("午前"); // 曜日を決めたら、その曜日に1回ずつ
    expect(detailText(item({ weekdays: [], timesPerWeek: 2 }), "、")).toBe("午前、週2回");
  });

  it("歩く速さは、計算の設定と同じ", () => {
    expect(Number(/^walk_speed_mps: ([\d.]+)/m.exec(settings)?.[1])).toBe(WALK_SPEED_MPS);
    expect(walkMinutes(800)).toBe(13);
  });
});
