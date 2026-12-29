import { describe, expect, it } from "vitest";

import { createRehearsalApi, HttpRehearsalApi } from "./port";
import { DEMO_CHANGED_NOTE, DEMO_ITEMS, DemoRehearsalApi, loadDemo } from "./demo";

describe("API の差し替え口", () => {
  it("VITE_API_BASE_URL が空ならデモモード、あれば API を呼ぶ", () => {
    expect(createRehearsalApi({ apiBaseUrl: null }).mode).toBe("demo");
    const api = createRehearsalApi({ apiBaseUrl: "http://api.test" });
    expect(api).toBeInstanceOf(HttpRehearsalApi);
    expect(api.mode).toBe("api");
  });
});

describe("デモモード", () => {
  const api = new DemoRehearsalApi();

  it("見本は3軒で、どれも読み込める", async () => {
    expect(DEMO_ITEMS).toHaveLength(3);
    for (const item of DEMO_ITEMS) {
      const doc = await loadDemo(item.home_id);
      expect(doc.response.assumptions.uses_sample_data).toBe(true);
      expect(item.address).toContain("SAMPLE");
    }
  });

  it("見本と同じ入力なら、見本の結果をそのまま返す", async () => {
    const doc = await loadDemo("home-hill");
    expect(await api.rehearse(doc.request)).toBe(doc.response);
  });

  it("入力が見本と違えば、その旨を前提と注意に書く", async () => {
    const doc = await loadDemo("home-hill");
    const result = await api.rehearse({ ...doc.request, walk: { max_meters: 300, avoid_steep: true } });
    expect(result.assumptions.notice).toBe(DEMO_CHANGED_NOTE);
    expect(result.assumptions.notes[0]).toBe(DEMO_CHANGED_NOTE);
    expect(result.legs).toBe(doc.response.legs);
  });

  it("見本以外の住所は計算できない", async () => {
    await expect(api.rehearse({ ...(await loadDemo("home-hill")).request, home: { lat: 0, lon: 0 } })).rejects.toThrow(
      "デモモード",
    );
  });

  it("住所検索は見本の住所だけを返す", async () => {
    const doc = await loadDemo("home-station");
    const found = await api.geocode(doc.address.slice(0, 5));
    expect(found.candidates.map((c) => c.label)).toContain(doc.address);
    expect(found.candidates.every((c) => c.is_sample)).toBe(true);
    expect((await api.geocode("")).candidates).toEqual([]);
  });
});
