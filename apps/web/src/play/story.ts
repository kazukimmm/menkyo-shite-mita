// 「免許を返した1週間」の体験の進み方（純粋な関数）。
// 計算の結果（時刻・運賃・タクシー代）だけを使う。結果に無い出来事は作らない。

import type { RehearsalRequest } from "../api/client";
import { WEEKDAYS, type ReasonCode, type Weekday } from "../reasons";
import { outcomeOf, traceSteps, type DayPlan, type Leg, type Response, type TraceStep, type Visit } from "../result/model";

/** バスで行けないときの選び方。move = バスや列車で行ける曜日・時刻に変える */
export type Choice = "move" | "taxi" | "family" | "skip";
/** その用事に、行きも帰りもバスや列車と歩きで行ける日 */
export type TransitDay = Response["errands"][number]["transit_days"][number];
/** バスで行けないのはどこか */
export type Gap = "both" | "outbound" | "return";

export interface VisitStage {
  kind: "visit";
  key: string;
  day: DayPlan;
  visit: Visit;
  /** null なら、行きも帰りもバスと歩きか、家族の車で行ける */
  gap: Gap | null;
  /** 足りない分をタクシーにしたときの額（支援を使う前）。タクシーの区間が無ければ null */
  taxiYen: number | null;
  taxiEstimated: boolean;
  /** この用事を変えられる先（バスや列車で行ける日。ほかの用事と時間が重なる日は除く）。無ければ null */
  move: TransitDay | null;
}
export interface ClosedStage {
  kind: "closed";
  key: string;
  weekday: Weekday;
  category: Visit["category"];
  placeName: string | null;
}
export interface RestStage {
  kind: "rest";
  key: string;
  weekdays: Weekday[];
}
export type Stage = VisitStage | ClosedStage | RestStage;

const byTransit = (t: Visit["outbound"]) => t.by === "transit";

export function gapOf(v: Visit): Gap | null {
  if (v.status === "FAMILY") return null;
  const out = byTransit(v.outbound);
  const back = byTransit(v.return_trip);
  if (out && back) return null;
  if (!out && !back) return "both";
  return out ? "return" : "outbound";
}

function taxiLegs(v: Visit, legs: Map<string, Leg>): Leg[] {
  return [...v.outbound.leg_ids, ...v.return_trip.leg_ids]
    .map((id) => legs.get(id))
    .filter((l): l is Leg => l?.mode === "TAXI");
}

/** 曜日を決めたのに、行き先が開いていなくて入れられなかった予定 */
export function closedErrands(request: RehearsalRequest, response: Response): ClosedStage[] {
  return request.errands.flatMap((e, i) => {
    const result = response.errands[i];
    if (!e.weekdays || !result || result.category !== e.category) return [];
    return e.weekdays
      .filter((w) => result.days.some((d) => d.weekday === w && !d.available))
      .map((weekday) => ({
        kind: "closed" as const,
        key: `closed-${i}-${weekday}`,
        weekday,
        category: e.category,
        placeName: result.place?.name ?? null,
      }));
  });
}

/** 元の曜日に近い順（同じ曜日 → 次の日 → …）に見て、ほかの用事と重ならない行ける日を選ぶ */
function moveTo(from: Weekday, days: TransitDay[], taken: Span[], errandId: string, family: Weekday[]): TransitDay | null {
  const at = (w: Weekday) => WEEKDAYS.indexOf(w);
  // 家族が送れる日には動かさない（その日はバスを使わない）
  const near = days.filter((d) => !family.includes(d.weekday)).sort((a, b) => ((at(a.weekday) - at(from) + 7) % 7) - ((at(b.weekday) - at(from) + 7) % 7));
  return (
    near.find((d) =>
      taken.every(
        (t) => t.weekday !== d.weekday || (t.errandId !== errandId && (t.end <= d.leaves_home_at || d.back_home_at <= t.start)),
      ),
    ) ?? null
  );
}

interface Span {
  weekday: Weekday;
  errandId: string;
  start: string;
  end: string;
}

/** 月曜から順に、用事のある場面と、予定のない日（続くときは1つにまとめる）を並べる */
export function buildStages(request: RehearsalRequest, response: Response, legs: Map<string, Leg>): Stage[] {
  const closed = closedErrands(request, response);
  const stages: Stage[] = [];
  const family = response.week.filter((d) => d.family_pickup).map((d) => d.weekday);
  // 出かけている時間。バスで行ける用事を先に置き、変えた先も足していく（同じ便に2つ重ねない）
  const taken: Span[] = response.week.flatMap((day) =>
    day.visits
      .filter((v) => gapOf(v) === null)
      .map((v) => ({
        weekday: day.weekday,
        errandId: v.errand_id,
        start: v.outbound.start_time ?? v.errand_start,
        end: v.return_trip.end_time ?? v.errand_end,
      })),
  );
  for (const day of response.week) {
    const missed = closed.filter((c) => c.weekday === day.weekday);
    if (day.visits.length === 0 && missed.length === 0) {
      const last = stages[stages.length - 1];
      if (last?.kind === "rest") last.weekdays.push(day.weekday);
      else stages.push({ kind: "rest", key: `rest-${day.date}`, weekdays: [day.weekday] });
      continue;
    }
    stages.push(...missed);
    for (const visit of day.visits) {
      const taxi = taxiLegs(visit, legs);
      const gap = gapOf(visit);
      const days = response.errands.find((e) => e.errand_id === visit.errand_id)?.transit_days ?? [];
      const move = gap ? moveTo(day.weekday, days, taken, visit.errand_id, family) : null;
      if (move) taken.push({ weekday: move.weekday, errandId: visit.errand_id, start: move.leaves_home_at, end: move.back_home_at });
      stages.push({
        kind: "visit",
        key: `${day.date}|${visit.errand_id}`,
        day,
        visit,
        gap,
        taxiYen: taxi.length ? taxi.reduce((sum, l) => sum + (l.fare_yen ?? 0), 0) : null,
        taxiEstimated: taxi.some((l) => l.fare_estimated),
        move,
      });
    }
  }
  return stages;
}

/** 選んだ行き方での、その日の流れ。やめたとき・別の日時に変えたときは空 */
export function stepsFor(stage: VisitStage, choice: Choice | null, legs: Map<string, Leg>): TraceStep[] {
  if (choice === "skip" || choice === "move") return [];
  // バス停が目の前のときの「0分歩く」は出さない
  const steps = traceSteps(stage.visit, legs, null).filter((s) => s.kind !== "walk" || s.end - s.start >= 0.5);
  if (choice !== "family") return steps;
  return steps.map((s) => (s.kind === "taxi" ? { ...s, kind: "family", message: "家族の車で送ってもらう" } : s));
}

export interface Tally {
  /** 行けた用事 */
  done: number;
  skipped: number;
  closed: number;
  /** 使ったお金（支援を使う前） */
  yen: number;
  fareUnknown: boolean;
  walkMeters: number;
  waitMinutes: number;
  /** タクシー・家族に頼んだ片道の数 */
  taxiRides: number;
  familyRides: number;
  /** バスや列車に合わせて、曜日か時刻を変えた用事 */
  moved: number;
}

const EMPTY: Tally = {
  done: 0,
  skipped: 0,
  closed: 0,
  yen: 0,
  fareUnknown: false,
  walkMeters: 0,
  waitMinutes: 0,
  taxiRides: 0,
  familyRides: 0,
  moved: 0,
};

export function tallyOf(stages: Stage[], choices: Record<string, Choice>): Tally {
  return stages.reduce<Tally>((t, s) => {
    if (s.kind === "rest") return t;
    if (s.kind === "closed") return { ...t, closed: t.closed + 1 };
    const choice = s.gap ? choices[s.key] : undefined;
    if (choice === "skip") return { ...t, skipped: t.skipped + 1 };
    if (choice === "move" && s.move) {
      return {
        ...t,
        done: t.done + 1,
        moved: t.moved + 1,
        yen: t.yen + s.move.fare_yen,
        fareUnknown: t.fareUnknown || s.move.fare_unknown,
        walkMeters: t.walkMeters + s.move.walk_distance_m,
        waitMinutes: t.waitMinutes + s.move.wait_minutes,
      };
    }
    const trips = [s.visit.outbound, s.visit.return_trip];
    const own = trips.filter(byTransit);
    const byFamily = trips.filter((x) => x.by === "family").length;
    const asked = trips.length - own.length - byFamily;
    return {
      ...t,
      done: t.done + 1,
      yen: t.yen + own.reduce((sum, x) => sum + x.fare_yen, 0) + (choice === "taxi" ? (s.taxiYen ?? 0) : 0),
      fareUnknown: t.fareUnknown || own.some((x) => x.fare_unknown),
      walkMeters: t.walkMeters + own.reduce((sum, x) => sum + x.walk_distance_m, 0),
      waitMinutes: t.waitMinutes + own.reduce((sum, x) => sum + x.wait_minutes, 0),
      taxiRides: t.taxiRides + (choice === "taxi" ? asked : 0),
      familyRides: t.familyRides + byFamily + (choice === "family" ? asked : 0),
    };
  }, EMPTY);
}

// --- 結果のひとこと ---

export type VerdictLevel = "good" | "some" | "hard";
export interface Verdict {
  level: VerdictLevel;
  /** バスと歩きか、家族の車で行けた回数 ／ 1週間に行きたい回数 */
  reachable: number;
  /** そのうち、家族の車で行った回数 */
  byFamily: number;
  total: number;
  /** 曜日や時刻をバスや列車に合わせたときに行ける回数。合わせる案が無ければ reachable と同じ */
  fitted: number;
}

// 仮: 全部行ければ good、半分以上なら some、それより少なければ hard。docs/open-questions.md #81
export function verdictOf(response: Response): Verdict {
  const { reachable, total } = outcomeOf(response);
  const level = total > 0 && reachable === total ? "good" : reachable * 2 >= total && reachable > 0 ? "some" : "hard";
  const fitted = Math.max(reachable, ...response.options.filter((o) => o.kind === "timetable").map((o) => o.outcome.reachable));
  const byFamily = response.week.flatMap((d) => d.visits).filter((v) => v.status === "FAMILY").length;
  return { level, reachable, byFamily, total, fitted };
}

// --- 困るところ ---

/** 答えの根拠にしたデータ */
export type Basis = "timetable" | "elevation" | "road" | "hours";
const BASIS_OF: Record<ReasonCode, Basis> = {
  NO_RETURN_TRIP: "timetable",
  NO_OUTBOUND_TRIP: "timetable",
  NO_SERVICE_THAT_DAY: "timetable",
  TOO_STEEP: "elevation",
  TOO_FAR_WALK: "road",
  PLACE_CLOSED: "hours",
};

export interface Trouble {
  key: string;
  category: Visit["category"];
  placeName: string;
  weekdays: Weekday[];
  gap: Gap;
  reasons: { code: ReasonCode; basis: Basis }[];
}

/** バスや列車と歩きでも、家族の車でも行けない用事。同じ用事・同じ理由の曜日は1つにまとめる */
export function troublesOf(response: Response): Trouble[] {
  const found = new Map<string, Trouble>();
  for (const day of response.week) {
    for (const v of day.visits) {
      const gap = gapOf(v);
      if (gap === null) continue;
      const key = [v.errand_id, gap, ...v.reasons].join("|");
      const same = found.get(key);
      if (same) same.weekdays.push(day.weekday);
      else
        found.set(key, {
          key,
          category: v.category,
          placeName: v.place_name,
          weekdays: [day.weekday],
          gap,
          reasons: v.reasons.map((code) => ({ code, basis: BASIS_OF[code] })),
        });
    }
  }
  return [...found.values()];
}

/** 同じ日の中で、時間が重なっている用事の曜日 */
export function overlappingDays(response: Response): Weekday[] {
  return response.week
    .filter((d) => {
      const spans = d.visits
        .map((v) => [v.outbound.start_time ?? v.errand_start, v.return_trip.end_time ?? v.errand_end] as const)
        .sort((a, b) => a[0].localeCompare(b[0]));
      return spans.some((s, i) => i > 0 && s[0] < spans[i - 1]![1]);
    })
    .map((d) => d.weekday);
}
