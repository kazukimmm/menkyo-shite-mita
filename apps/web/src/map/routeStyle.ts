// 区間（legs）を地図の線と印に変える。見た目の決まりはここだけに書く。
//  - 歩く：灰色の点線。急坂（steep_sections）の部分だけ赤
//  - バス・電車：路線ごとの色の実線と路線名
//  - 待ち時間：乗るバス停に「◯分待ち」
//  - タクシー：オレンジの太線

import type { components } from "../api/schema.gen";
import { minutes } from "../format";
import { boundsOf, cumulative, decodePolyline, pointAtFraction, slice } from "./polyline";
import type { Bounds, LonLat, MapMarker, RouteLine } from "./types";

export type Leg = components["schemas"]["LegOut"];

export const LINE_STYLE = {
  walk: { color: "#5c5c5c", width: 4, dashed: true },
  steep: { color: "#c4161c", width: 6, dashed: false },
  taxi: { color: "#e46a00", width: 8, dashed: false },
} as const;

// 路線の色（淡い地図の上で見分けやすく、赤〔急坂〕とオレンジ〔タクシー〕を避けた色）
export const ROUTE_COLORS = ["#1f5fbf", "#0b7a4b", "#6b3fa0", "#00738a", "#7a5a00", "#b0306a"];
export const TRANSIT_WIDTH = 6;
/** これより短い待ちは印を出さない（分） */
export const MIN_WAIT_BADGE = 1;

export function routeColor(routeName: string | null): string {
  const name = routeName ?? "";
  let hash = 0;
  for (const ch of name) hash = (hash * 31 + (ch.codePointAt(0) ?? 0)) >>> 0;
  return ROUTE_COLORS[hash % ROUTE_COLORS.length] ?? ROUTE_COLORS[0]!;
}

export function isTransit(leg: Leg): boolean {
  return leg.mode === "BUS" || leg.mode === "RAIL" || leg.mode === "TRAM" || leg.mode === "FERRY";
}

/** 1つの区間を地図の線にする（歩く区間は急坂の部分を分ける） */
export function legLines(leg: Leg): RouteLine[] {
  const points = decodePolyline(leg.geometry);
  if (points.length < 2) return [];
  if (leg.mode === "TAXI") {
    return [{ id: leg.id, legId: leg.id, kind: "taxi", coordinates: points, ...LINE_STYLE.taxi }];
  }
  if (isTransit(leg)) {
    return [
      {
        id: leg.id,
        legId: leg.id,
        kind: "transit",
        coordinates: points,
        color: routeColor(leg.route_name),
        width: TRANSIT_WIDTH,
        dashed: false,
      },
    ];
  }
  const lines: RouteLine[] = [{ id: leg.id, legId: leg.id, kind: "walk", coordinates: points, ...LINE_STYLE.walk }];
  if (leg.steep_sections.length === 0) return lines;
  // 急坂の位置は区間の距離（distance_m）で来るので、線の長さに合わせて伸び縮みさせる
  const cum = cumulative(points);
  const length = cum[cum.length - 1] ?? 0;
  const scale = leg.distance_m > 0 ? length / leg.distance_m : 1;
  leg.steep_sections.forEach((s, i) => {
    const part = slice(points, s.start_m * scale, s.end_m * scale, cum);
    if (part.length >= 2) {
      lines.push({ id: `${leg.id}#steep${i}`, legId: leg.id, kind: "steep", coordinates: part, ...LINE_STYLE.steep });
    }
  });
  return lines;
}

export function routeLines(legs: Leg[]): RouteLine[] {
  return legs.flatMap(legLines);
}

/** 待ち時間の印と路線名の印 */
export function routeMarkers(legs: Leg[]): MapMarker[] {
  const markers: MapMarker[] = [];
  for (const leg of legs) {
    if (!isTransit(leg)) continue;
    const points = decodePolyline(leg.geometry);
    const start = points[0];
    if (!start) continue;
    if (leg.wait_minutes >= MIN_WAIT_BADGE) {
      markers.push({
        id: `${leg.id}#wait`,
        position: start,
        kind: "wait",
        text: `${minutes(leg.wait_minutes)}待ち`,
        label: `${leg.from_name}で${minutes(leg.wait_minutes)}待つ`,
      });
    }
    markers.push({
      id: `${leg.id}#route`,
      position: pointAtFraction(points, 0.5),
      kind: "route",
      text: leg.route_name ?? "バス",
      label: `${leg.route_name ?? "バス"}（${leg.from_name}→${leg.to_name}）`,
    });
  }
  return markers;
}

export function boundsOfLegs(legs: Leg[], extra: LonLat[] = []): Bounds | null {
  return boundsOf([...legs.flatMap((l) => decodePolyline(l.geometry)), ...extra]);
}

export function legStart(leg: Leg): LonLat | null {
  return decodePolyline(leg.geometry)[0] ?? null;
}

export function legEnd(leg: Leg): LonLat | null {
  const points = decodePolyline(leg.geometry);
  return points[points.length - 1] ?? null;
}
