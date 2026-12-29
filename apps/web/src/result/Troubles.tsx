// 困るところ：どの用事の、いつの、行きと帰りのどちらが、なぜ行けないか。理由には、根拠にしたデータを付ける。

import type { Basis, Gap, Trouble } from "../play/story";
import { CATEGORY_TEXT, REASON_TEXT, WEEKDAY_TEXT } from "../reasons";

const MAX_TROUBLES = 3;
const GAP_TEXT: Record<Gap, string> = { both: "行きも帰りも", outbound: "行き", return: "帰り" };
const BASIS_TEXT: Record<Basis, string> = {
  timetable: "時刻表",
  elevation: "標高データ",
  road: "地図の道のり",
  hours: "営業時間",
};

export function Troubles({ troubles }: { troubles: Trouble[] }) {
  if (troubles.length === 0) return null;
  const rest = troubles.length - MAX_TROUBLES;
  return (
    <div className="troubles">
      <h4>困るのは</h4>
      <ul>
        {troubles.slice(0, MAX_TROUBLES).map((t) => (
          <li key={t.key}>
            <strong>
              {t.weekdays.map((w) => WEEKDAY_TEXT[w]).join("・")}曜の{CATEGORY_TEXT[t.category]}の{GAP_TEXT[t.gap]}
            </strong>
            <span className="troubles__place">{t.placeName}</span>
            {t.reasons.map((r) => (
              <span key={r.code} className="troubles__reason">
                {REASON_TEXT[r.code]} <span className="basis">{BASIS_TEXT[r.basis]}で確認</span>
              </span>
            ))}
          </li>
        ))}
      </ul>
      {rest > 0 && <p>ほかに{rest}つあります（「くわしく見る」の1週間のようすに出ています）。</p>}
    </div>
  );
}
