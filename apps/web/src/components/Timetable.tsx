// 1週間の時間割。用事を押すと、その日の往復を地図に描く。

import { hhmm, monthDay } from "../format";
import { CATEGORY_TEXT, TRAVEL_BY_TEXT, WEEKDAY_TEXT } from "../reasons";
import type { DayPlan, Visit } from "../result/model";
import { StatusBadge } from "./StatusBadge";

export function visitKey(day: DayPlan, visit: Visit): string {
  return `${day.date}|${visit.errand_id}`;
}

function tripText(trip: Visit["outbound"], direction: "行き" | "帰り"): string {
  if (trip.by !== "transit") return `${direction}：${TRAVEL_BY_TEXT[trip.by]}`;
  return `${direction}：${hhmm(trip.start_time)}発 → ${hhmm(trip.end_time)}着`;
}

export function Timetable({
  week,
  selected,
  changed,
  onSelect,
}: {
  week: DayPlan[];
  selected: string | null;
  changed: Set<string>;
  onSelect: (key: string | null) => void;
}) {
  return (
    <table className="timetable">
      <caption className="visually-hidden">1週間の時間割（用事を押すと地図にその日の往復を出します）</caption>
      <tbody>
        {week.map((day) => (
          <tr key={day.date}>
            <th scope="row">
              <span className="timetable__weekday">{WEEKDAY_TEXT[day.weekday]}</span>
              <span className="timetable__date">{monthDay(day.date)}</span>
              {day.family_pickup && <span className="timetable__family">家族が送れる日</span>}
            </th>
            <td>
              {day.visits.length === 0 && <span className="timetable__empty">用事なし</span>}
              <ul className="timetable__visits">
                {day.visits.map((visit) => {
                  const key = visitKey(day, visit);
                  const isChanged = [...visit.outbound.leg_ids, ...visit.return_trip.leg_ids].some((id) =>
                    changed.has(id),
                  );
                  return (
                    <li key={key}>
                      <button
                        type="button"
                        className={`visit${selected === key ? " visit--selected" : ""}${isChanged ? " blink" : ""}`}
                        aria-pressed={selected === key}
                        onClick={() => onSelect(selected === key ? null : key)}
                      >
                        <span className="visit__head">
                          <span className="visit__time">{hhmm(visit.errand_start)}〜</span>
                          <span className="visit__place">
                            {CATEGORY_TEXT[visit.category]}（{visit.place_name}）
                          </span>
                          <StatusBadge status={visit.status} />
                        </span>
                        <span className="visit__trips">
                          <span>{tripText(visit.outbound, "行き")}</span>
                          <span>{tripText(visit.return_trip, "帰り")}</span>
                        </span>
                      </button>
                    </li>
                  );
                })}
              </ul>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
