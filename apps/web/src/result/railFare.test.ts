import { expect, it } from "vitest";

import hill from "../../../../data/fixtures/demo/home-hill_SAMPLE.json";
import type { RehearsalResponse } from "../api/client";
import { fareNotes, legFareText } from "./railFare";

const bus = (hill.response as unknown as RehearsalResponse).legs.find((l) => l.mode === "BUS")!;
const part = { from_name: "甲", to_name: "乙", fare_yen: 1110, express_fee_yen: 0, needs_review: false };
const rail = { ...bus, mode: "RAIL" as const, fare_yen: 1110, fare_parts: [part] };

it("鉄道の運賃が分からなければ「鉄道運賃不明」、バスなら「運賃不明」", () => {
  expect(legFareText({ ...rail, fare_yen: null, fare_parts: [] })).toBe("鉄道運賃不明");
  expect(legFareText({ ...bus, fare_yen: null })).toBe("運賃不明");
  expect(legFareText(rail)).toBe("");
  expect(fareNotes([{ ...rail, fare_yen: null }, { ...bus, fare_yen: null }]).railUnknown).toBe(1);
});

it("特急料金と通しの運賃を書く", () => {
  const express = { ...part, express_fee_yen: 420 };
  expect(legFareText({ ...rail, fare_yen: 1530, fare_parts: [express] })).toBe("1,530円、うち特急料金 420円");
  const joined = { ...rail, fare_with_previous: true };
  expect(legFareText({ ...joined, fare_yen: 420, fare_parts: [{ ...express, fare_yen: 0 }] })).toBe("前の列車と通しの運賃、特急料金 420円");
  expect(legFareText({ ...joined, fare_yen: 0, fare_parts: [{ ...part, fare_yen: 0 }] })).toBe("前の列車と通しの運賃");
});

it("要確認の区間は、行きと帰りを1つにまとめる", () => {
  const there = { ...rail, fare_parts: [{ ...part, needs_review: true }] };
  const back = { ...rail, fare_parts: [{ ...part, from_name: "乙", to_name: "甲", needs_review: true }] };
  expect(fareNotes([there, back, rail]).review).toHaveLength(1);
});
