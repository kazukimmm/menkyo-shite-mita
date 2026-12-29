import { describe, expect, it } from "vitest";

import { labelZoom } from "./meshStyle";
import type { MeshFill } from "./types";

const mesh: MeshFill = {
  id: "m",
  status: "RED",
  label: "",
  rings: [[[10, 50], [10.003125, 50], [10.003125, 50.002], [10, 50.002], [10, 50]]],
};

describe("メッシュの印", () => {
  it("印がとなりと重ならない大きさになる倍率を返す（地図の種類で、数え方が1つちがう）", () => {
    const zoom = labelZoom([mesh], 512)!;
    expect(zoom).toBeGreaterThan(13);
    expect(zoom).toBeLessThan(14);
    expect(labelZoom([mesh], 256)).toBeCloseTo(zoom + 1);
  });

  it("メッシュが無ければ null", () => {
    expect(labelZoom([], 512)).toBeNull();
  });
});
