// 結果のいちばん上：ひとことの答えと、体験した1週間のまとめ。

import { Icon } from "../art/Icon";
import { Scene } from "../art/Scene";
import { meters, minutes, yen } from "../format";
import type { Tally, Trouble, Verdict } from "../play/story";
import { Troubles } from "./Troubles";

const TITLE: Record<Verdict["level"], string> = {
  good: "車がなくても、いつもの用事に行けそうです",
  some: "行けない用事が、少しあります",
  hard: "いまの予定のままだと、むずかしそうです",
};

export function verdictText({ level, total, fitted, reachable, byFamily }: Verdict): { title: string; lead: string } {
  if (level === "good" && byFamily > 0)
    return byFamily === total
      ? { title: "家族の車があれば、いつもの用事に行けそうです", lead: "全部の用事に、家族の車で行けます。家族が送れない日の分は、「予定を変える」でその日を外すと確かめられます。" }
      : { title: "家族の車もあれば、いつもの用事に行けそうです", lead: "家族が送れない日の用事には、バスや列車と歩きだけで行けました。" };
  if (level === "good") return { title: TITLE.good, lead: "全部の用事に、バスや列車と歩きだけで行けました。" };
  if (fitted === total)
    return { title: "時刻表に合わせれば、くらせそうです", lead: "曜日や時刻を変えると、全部の用事にバスや列車と歩きで行けます。" };
  if (fitted > reachable)
    return { title: TITLE[level], lead: `曜日や時刻を変えると、バスや列車と歩きで行ける用事が ${reachable}回から${fitted}回に ふえます。` };
  return { title: TITLE[level], lead: "いまの時刻表では、曜日や時刻を変えても行ける用事はふえません。" };
}

export function VerdictCard({ verdict, troubles, weekYen }: { verdict: Verdict; troubles: Trouble[]; weekYen: number }) {
  const t = verdictText(verdict);
  return (
    <section className={`verdict verdict--${verdict.level}`} aria-labelledby="verdict-title">
      <Scene kind={verdict.level === "good" ? "bus" : verdict.level === "some" ? "wait" : "worry"} minute={10 * 60} label="" sign="おでかけ" />
      <div className="verdict__body">
        <h3 id="verdict-title">{t.title}</h3>
        <p className="verdict__score">
          1週間で行きたい <strong>{verdict.total}回</strong> のうち、{verdict.byFamily > 0 ? "バスや列車と歩きか、家族の車で" : "バスや列車と歩きで"}行けたのは <strong>{verdict.reachable}回</strong>
          {verdict.byFamily > 0 && `（家族の車は${verdict.byFamily}回）`}
        </p>
        <p className="verdict__yen">
          この1週間の移動のお金は <strong>{yen(weekYen)}</strong>
        </p>
        <p>{t.lead}</p>
        <Troubles troubles={troubles} />
      </div>
    </section>
  );
}

export function PlayedWeek({ tally }: { tally: Tally }) {
  const asked = [
    tally.moved > 0 && `バスや列車に合わせて、${tally.moved}つの用事の曜日か時刻を変えた`,
    tally.taxiRides > 0 && `タクシーに${tally.taxiRides}回乗った`,
    tally.familyRides > 0 && `家族に${tally.familyRides}回送ってもらった`,
    tally.skipped > 0 && `${tally.skipped}つの用事をあきらめた`,
    tally.closed > 0 && `${tally.closed}つの用事は、行き先が開いていなかった`,
  ].filter((x): x is string => Boolean(x));
  return (
    <section className="played" aria-labelledby="played-title">
      <h3 id="played-title">
        <Icon name="calendar" size={30} /> あなたの選んだ1週間
      </h3>
      <ul>
        <li>{tally.done}つの用事に行けた</li>
        {asked.map((a) => (
          <li key={a}>{a}</li>
        ))}
        <li>
          使ったお金 <strong>{yen(tally.yen)}</strong>
          {tally.fareUnknown && "（ほかに運賃不明の区間あり）"}（割引を使う前）
        </li>
        <li>
          歩いた {meters(tally.walkMeters)}・待った {minutes(tally.waitMinutes)}
        </li>
      </ul>
    </section>
  );
}
