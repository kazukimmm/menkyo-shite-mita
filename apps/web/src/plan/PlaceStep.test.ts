import { expect, it } from "vitest";

import type { RehearsalApi } from "../api/port";
import { WEEKDAYS } from "../reasons";
import { findPlaces, hoursText } from "./PlaceStep";

const daily = (start: string, end: string) => Object.fromEntries(WEEKDAYS.map((d) => [d, [{ start, end }]]));

it("毎日同じ時間だけを短く書く。曜日で違うとき・分からないときは書かない", () => {
  expect(hoursText(daily("09:00", "21:00"))).toBe("9:00〜21:00");
  expect(hoursText(daily("00:00", "24:00"))).toBe("24時間");
  expect(hoursText({ ...daily("09:00", "21:00"), sun: [{ start: "09:00", end: "18:00" }] })).toBeNull();
  // 休みの日があるときは、開いている曜日も書く
  expect(hoursText({ ...daily("09:00", "16:00"), sun: [] })).toBe("月〜土 9:00〜16:00");
  expect(hoursText({ mon: [{ start: "09:00", end: "21:00" }], wed: [{ start: "09:00", end: "21:00" }] })).toBe("月・水 9:00〜21:00");
  expect(hoursText(null)).toBeNull();
});

it("病院を選ぶときは、診療所も合わせて近い順に並べる。店は店だけ", async () => {
  const far: Record<string, number> = { hospital: 200, clinic: 100, supermarket: 300 };
  const api = { places: (_: unknown, c: string) => Promise.resolve([{ id: c, distance_m: far[c] }]) } as unknown as RehearsalApi;
  const ids = async (c: "hospital" | "supermarket") => (await findPlaces(api, { lat: 0, lon: 0 }, c)).map((p) => p.id);
  expect(await ids("hospital")).toEqual(["clinic", "hospital"]);
  expect(await ids("supermarket")).toEqual(["supermarket"]);
});
