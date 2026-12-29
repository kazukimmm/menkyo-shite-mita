// 1週間の移動費の内訳。行を押すと、その額のもとになった区間が地図で光る。

import { yen } from "../format";
import type { components } from "../api/schema.gen";
import type { CostLine } from "../result/model";
import type { FareNotes } from "../result/railFare";

type TaxiSummary = components["schemas"]["TaxiSummaryOut"];
type OneTimeSupport = components["schemas"]["OneTimeSupportOut"];

/** 1回だけもらえる補助。1週間の移動費とは分けて見せる */
export function OneTimeSupports({ supports }: { supports: OneTimeSupport[] }) {
  if (supports.length === 0) return null;
  return (
    <div className="cost__one-time">
      <p>
        1回だけもらえる補助：<strong>{yen(supports.reduce((sum, s) => sum + s.yen, 0))}分</strong>（1週間の移動費には入っていません）
      </p>
      <ul>
        {supports.map((s) => (
          <li key={s.support_id}>{s.label}</li>
        ))}
      </ul>
    </div>
  );
}

/** タクシー代の内訳：「◯回 × 1回あたり◯円（約◯km）」 */
export function TaxiBreakdown({ taxi }: { taxi: TaxiSummary }) {
  if (taxi.rides.length === 0) return null;
  return (
    <div className="cost__taxi">
      <p>タクシー代の内訳（片道を1回と数えます。支援を使う前の額）</p>
      <ul>
        {taxi.rides.map((r) => (
          <li key={`${r.place_name}|${r.yen_per_trip}|${r.estimated}`}>
            {r.place_name}：{r.trips}回 × 1回あたり{yen(r.yen_per_trip)}（約{r.distance_km}km{r.estimated && "・概算"}）
          </li>
        ))}
      </ul>
      {taxi.estimated_trips > 0 && (
        <p className="cost__unknown" role="note">
          一部は道のりが分からず概算です（{taxi.trips}回のうち{taxi.estimated_trips}回。直線距離から見積もりました）。
        </p>
      )}
    </div>
  );
}

export function costLineKey(line: CostLine): string {
  return `${line.kind}|${line.category}|${line.support_id ?? ""}`;
}

export function CostBreakdown({
  lines,
  total,
  active,
  onSelect,
  fareUnknownLegs = 0,
  notes = { railUnknown: 0, review: [] },
  taxi,
  highCostReason = null,
}: {
  lines: CostLine[];
  total: number;
  active: string | null;
  onSelect: (line: CostLine | null) => void;
  /** 運賃が分からない区間の数（合計に入っていない） */
  fareUnknownLegs?: number;
  /** 鉄道の運賃の注記 */
  notes?: FareNotes;
  taxi?: TaxiSummary;
  /** 1週間の費用が大きい理由（大きくなければ null） */
  highCostReason?: string | null;
}) {
  const unknown = notes.railUnknown >= fareUnknownLegs && notes.railUnknown > 0 ? "鉄道運賃不明" : "運賃不明";
  return (
    <div className="cost">
      <ul className="cost__lines">
        {lines.map((line) => {
          const key = costLineKey(line);
          const on = active === key;
          return (
            <li key={key}>
              <button
                type="button"
                className={`cost__line${on ? " cost__line--active" : ""}${line.kind === "support" ? " cost__line--support" : ""}`}
                aria-pressed={on}
                onClick={() => onSelect(on ? null : line)}
              >
                <span>{line.label}</span>
                <span className="cost__yen">{yen(line.yen)}</span>
                <span className="cost__hint">{line.leg_ids.length}区間を地図で見る</span>
              </button>
            </li>
          );
        })}
      </ul>
      <p className="cost__total">
        合計 <strong>{yen(total)}</strong>／1週間{fareUnknownLegs > 0 && `＋${unknown}の区間`}
      </p>
      {fareUnknownLegs > 0 && (
        <p className="cost__unknown" role="note">
          {unknown}の区間が {fareUnknownLegs} 区間あります。この区間の運賃は合計に入っていないので、実際の費用はこれより高くなります。
        </p>
      )}
      {notes.review.length > 0 && <p className="cost__review">要確認：{notes.review.join("、")}の運賃</p>}
      {highCostReason && <p className="cost__reason">費用が大きい理由：{highCostReason}</p>}
      {taxi && <TaxiBreakdown taxi={taxi} />}
    </div>
  );
}
