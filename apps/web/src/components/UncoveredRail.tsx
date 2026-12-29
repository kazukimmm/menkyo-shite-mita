import type { Assumptions, RegionSummary } from "../api/client";

/** 「鉄道は計算に含まれていません」の文。結果と「使っているデータについて」で同じ文を使う */
export function uncoveredRailText(region: Pick<RegionSummary, "uncovered_rail" | "handmade_rail">): string {
  const rail = region.uncovered_rail;
  if (region.handmade_rail) return `一部の鉄道は計算に含まれていません（${rail}）。`;
  return `鉄道は計算に含まれていません（${rail}の時刻表データが無いため）。`;
}

/** 計算に入っていない鉄道がある地域では、いつも出す（出すかどうかは地域設定の uncovered_rail）。駅が近ければ駅名も書く */
export function UncoveredRailNotice({ assumptions }: { assumptions: Assumptions }) {
  const rail = assumptions.region.uncovered_rail;
  const station = assumptions.near_uncovered_station;
  if (!rail) return null;
  return (
    <p role="note" className="review-notice">
      <strong>{uncoveredRailText(assumptions.region)}</strong>
      {station && `家の近くに${station}駅があります。その駅の列車を使えば、この結果より安く、または楽に行けることがあります。`}
    </p>
  );
}
