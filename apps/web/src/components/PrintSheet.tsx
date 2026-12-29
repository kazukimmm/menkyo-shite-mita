// 印刷用（A4 縦1枚）：本人向けに「曜日ごとに何時のどのバス」だけを大きく出す。画面では隠す。

import { hhmm, monthDay } from "../format";
import { CATEGORY_TEXT, TRAVEL_BY_TEXT, WEEKDAY_TEXT } from "../reasons";
import type { DayPlan, Leg, Visit } from "../result/model";

function busLines(trip: Visit["outbound"], legs: Map<string, Leg>): string[] {
  if (trip.by !== "transit") return [TRAVEL_BY_TEXT[trip.by]];
  const rides = trip.leg_ids
    .map((id) => legs.get(id))
    .filter((l): l is Leg => Boolean(l && l.mode !== "WALK"))
    .map((l) => `${hhmm(l.start_time)} ${l.route_name ?? (l.mode === "RAIL" ? "列車" : "バス")}（${l.from_name} → ${l.to_name}）`);
  return rides.length ? rides : ["歩いて行く"];
}

export function PrintSheet({ title, week, legs }: { title: string; week: DayPlan[]; legs: Map<string, Leg> }) {
  const days = week.filter((d) => d.visits.length > 0);
  return (
    <section className="print-sheet" aria-hidden="true">
      <h1>{title}</h1>
      <table>
        <tbody>
          {days.map((day) =>
            day.visits.map((v, i) => (
              <tr key={`${day.date}-${v.errand_id}`}>
                {i === 0 && (
                  <th rowSpan={day.visits.length}>
                    {WEEKDAY_TEXT[day.weekday]}曜
                    <small>{monthDay(day.date)}</small>
                  </th>
                )}
                <td>
                  <div className="print-sheet__place">
                    {CATEGORY_TEXT[v.category]}（{v.place_name}） {hhmm(v.errand_start)}から
                  </div>
                  <div>
                    行き：
                    {busLines(v.outbound, legs).map((l) => (
                      <span key={l} className="print-sheet__bus">
                        {l}
                      </span>
                    ))}
                  </div>
                  <div>
                    帰り：
                    {busLines(v.return_trip, legs).map((l) => (
                      <span key={l} className="print-sheet__bus">
                        {l}
                      </span>
                    ))}
                  </div>
                </td>
              </tr>
            )),
          )}
        </tbody>
      </table>
      <p className="print-sheet__note">時刻表と公示運賃にもとづく目安です。乗る前に時刻を確かめてください。</p>
    </section>
  );
}
