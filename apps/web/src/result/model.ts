// 結果の画面で使う計算（純粋な関数）。

import { legFareText } from "./railFare";
import type { components } from "../api/schema.gen";
import { minuteOfDay, minutes } from "../format";
import { decodePolyline, pointAtFraction } from "../map/polyline";
import type { LonLat } from "../map/types";

type S = components["schemas"];
export type Response = S["RehearsalResponse"];
export type Leg = S["LegOut"];
export type Visit = S["VisitOut"];
export type DayPlan = S["DayPlanOut"];
export type CostLine = S["CostLine"];
export type Errand = S["ErrandOut"];
export type Option = S["OptionOut"];
export type Outcome = S["OutcomeOut"];

export function legsById(response: Response): Map<string, Leg> {
  return new Map(response.legs.map((l) => [l.id, l]));
}

export function visitLegIds(visit: Visit): string[] {
  return [...visit.outbound.leg_ids, ...visit.return_trip.leg_ids];
}

export interface Summary {
  /** 1週間の移動費 */
  weekYen: number;
  /** バスや列車と歩きか、家族の車で行ける回数（1週間） */
  reachable: number;
  /** タクシーか送迎の回数（片道・1週間） */
  assistedTrips: number;
  taxiTrips: number;
  pickups: number;
  /** タクシーが要る用事（予定に入れた回のどれかが、バスと歩きでも家族の車でも行けない） */
  unreachableErrands: number;
  errands: number;
  /** 運賃が分からない区間の数（0 でなければ、1週間の移動費は実際より安く出ている） */
  fareUnknownLegs: number;
}

/** タクシーを使わずに行って帰れる */
export const reached = (v: Visit) => v.status === "GREEN" || v.status === "FAMILY";

export function summarize(response: Response, withSupport: boolean): Summary {
  const cost = response.week_cost;
  const needTaxi = new Set(
    response.week
      .flatMap((d) => d.visits)
      .filter((v) => !reached(v))
      .map((v) => v.errand_id),
  );
  const burden = response.family_burden;
  return {
    weekYen: withSupport ? cost.with_support : cost.without_support,
    reachable: outcomeOf(response).reachable,
    assistedTrips: burden.pickups + burden.taxi_trips,
    taxiTrips: burden.taxi_trips,
    pickups: burden.pickups,
    unreachableErrands: needTaxi.size,
    errands: response.errands.length,
    fareUnknownLegs: cost.fare_unknown_leg_ids.length,
  };
}

/** 結果の要点（案の結果と比べるため）。計算側の outcome_of と同じ数え方 */
export function outcomeOf(response: Response): Outcome {
  const visits = response.week.flatMap((d) => d.visits);
  return {
    reachable: visits.filter(reached).length,
    total: visits.length + response.errands.reduce((n, e) => n + e.unassigned, 0),
    yen_with_support: response.week_cost.with_support,
    yen_without_support: response.week_cost.without_support,
    taxi_trips: response.family_burden.taxi_trips,
    pickups: response.family_burden.pickups,
  };
}

/** 費用の内訳（支援なしなら運賃の行だけ） */
export function costLines(response: Response, withSupport: boolean): CostLine[] {
  return response.week_cost.items.filter((i) => withSupport || i.kind === "fare");
}

function legSignature(leg: Leg): string {
  return [leg.mode, leg.route_name ?? "", leg.from_name, leg.to_name, leg.start_time, leg.end_time].join("|");
}

/** 再計算で変わった区間（新しい結果の区間のうち、前の結果に同じものが無いもの） */
export function changedLegIds(previous: Response | null, next: Response): string[] {
  if (!previous) return [];
  const before = new Set(previous.legs.map(legSignature));
  return next.legs.filter((l) => !before.has(legSignature(l))).map((l) => l.id);
}

// --- 1日をたどる ---

export type StepKind = "walk" | "ride" | "taxi" | "wait" | "errand" | "family";

export interface TraceStep {
  kind: StepKind;
  /** その日の 0 時からの分 */
  start: number;
  end: number;
  message: string;
  legId: string | null;
  /** 線（歩く・乗る・タクシー）か、止まっている場所 */
  path: LonLat[];
}

function legStep(leg: Leg): TraceStep {
  const start = minuteOfDay(leg.start_time);
  const end = minuteOfDay(leg.end_time);
  const path = decodePolyline(leg.geometry);
  if (leg.mode === "WALK") {
    return { kind: "walk", start, end, legId: leg.id, path, message: `${leg.to_name}まで${minutes(end - start)}歩く` };
  }
  if (leg.mode === "TAXI") {
    const time = leg.fare_estimated ? `約${minutes(end - start)}、料金は概算` : minutes(end - start);
    return { kind: "taxi", start, end, legId: leg.id, path, message: `タクシーで${leg.to_name}へ（${time}）` };
  }
  return {
    kind: "ride",
    start,
    end,
    legId: leg.id,
    path,
    message: `${leg.route_name ?? (leg.mode === "RAIL" ? "列車" : "バス")}に乗る（${leg.from_name}→${leg.to_name}、${[minutes(end - start), legFareText(leg)].filter(Boolean).join("、")}）`,
  };
}

function waitStep(start: number, end: number, at: LonLat | undefined, where: string): TraceStep | null {
  if (end - start < 1 || !at) return null;
  return { kind: "wait", start, end, legId: null, path: [at], message: `${where}で${minutes(end - start)}待つ` };
}

/** 1回の用事の、家を出てから帰るまでの流れ */
export function traceSteps(visit: Visit, legs: Map<string, Leg>, place: LonLat | null): TraceStep[] {
  const steps: TraceStep[] = [];
  const errandStart = minuteOfDay(visit.errand_start);
  const errandEnd = minuteOfDay(visit.errand_end);
  const pick = (ids: string[]) => ids.map((id) => legs.get(id)).filter((l): l is Leg => Boolean(l));

  const add = (trip: Visit["outbound"], ready: number | null, arriveBy: number | null) => {
    const tripLegs = pick(trip.leg_ids);
    if (trip.by === "family" || tripLegs.length === 0) {
      const at = place ? [place] : [];
      const start = ready ?? errandStart - 20;
      steps.push({ kind: "family", start, end: start + 20, legId: null, path: at, message: ready === null ? "家族の車で送ってもらう" : "家族の車で家に帰る" });
      return;
    }
    let previous = ready;
    for (const leg of tripLegs) {
      const step = legStep(leg);
      if (previous !== null) {
        const w = waitStep(previous, step.start, step.path[0], leg.from_name);
        if (w) steps.push(w);
      }
      steps.push(step);
      previous = step.end;
    }
    if (arriveBy !== null && previous !== null) {
      const last = steps[steps.length - 1]?.path;
      const w = waitStep(previous, arriveBy, last?.[last.length - 1], visit.place_name);
      if (w) steps.push(w);
    }
  };

  add(visit.outbound, null, errandStart);
  steps.push({
    kind: "errand",
    start: errandStart,
    end: errandEnd,
    legId: null,
    path: place ? [place] : [],
    message: `${visit.place_name}で用事`,
  });
  add(visit.return_trip, errandEnd, null);
  return steps.sort((a, b) => a.start - b.start);
}

export interface TracePoint {
  position: LonLat | null;
  message: string;
  step: TraceStep | null;
}

/** 時刻 minute（その日の 0 時からの分）にいる場所と、していること */
export function traceAt(steps: TraceStep[], minute: number): TracePoint {
  const first = steps[0];
  const last = steps[steps.length - 1];
  if (!first || !last) return { position: null, message: "", step: null };
  if (minute < first.start) return { position: first.path[0] ?? null, message: "家にいる", step: null };
  if (minute > last.end) {
    const p = last.path[last.path.length - 1] ?? null;
    return { position: p, message: "家に帰った", step: null };
  }
  const step = steps.find((s) => minute >= s.start && minute <= s.end) ?? steps.filter((s) => s.end <= minute).pop();
  if (!step) return { position: null, message: "", step: null };
  if (step.path.length < 2) return { position: step.path[0] ?? null, message: step.message, step };
  const t = step.end > step.start ? Math.min(1, Math.max(0, (minute - step.start) / (step.end - step.start))) : 1;
  return { position: pointAtFraction(step.path, t), message: step.message, step };
}
