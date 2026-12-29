// 「1日をたどる」：時刻を進めると、点が経路の上を動き、していること（歩く・待つ・乗る）を出す。

import { clockText } from "../format";
import type { TracePoint, TraceStep } from "../result/model";

export function traceRange(steps: TraceStep[]): [number, number] {
  const start = steps[0]?.start ?? 0;
  const end = steps[steps.length - 1]?.end ?? start;
  return [Math.floor(start) - 5, Math.ceil(end) + 5];
}

export function DayTracer({
  steps,
  minute,
  point,
  onChange,
}: {
  steps: TraceStep[];
  minute: number;
  point: TracePoint;
  onChange: (minute: number) => void;
}) {
  const [lo, hi] = traceRange(steps);
  const jump = (dir: 1 | -1) => {
    const next =
      dir > 0 ? steps.find((s) => s.start > minute + 0.5)?.start : [...steps].reverse().find((s) => s.start < minute - 0.5)?.start;
    if (next !== undefined) onChange(next);
  };
  return (
    <div className="tracer">
      <label htmlFor="tracer-range" className="tracer__label">
        1日をたどる：<strong>{clockText(minute)}</strong>
      </label>
      <input
        id="tracer-range"
        type="range"
        min={lo}
        max={hi}
        step={1}
        value={minute}
        onChange={(e) => onChange(Number(e.target.value))}
        aria-valuetext={`${clockText(minute)}、${point.message}`}
      />
      <div className="tracer__buttons">
        <button type="button" onClick={() => jump(-1)}>
          ◀ 前へ
        </button>
        <button type="button" onClick={() => jump(1)}>
          次へ ▶
        </button>
      </div>
      <p className="tracer__message" aria-live="polite">
        {point.message || "時刻を動かしてください"}
      </p>
    </div>
  );
}
