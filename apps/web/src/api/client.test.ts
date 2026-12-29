import { describe, expect, it } from "vitest";

import { ApiError, createApiClient, geocode, runRehearsal, sampleNotice, type Assumptions } from "./client";

function clientReturning(status: number, body: unknown, seen: Request[] = []) {
  return createApiClient("http://api.test", (request) => {
    seen.push(request);
    return Promise.resolve(
      new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } }),
    );
  });
}

const assumptions = (overrides: Partial<Assumptions>): Assumptions => ({
  region: { id: "sample", name: "架空町（SAMPLE）", timezone: "Asia/Tokyo", uncovered_rail: null, handmade_rail: null },
  base_week: { start: "2027-01-18", end: "2027-01-24", skipped: [], uses_service_calendar: true },
  settings: {},
  data_as_of: [],
  components: [],
  fake_components: [],
  uses_sample_data: false,
  notice: null,
  needs_review_support_ids: [],
  near_uncovered_station: null,
  notes: [],
  ...overrides,
});

describe("API の呼び出し口", () => {
  it("住所検索は /geocode に q を付けて問い合わせる", async () => {
    const seen: Request[] = [];
    const client = clientReturning(200, { candidates: [] }, seen);
    expect(await geocode(client, "本町")).toEqual({ candidates: [] });
    const url = new URL(seen.at(0)?.url ?? "http://none");
    expect(url.pathname).toBe("/geocode");
    expect(url.searchParams.get("q")).toBe("本町");
  });

  it("422 のときは、正しくない項目を持つ ApiError にする", async () => {
    const detail = [{ loc: ["body", "errands"], msg: "多すぎる", type: "too_long" }];
    const client = clientReturning(422, { detail });
    const error = await runRehearsal(client, {
      home: { lat: 0, lon: 0 },
      errands: [],
      walk: { max_meters: 500 },
      age_group: "75_84",
    }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(422);
    expect((error as ApiError).details.at(0)?.msg).toBe("多すぎる");
  });

  it("503 の文はそのまま伝える", async () => {
    const client = clientReturning(503, { detail: "経路計算エンジンが使えません" });
    const error = await geocode(client, "x").catch((e: unknown) => e);
    expect((error as ApiError).message).toBe("経路計算エンジンが使えません");
  });
});

describe("サンプルデータの注意", () => {
  it("API が書いた注意をそのまま使う", () => {
    expect(sampleNotice(assumptions({ notice: "サンプルデータで表示中", uses_sample_data: true }))).toBe(
      "サンプルデータで表示中",
    );
  });

  it("注意が無くてもサンプルを使っていれば出す", () => {
    expect(sampleNotice(assumptions({ uses_sample_data: true }))).toBe("サンプルデータで表示中");
  });

  it("本物だけなら出さない", () => {
    expect(sampleNotice(assumptions({}))).toBeNull();
  });
});
