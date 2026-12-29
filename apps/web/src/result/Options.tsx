// 「こうすると、行けます」：用事の曜日や時刻をバスや列車に合わせる案。乗る便の時刻と、計算して確かめた効き目を出す。

import type { RehearsalRequest } from "../api/client";
import { hhmm, yen } from "../format";
import { walkMinutes } from "../plan/plan";
import { CATEGORY_TEXT, WEEKDAY_TEXT, WEEKDAYS, type Weekday } from "../reasons";
import { reached, type Option, type Outcome, type Response, type Summary } from "./model";

/** 一度に見せる数（多いと選べない） */
const MAX_OPTIONS = 3;
const NOON = "12:00";

type Change = Option["changes"][number];
type Ride = NonNullable<Change["outbound_ride"]>;

const day = (w: Weekday) => `${WEEKDAY_TEXT[w]}曜`;
const partOfDay = (iso: string) => (hhmm(iso) < NOON ? "午前" : "午後");

/** 「買い物を、金曜から水曜の午前に変える」「火曜の病院を、午後にする」のように、変える所を言う */
export function changeText(c: Change): string {
  const errand = CATEGORY_TEXT[c.category];
  const when = partOfDay(c.arrives_at);
  return c.from_weekday === c.weekday
    ? `${day(c.weekday)}の${errand}を、${when}のこの便に合わせる`
    : `${errand}を、${day(c.from_weekday)}から${day(c.weekday)}の${when}に変える`;
}

export function optionText(o: Option): string {
  switch (o.kind) {
    case "timetable":
      if (o.changes.length === 1) return changeText(o.changes[0]!);
      return o.outcome.reachable === o.outcome.total
        ? "時刻表に合わせて、全部の用事に行く"
        : `${o.changes.length}つの用事を、時刻表に合わせる`;
    case "walk_more":
      return `歩く距離を、${walkMinutes(o.walk_meters ?? 0)}分（${o.walk_meters}m）までのばす`;
    case "allow_steep":
      return "急な坂も歩く";
  }
}

export function rideText(r: Ride | null): string {
  if (!r) return "歩いて行けます";
  const what = r.mode === "RAIL" || r.mode === "TRAM" ? "列車" : "バス";
  return `${r.stop_name} ${hhmm(r.departs_at)}発の${what}`;
}

function ChangeLines({ change, titled }: { change: Change; titled: boolean }) {
  return (
    <span className="try-option__change">
      {titled && <b>{changeText(change)}</b>}
      <span><i>行き先</i>{change.place_name}</span>
      <span>
        <i>行き</i>
        <strong>{rideText(change.outbound_ride)}</strong>
        {change.outbound_ride?.route_name && <small>{change.outbound_ride.route_name}</small>}
      </span>
      <span>
        <i>帰り</i>
        <strong>{rideText(change.return_ride)}</strong>
        {change.return_ride?.route_name && <small>{change.return_ride.route_name}</small>}
      </span>
      <span className="try-option__note">
        {hhmm(change.leaves_home_at)}に家を出て、{hhmm(change.back_home_at)}に帰ります
      </span>
    </span>
  );
}

export interface Effect {
  /** バスや列車と歩きでも、家族の車でも行けない回数（1週間）。変わらなければ null */
  missing: { before: number; after: number } | null;
  yen: { before: number; after: number };
}

export function effectOf(before: Outcome, after: Outcome, withSupport: boolean): Effect {
  const missing = { before: before.total - before.reachable, after: after.total - after.reachable };
  const yenOf = (o: Outcome) => (withSupport ? o.yen_with_support : o.yen_without_support);
  return {
    missing: missing.before === missing.after ? null : missing,
    yen: { before: yenOf(before), after: yenOf(after) },
  };
}

function EffectLines({ effect }: { effect: Effect }) {
  const saved = effect.yen.before - effect.yen.after;
  return (
    <>
      {effect.missing && (
        <span className="try-option__effect">
          行けない用事 週{effect.missing.before}回 → <strong>{effect.missing.after === 0 ? "なし" : `${effect.missing.after}回`}</strong>
        </span>
      )}
      <span className="try-option__effect">
        1週間の移動費 {yen(effect.yen.before)} → <strong>{yen(effect.yen.after)}</strong>
        {saved > 0 && <em>{yen(saved)}安い</em>}
      </span>
    </>
  );
}

export function Options({
  response,
  now,
  withSupport,
  busy,
  onTry,
}: {
  response: Response;
  now: Outcome;
  withSupport: boolean;
  busy: boolean;
  /** 無ければ、効き目だけを見せる（計算し直せないデモモード） */
  onTry?: (r: RehearsalRequest) => void;
}) {
  if (response.options.length === 0) return null;
  return (
    <ul className="try-options">
      {response.options.slice(0, MAX_OPTIONS).map((o, i) => {
        const body = (
          <>
            <strong className="try-option__title">{optionText(o)}</strong>
            {o.changes.map((c) => (
              <ChangeLines key={`${c.errand_id}-${c.weekday}`} change={c} titled={o.changes.length > 1} />
            ))}
            <EffectLines effect={effectOf(now, o.outcome, withSupport)} />
            {o.kind !== "timetable" && <span className="try-option__note">体の調子に合わせて、むりはしないでください</span>}
            {onTry && <span className="try-option__go">この1週間を見る</span>}
          </>
        );
        return (
          <li key={`${o.kind}-${i}`}>
            {onTry ? (
              <button type="button" className="try-option" disabled={busy} onClick={() => onTry(o.request)}>
                {body}
              </button>
            ) : (
              <div className="try-option">{body}</div>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** いまの予定では行けない用事に、バスや列車で行けるのは何曜日か。どの日にも行けないときは、そう書く */
export function TransitDays({ response }: { response: Response }) {
  const stuck = response.errands.filter((e) =>
    response.week.some((d) => d.visits.some((v) => v.errand_id === e.errand_id && !reached(v))),
  );
  if (stuck.length === 0) return null;
  return (
    <div className="transit-days">
      <h4>バスや列車で行ける曜日</h4>
      <ul>
        {stuck.map((e) => {
          const days = WEEKDAYS.filter((w) => e.transit_days.some((d) => d.weekday === w));
          return (
            <li key={e.errand_id}>
              {CATEGORY_TEXT[e.category]}：
              <strong>{days.length === 0 ? "ありません" : days.length === WEEKDAYS.length ? "毎日" : `${days.map((w) => WEEKDAY_TEXT[w]).join("・")}曜だけ`}</strong>
              {days.length === 0 && "（どの曜日・時刻でも、行って帰れる便がない）"}
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/** 計算し直す前と後の違い */
export function Compare({ before, after, onUndo }: { before: Summary; after: Summary; onUndo: () => void }) {
  const row = (label: string, a: string, b: string) => (
    <li>
      {label}：{a === b ? `${b}（変わらず）` : <>{a} → <strong>{b}</strong></>}
    </li>
  );
  return (
    <div className="compare" role="status">
      <p>
        <strong>変えてみた結果</strong>
      </p>
      <ul>
        {row("バスや列車と歩きで行ける用事", `週${before.reachable}回`, `週${after.reachable}回`)}
        {row("1週間の移動費", yen(before.weekYen), yen(after.weekYen))}
      </ul>
      <button type="button" className="button button--quiet" onClick={onUndo}>
        元に戻す
      </button>
    </div>
  );
}
