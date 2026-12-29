import type { Assumptions } from "../api/client";
import { monthDay } from "../format";

/** 「時刻表と公示運賃にもとづく目安」と、基準週・データの時点（結果には必ず出す） */
export function DataNotes({ assumptions }: { assumptions: Assumptions }) {
  const week = assumptions.base_week;
  return (
    <section className="data-notes" aria-labelledby="data-notes-title">
      <h2 id="data-notes-title">この結果について</h2>
      <p className="data-notes__lead">
        時刻表と公示運賃にもとづく<strong>目安</strong>です。実際の運行や運賃は、事業者に確かめてください。
      </p>
      <p>
        基準週：{monthDay(week.start)}〜{monthDay(week.end)}
        {week.skipped.length > 0 && `（${week.skipped.map((s) => `${monthDay(s.monday)}の週は${s.reason}ため飛ばした`).join("、")}）`}
      </p>
      <ul className="data-notes__asof">
        {assumptions.data_as_of.map((d) => (
          <li key={d.name}>
            {d.name}：
            {d.as_of ? `${d.as_of} 時点` : d.valid_from && d.valid_to ? `${d.valid_from}〜${d.valid_to} 有効` : "時点不明"}
            {d.version && `（版 ${d.version}）`}
            {d.is_sample && "【架空 SAMPLE】"}
          </li>
        ))}
      </ul>
      <details>
        <summary>計算の決めごと</summary>
        <ul>
          {assumptions.fake_components.length > 0 && <li>偽物の部品：{assumptions.fake_components.join("、")}</li>}
          {assumptions.notes.map((n) => (
            <li key={n}>{n}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}
