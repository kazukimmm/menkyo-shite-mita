import { yen } from "../format";
import type { Summary } from "../result/model";

/** 結果のいちばん上の数字3つ */
export function SummaryNumbers({ summary, withSupport }: { summary: Summary; withSupport: boolean }) {
  return (
    <dl className="summary">
      <div className="summary__item">
        <dt>1週間の移動費{withSupport ? "（支援あり）" : "（支援なし）"}</dt>
        <dd>{yen(summary.weekYen)}</dd>
        {summary.fareUnknownLegs > 0 && (
          <dd className="summary__note summary__note--warn">運賃不明の区間あり：実際はこれより高くなります</dd>
        )}
      </div>
      <div className="summary__item">
        <dt>タクシーか家族の車（片道）</dt>
        <dd>{summary.assistedTrips}回</dd>
        <dd className="summary__note">
          タクシー {summary.taxiTrips}回・家族の車 {summary.pickups}回
        </dd>
      </div>
      <div className="summary__item">
        <dt>タクシーが要る用事</dt>
        <dd>
          {summary.unreachableErrands}
          <span className="summary__unit">／{summary.errands}件</span>
        </dd>
      </div>
    </dl>
  );
}
