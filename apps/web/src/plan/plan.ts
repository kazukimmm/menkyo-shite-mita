// 「1週間の予定」の形と、計算の入力（RehearsalRequest）への直し方（純粋な関数）。

import type { RehearsalRequest } from "../api/client";
import { WEEKDAYS, type PlaceCategory, type Weekday } from "../reasons";

type AgeGroup = RehearsalRequest["age_group"];
type ErrandInput = RehearsalRequest["errands"][number];
type Window = NonNullable<ErrandInput["window"]>;

export const ERRAND_CATEGORIES: PlaceCategory[] = ["hospital", "clinic", "supermarket", "pharmacy", "city_office", "community_center", "senior_center"];
/** 入れられる予定の数（API の上限と同じ） */
export const MAX_ITEMS = 10;

export interface Home {
  lat: number;
  lon: number;
  label: string;
}

/** 何時ごろ。at は時刻を決めているとき、keep は選べる形に当てはまらない時間帯（共有リンクなど）をそのまま持つ */
export type When = { kind: "any" } | { kind: "am" } | { kind: "pm" } | { kind: "at"; time: string; stay: number } | { kind: "keep"; window: Window };

export interface PlanItem {
  category: PlaceCategory;
  /** 行く曜日。空なら「いつでもいい」（行きやすい曜日に入れる） */
  weekdays: Weekday[];
  when: When;
  /** 曜日を決めていないときの、1週間の回数（曜日を決めたら、その曜日に1回ずつ） */
  timesPerWeek: number;
  place: { id: string; name: string } | null;
}

export interface Profile {
  walk: number;
  avoidSteep: boolean;
  age: AgeGroup;
  family: Weekday[];
}

export const DEFAULT_PROFILE: Profile = { walk: 800, avoidSteep: true, age: "75_84", family: [] };

// 仮: 曜日を決めないときの回数の選び方。docs/open-questions.md #34
export const REPEATS = [1, 2, 3].map((value) => ({ value, label: `週${value}回` }));

/** 午前・午後の時間帯 */
const AM: Window = { start: "06:00", end: "12:00" };
const PM: Window = { start: "12:00", end: "18:00" };

// 仮: 時刻を決めたときの、用事にかかる時間のはじめの値（分）。画面で変えられる。docs/open-questions.md #80
export const DEFAULT_STAY: Record<PlaceCategory, number> = {
  hospital: 120,
  clinic: 60,
  supermarket: 60,
  pharmacy: 30,
  city_office: 60,
  community_center: 90,
  senior_center: 120,
  other: 60,
};
export const STAY_CHOICES = [30, 60, 90, 120, 180];

export const WALK_CHOICES = [300, 500, 800, 1000, 1500];
/** 歩く速さ（m/秒）。config/rehearsal.yaml の walk_speed_mps と同じ（テストが確かめる） */
export const WALK_SPEED_MPS = 1.0;
export const walkMinutes = (m: number) => Math.round(m / WALK_SPEED_MPS / 60);

/** よくある1週間（何も思いつかないときの下書き） */
export const TEMPLATE: PlanItem[] = [
  { category: "hospital", weekdays: ["tue"], when: { kind: "am" }, timesPerWeek: 1, place: null },
  { category: "supermarket", weekdays: ["fri"], when: { kind: "am" }, timesPerWeek: 1, place: null },
];

export const sortDays = (days: Weekday[]) => WEEKDAYS.filter((d) => days.includes(d));

export function minutesOf(time: string): number {
  const [h, m] = time.split(":").map(Number);
  return (h ?? 0) * 60 + (m ?? 0);
}
const clock = (total: number) => `${String(Math.floor(total / 60)).padStart(2, "0")}:${String(total % 60).padStart(2, "0")}`;

function windowOf(when: When): Window | null {
  switch (when.kind) {
    case "any":
      return null;
    case "am":
      return AM;
    case "pm":
      return PM;
    case "at":
      // 始まりの時刻が動かないように、時間帯をちょうどかかる時間にする
      return { start: when.time, end: clock(Math.min(24 * 60, minutesOf(when.time) + when.stay)) };
    case "keep":
      return when.window;
  }
}

export function toErrand(item: PlanItem): ErrandInput {
  const days = sortDays(item.weekdays);
  const window = windowOf(item.when);
  return {
    category: item.category,
    ...(days.length ? { weekdays: days } : { times_per_week: item.timesPerWeek }),
    ...(window ? { window } : {}),
    ...(item.when.kind === "at" ? { stay_minutes: item.when.stay } : {}),
    ...(item.place ? { place_id: item.place.id } : {}),
  };
}

function whenOf(e: ErrandInput): When {
  const w = e.window;
  if (!w) return { kind: "any" };
  const same = (x: Window) => x.start === w.start && x.end === w.end;
  if (same(AM)) return { kind: "am" };
  if (same(PM)) return { kind: "pm" };
  if (e.stay_minutes && minutesOf(w.end) - minutesOf(w.start) === e.stay_minutes) {
    return { kind: "at", time: w.start, stay: e.stay_minutes };
  }
  return { kind: "keep", window: w };
}

/** 計算の入力 → 予定（「予定を変える」で、前の入力から始めるため） */
export function fromErrand(e: ErrandInput): PlanItem {
  const weekdays = sortDays(e.weekdays ?? []);
  return {
    category: e.category,
    weekdays,
    when: whenOf(e),
    timesPerWeek: e.times_per_week ?? 1,
    place: e.place_id ? { id: e.place_id, name: "えらんだ場所" } : null,
  };
}

export function buildRequest(home: Home, items: PlanItem[], profile: Profile): RehearsalRequest {
  return {
    home: { lat: home.lat, lon: home.lon },
    errands: items.map(toErrand),
    walk: { max_meters: profile.walk, avoid_steep: profile.avoidSteep },
    age_group: profile.age,
    family_pickup_days: sortDays(profile.family),
  };
}

export function profileOf(r: RehearsalRequest): Profile {
  return {
    walk: r.walk.max_meters,
    avoidSteep: r.walk.avoid_steep ?? false,
    age: r.age_group,
    family: r.family_pickup_days ?? [],
  };
}

export function whenText(when: When): string {
  switch (when.kind) {
    case "any":
      return "何時でも";
    case "am":
      return "午前";
    case "pm":
      return "午後";
    case "at":
      return `${when.time.replace(/^0/, "")}から`;
    case "keep":
      return `${when.window.start}〜${when.window.end}`;
  }
}

/** 予定の細かい所を短く：「午前」「午前・週2回」。曜日を決めているときは、回数を書かない */
export function detailText(item: PlanItem, separator = "・"): string {
  return [whenText(item.when), ...(item.weekdays.length ? [] : [`週${item.timesPerWeek}回`])].join(separator);
}
