// 計算の進み具合。順番待ちの番号・調べた行き先の数・長くかかっているときの案内を出す。

import { useEffect, useState } from "react";

import type { RehearsalProgress } from "../api/jobs";

export const SLOW_AFTER_S = 30;
export const MSG_SLOW = "混み合っています。このままお待ちください";

export function progressText(p: RehearsalProgress | null): string {
  if (p === null) return "計算しています…";
  if (p.offline) return "通信が切れました。つながりしだい続きを出します";
  if (p.status === "waiting") return p.position === null ? "順番を待っています" : `順番待ち ${p.position}番目`;
  if (p.total === 0) return "行き先を探しています";
  if (p.done >= p.total) return "1週間の予定と費用をまとめています";
  return `行き先を調べています（${p.done}/${p.total}）`;
}

export function CalcProgress({ progress }: { progress: RehearsalProgress | null }) {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setSlow(true), SLOW_AFTER_S * 1000);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <div className="calc">
      <p role="status" className="loading">{progressText(progress)}</p>
      <progress className="calc__bar" max={100} value={progress?.percent ?? 0} aria-label="計算の進み具合" />
      {slow && <p role="status" className="calc__slow">{MSG_SLOW}</p>}
    </div>
  );
}
