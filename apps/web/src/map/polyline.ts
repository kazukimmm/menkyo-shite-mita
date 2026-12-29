// エンコード済みポリライン（精度 1e-5）と、線の上の距離の計算。

import type { Bounds, LonLat } from "./types";

/** Google 形式のポリラインを [経度, 緯度] の並びにする */
export function decodePolyline(encoded: string, precision = 5): LonLat[] {
  const factor = 10 ** precision;
  const points: LonLat[] = [];
  let index = 0;
  let lat = 0;
  let lon = 0;
  const next = (): number => {
    let result = 0;
    let shift = 0;
    let byte: number;
    do {
      byte = encoded.charCodeAt(index++) - 63;
      result |= (byte & 0x1f) << shift;
      shift += 5;
    } while (byte >= 0x20);
    return result & 1 ? ~(result >> 1) : result >> 1;
  };
  while (index < encoded.length) {
    lat += next();
    lon += next();
    points.push([lon / factor, lat / factor]);
  }
  return points;
}

const EARTH_RADIUS_M = 6_371_008.8;
const rad = (deg: number) => (deg * Math.PI) / 180;

/** 2点の距離（m） */
export function distanceM(a: LonLat, b: LonLat): number {
  const dLat = rad(b[1] - a[1]);
  const dLon = rad(b[0] - a[0]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(a[1])) * Math.cos(rad(b[1])) * Math.sin(dLon / 2) ** 2;
  return 2 * EARTH_RADIUS_M * Math.asin(Math.min(1, Math.sqrt(h)));
}

/** 始まりからの距離（m）の並び */
export function cumulative(points: LonLat[]): number[] {
  const out = [0];
  for (let i = 1; i < points.length; i++) {
    out.push((out[i - 1] ?? 0) + distanceM(points[i - 1] as LonLat, points[i] as LonLat));
  }
  return out;
}

function lerp(a: LonLat, b: LonLat, t: number): LonLat {
  return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
}

/** 線の上で、始まりから distance m の点 */
export function pointAt(points: LonLat[], distance: number, cum = cumulative(points)): LonLat {
  if (points.length === 0) return [0, 0];
  const total = cum[cum.length - 1] ?? 0;
  const d = Math.max(0, Math.min(distance, total));
  for (let i = 1; i < points.length; i++) {
    const end = cum[i] ?? 0;
    if (d <= end) {
      const start = cum[i - 1] ?? 0;
      const t = end > start ? (d - start) / (end - start) : 0;
      return lerp(points[i - 1] as LonLat, points[i] as LonLat, t);
    }
  }
  return points[points.length - 1] as LonLat;
}

/** 線の上で、割合 fraction（0〜1）の点 */
export function pointAtFraction(points: LonLat[], fraction: number): LonLat {
  const cum = cumulative(points);
  return pointAt(points, (cum[cum.length - 1] ?? 0) * fraction, cum);
}

/** 線の from m〜to m の部分を切り出す */
export function slice(points: LonLat[], from: number, to: number, cum = cumulative(points)): LonLat[] {
  if (points.length < 2 || to <= from) return [];
  const out: LonLat[] = [pointAt(points, from, cum)];
  for (let i = 1; i < points.length - 1; i++) {
    const d = cum[i] ?? 0;
    if (d > from && d < to) out.push(points[i] as LonLat);
  }
  out.push(pointAt(points, to, cum));
  return out;
}

/** 線の長さ（m） */
export function lengthM(points: LonLat[]): number {
  const cum = cumulative(points);
  return cum[cum.length - 1] ?? 0;
}

/** 点の並びを囲む範囲。点が無ければ null */
export function boundsOf(points: LonLat[]): Bounds | null {
  if (points.length === 0) return null;
  let [west, south] = points[0] as LonLat;
  let [east, north] = points[0] as LonLat;
  for (const [x, y] of points) {
    west = Math.min(west, x);
    east = Math.max(east, x);
    south = Math.min(south, y);
    north = Math.max(north, y);
  }
  return [west, south, east, north];
}
