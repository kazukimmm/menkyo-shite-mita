import { describe, expect, it } from "vitest";

import demo from "../../../data/fixtures/demo/home-hill_SAMPLE.json";
import type { RehearsalRequest } from "./api/client";
import { parseRoute } from "./router";
import { decodeShare, encodeShare } from "./share";

const request = demo.request as unknown as RehearsalRequest;

describe("結果の画面の URL", () => {
  it("入力を # 以降に入れ、取り出すと元に戻る（日本語も）", () => {
    const hash = encodeShare({ request, label: "坂の上の家（SAMPLE）" });
    expect(hash.startsWith("#/r/")).toBe(true);
    expect(hash.slice(4)).not.toMatch(/[+/=]/);
    expect(decodeShare(hash)).toEqual({ request, label: "坂の上の家（SAMPLE）" });
  });

  it("前の形（月の回数）のリンクは、1週間の回数に直して開く", () => {
    const errands = [
      { category: "supermarket", per_month: 8 },
      { category: "pharmacy", per_month: 1 },
      { category: "hospital", per_month: 4, weekdays: ["mon"] },
    ];
    const old = encodeShare({ request: { ...request, errands } as unknown as RehearsalRequest, label: "家" });
    expect(decodeShare(old)?.request.errands).toEqual([
      { category: "supermarket", times_per_week: 2 },
      { category: "pharmacy", times_per_week: 1 },
      { category: "hospital", weekdays: ["mon"] },
    ]);
  });

  it("壊れたリンクは null", () => {
    expect(decodeShare("#/r/!!!")).toBeNull();
    expect(decodeShare("#/r/" + btoa(JSON.stringify({ v: 1, label: "x" })))).toBeNull();
    expect(parseRoute("#/r/!!!")).toEqual({ page: "invalid" });
  });

  it("画面の切り替え", () => {
    expect(parseRoute("")).toEqual({ page: "top" });
    expect(parseRoute("#/demo/home-hill")).toEqual({ page: "demo", homeId: "home-hill" });
    expect(parseRoute("#/area")).toEqual({ page: "area" });
    expect(parseRoute(encodeShare({ request, label: "家" })).page).toBe("shared");
  });
});
