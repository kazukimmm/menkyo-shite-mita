// 鉄道の運賃の見せ方（純粋な関数）：運賃不明・要確認・特急料金・通しの運賃。

import type { components } from "../api/schema.gen";
import { yen } from "../format";

type Leg = components["schemas"]["LegOut"];

export interface FareNotes {
  /** 運賃が分からない鉄道の区間の数 */
  railUnknown: number;
  /** 運賃表に「要確認」とある区間（例「土佐大正〜十川」） */
  review: string[];
}

export function fareNotes(legs: Leg[]): FareNotes {
  const review = legs.flatMap((l) => l.fare_parts.filter((p) => p.needs_review).map((p) => [p.from_name, p.to_name].sort().join("〜")));
  return {
    railUnknown: legs.filter((l) => l.mode === "RAIL" && l.fare_yen === null).length,
    review: [...new Set(review)],
  };
}

/** 区間の運賃の一言（書くことがなければ空） */
export function legFareText(leg: Leg): string {
  if (leg.fare_yen === null) return leg.mode === "RAIL" ? "鉄道運賃不明" : "運賃不明";
  const express = leg.fare_parts.reduce((sum, p) => sum + p.express_fee_yen, 0);
  if (leg.fare_with_previous) return express > 0 ? `前の列車と通しの運賃、特急料金 ${yen(express)}` : "前の列車と通しの運賃";
  return express > 0 ? `${yen(leg.fare_yen)}、うち特急料金 ${yen(express)}` : "";
}
