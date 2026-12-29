import { describe, expect, it } from "vitest";

import demo from "../../../../data/fixtures/demo/home-hill_SAMPLE.json";
import type { RehearsalResponse } from "../api/client";
import { decodePolyline, lengthM, slice } from "./polyline";
import { LINE_STYLE, legLines, routeColor, routeMarkers, ROUTE_COLORS, type Leg } from "./routeStyle";

const response = demo.response as unknown as RehearsalResponse;

function encode(points: [number, number][]): string {
  // テスト用の簡単なエンコーダー（[経度, 緯度]）
  let out = "";
  let pLat = 0;
  let pLon = 0;
  const one = (v: number) => {
    let n = v < 0 ? ~(v << 1) : v << 1;
    while (n >= 0x20) {
      out += String.fromCharCode((0x20 | (n & 0x1f)) + 63);
      n >>= 5;
    }
    out += String.fromCharCode(n + 63);
  };
  for (const [lon, lat] of points) {
    const la = Math.round(lat * 1e5);
    const lo = Math.round(lon * 1e5);
    one(la - pLat);
    one(lo - pLon);
    pLat = la;
    pLon = lo;
  }
  return out;
}

const base: Leg = {
  id: "w1",
  mode: "WALK",
  from_name: "家",
  to_name: "バス停",
  start_time: "2027-01-18T08:00:00+09:00",
  end_time: "2027-01-18T08:10:00+09:00",
  distance_m: 0,
  geometry: "",
  route_name: null,
  fare_yen: 0, fare_estimated: false,
      fare_parts: [],
      fare_with_previous: false,
  wait_minutes: 0,
  elevation: null,
  steep_sections: [],
};

describe("polyline", () => {
  it("Google 形式をほどく（公式の例）", () => {
    expect(decodePolyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")).toEqual([
      [-120.2, 38.5],
      [-120.95, 40.7],
      [-126.453, 43.252],
    ]);
  });

  it("距離で切り出す", () => {
    const line: [number, number][] = [
      [133, 33],
      [133.01, 33],
    ];
    const part = slice(line, 100, 300);
    expect(lengthM(part)).toBeCloseTo(200, 0);
  });
});

describe("legLines（見た目の決まり）", () => {
  const line: [number, number][] = [
    [133, 33],
    [133.01, 33],
  ];
  const geometry = encode(line);

  it("歩く区間は灰色の点線で、急坂の部分だけ赤の線を重ねる", () => {
    const length = lengthM(line);
    const leg: Leg = {
      ...base,
      geometry,
      distance_m: length * 2, // 区間の距離と線の長さが違っても、割合で合わせる
      steep_sections: [{ start_m: length, end_m: length * 1.5, max_grade_percent: 14, grade_percent: 12 }],
    };
    const lines = legLines(leg);
    expect(lines[0]).toMatchObject({ kind: "walk", dashed: true, color: LINE_STYLE.walk.color });
    expect(lines[1]).toMatchObject({ kind: "steep", dashed: false, color: LINE_STYLE.steep.color, legId: "w1" });
    expect(lengthM(lines[1]!.coordinates)).toBeCloseTo(length / 4, 0);
  });

  it("バスは路線ごとの色の実線、タクシーはオレンジの太線", () => {
    const bus = legLines({ ...base, mode: "BUS", route_name: "1 架空線", geometry })[0];
    expect(bus).toMatchObject({ kind: "transit", dashed: false, color: routeColor("1 架空線") });
    expect(ROUTE_COLORS).toContain(bus?.color);
    const taxi = legLines({ ...base, mode: "TAXI", geometry })[0];
    expect(taxi).toMatchObject({ kind: "taxi", color: LINE_STYLE.taxi.color });
    expect(taxi!.width).toBeGreaterThan(bus!.width);
  });

  it("同じ路線は同じ色、乗るバス停に「◯分待ち」と路線名を出す", () => {
    expect(routeColor("2 奥集落線")).toBe(routeColor("2 奥集落線"));
    const markers = routeMarkers([{ ...base, mode: "BUS", route_name: "1 架空線", geometry, wait_minutes: 12 }]);
    expect(markers.map((m) => m.text)).toEqual(["12分待ち", "1 架空線"]);
    expect(markers[0]?.position).toEqual(line[0]);
  });

  it("見本の結果の区間がすべて線になる", () => {
    const lines = response.legs.flatMap(legLines);
    expect(new Set(lines.map((l) => l.legId)).size).toBe(response.legs.length);
  });
});
