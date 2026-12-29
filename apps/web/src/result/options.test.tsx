import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import hamlet from "../../../../data/fixtures/demo/home-hamlet_SAMPLE.json";
import station from "../../../../data/fixtures/demo/home-station_SAMPLE.json";
import { basisItems } from "../components/BasisStrip";
import { outcomeOf, type Option, type Response } from "./model";
import { effectOf, Options, optionText, rideText, TransitDays } from "./Options";
import { verdictText } from "./Verdict";

afterEach(cleanup);

const response = (d: unknown) => (d as { response: Response }).response;

describe("バスや列車に合わせる案", () => {
  it("効き目（行けない回数と1週間の移動費）を付けて出し、押すとその入力を渡す", () => {
    const r = response(hamlet);
    const onTry = vi.fn();
    render(<Options response={r} now={outcomeOf(r)} withSupport busy={false} onTry={onTry} />);
    const buttons = screen.getAllByRole("button");
    expect(buttons).toHaveLength(Math.min(3, r.options.length));
    expect(buttons[0]!.textContent).toMatch(/1週間の移動費 [\d,]+円 → [\d,]+円/);
    fireEvent.click(buttons[0]!);
    expect(onTry).toHaveBeenCalledWith(r.options[0]!.request);
  });

  it("計算し直せないときは、押せる形にしない。案が無ければ何も出さない", () => {
    const r = response(hamlet);
    const { container, rerender } = render(<Options response={r} now={outcomeOf(r)} withSupport busy={false} />);
    expect(screen.queryAllByRole("button")).toHaveLength(0);
    expect(container.querySelectorAll(".try-option").length).toBeGreaterThan(0);
    const s = response(station);
    rerender(<Options response={s} now={outcomeOf(s)} withSupport busy={false} />);
    expect(container.innerHTML).toBe("");
  });

  it("行けない回数が変わらない案では、回数を出さない", () => {
    const now = outcomeOf(response(hamlet));
    expect(effectOf(now, now, true).missing).toBeNull();
    expect(effectOf(now, { ...now, reachable: now.total, yen_without_support: 1 }, false)).toEqual({
      missing: { before: now.total - now.reachable, after: 0 },
      yen: { before: now.yen_without_support, after: 1 },
    });
  });

  it("何曜日の、何時のどの便に乗るかを言う。1つも合わせられないときの言葉も", () => {
    const base: Option = { ...response(hamlet).options[0]!, kind: "timetable", walk_meters: null };
    const ride = { mode: "BUS" as const, route_name: "町バス", stop_name: "上の橋", departs_at: "2027-01-20T09:40:00+09:00" };
    const change = {
      errand_id: "e1",
      category: "supermarket" as const,
      from_weekday: "fri" as const,
      weekday: "wed" as const,
      place_name: "架空の店",
      outbound_ride: ride,
      return_ride: { ...ride, stop_name: "店の前", departs_at: "2027-01-20T12:46:00+09:00" },
      leaves_home_at: "2027-01-20T09:36:00+09:00",
      arrives_at: "2027-01-20T11:10:00+09:00",
      back_home_at: "2027-01-20T14:42:00+09:00",
    };
    const text = (o: Partial<Option>) => optionText({ ...base, changes: [change], ...o });
    expect(text({})).toBe("買い物を、金曜から水曜の午前に変える");
    expect(text({ changes: [{ ...change, from_weekday: "wed", arrives_at: "2027-01-20T13:10:00+09:00" }] })).toBe("水曜の買い物を、午後のこの便に合わせる");
    const two = [change, change];
    expect(text({ changes: two, outcome: { ...base.outcome, reachable: 3, total: 3 } })).toBe("時刻表に合わせて、全部の用事に行く");
    expect(text({ changes: two, outcome: { ...base.outcome, reachable: 2, total: 3 } })).toBe("2つの用事を、時刻表に合わせる");
    expect(text({ kind: "walk_more", changes: [], walk_meters: 1500 })).toBe("歩く距離を、25分（1500m）までのばす");
    // 画面には、行きと帰りの便と、家を出る・帰る時刻が並ぶ
    const r = { ...response(hamlet), options: [{ ...base, changes: [change] }] };
    const { container } = render(<Options response={r} now={outcomeOf(r)} withSupport busy={false} />);
    for (const t of ["架空の店", "上の橋 09:40発のバス", "町バス", "店の前 12:46発のバス", "09:36に家を出て、14:42に帰ります"]) expect(container.textContent).toContain(t);
    expect(rideText(ride)).toBe("上の橋 09:40発のバス");
    expect(rideText({ ...ride, mode: "RAIL", route_name: null })).toBe("上の橋 09:40発の列車");
    expect(rideText(null)).toBe("歩いて行けます");
  });

  it("行けない用事には、バスや列車で行ける曜日を出す。どの日も無ければ、無いと書く", () => {
    const r = response(hamlet);
    const first = r.errands.find((e) => r.week.some((d) => d.visits.some((v) => v.errand_id === e.errand_id && v.status === "RED")))!;
    const sample = { place_name: "架空の店", leaves_home_at: "2027-01-20T09:00:00+09:00", back_home_at: "2027-01-20T12:00:00+09:00", fare_yen: 400, fare_unknown: false, walk_distance_m: 200, wait_minutes: 10 };
    const set = (days: typeof first.transit_days) => ({ ...r, errands: r.errands.map((e) => (e === first ? { ...e, transit_days: days } : e)) });
    const { container, rerender } = render(<TransitDays response={set([{ ...sample, weekday: "wed" as const }])} />);
    expect(container.textContent).toContain("水曜だけ");
    rerender(<TransitDays response={set([])} />);
    expect(container.textContent).toContain("ありません");
    rerender(<TransitDays response={response(station)} />);
    expect(container.innerHTML).toBe("");
  });

  it("家族の車で全部行けるときは、家族の車のおかげだと分かるように書く", () => {
    const v = (byFamily: number) => verdictText({ level: "good", reachable: 3, byFamily, fitted: 3, total: 3 });
    expect(v(0).lead).toContain("バスや列車と歩きだけ");
    expect(v(1).title).toContain("家族の車もあれば");
    expect(v(3).title).toContain("家族の車があれば");
  });

  it("結果のひとことは、時刻表に合わせたときに行けるかで変わる。家族やタクシーは勧めない", () => {
    const v = (reachable: number, fitted: number) => verdictText({ level: "some", reachable, byFamily: 0, fitted, total: 3 });
    expect(v(2, 3).title).toBe("時刻表に合わせれば、くらせそうです");
    expect(v(1, 2).lead).toContain("1回から2回");
    expect(v(1, 1).lead).toContain("ふえません");
    expect([v(2, 3), v(1, 2), v(1, 1)].map((t) => t.title + t.lead).join()).not.toMatch(/家族|タクシー/);
  });
});

it("調べたものには、結果に入っているデータだけを出す", () => {
  const r = response(hamlet);
  expect(basisItems(r).join()).toMatch(/時刻表.*行き先\d+か所/);
  const none = { ...r, legs: [], errands: [], assumptions: { ...r.assumptions, data_as_of: [] } };
  expect(basisItems(none)).toEqual([]);
});
