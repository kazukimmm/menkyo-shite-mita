// 歩く区間の標高グラフ（距離 → 標高）。急坂の部分は赤い帯と「急な坂」の文字で示す（色だけに頼らない）。
// グラフに触れる・キーボードの左右で、その地点の距離と標高を読める。表でも見られる。

import { useId, useState, type KeyboardEvent, type PointerEvent } from "react";

import type { components } from "../api/schema.gen";

type Leg = components["schemas"]["LegOut"];

const W = 640;
const H = 260;
const PAD = { left: 78, right: 16, top: 36, bottom: 48 };
const LINE = "#1f5fbf";
const STEEP = "#c4161c";

function niceStep(range: number, target: number): number {
  const raw = range / target;
  const pow = 10 ** Math.floor(Math.log10(raw));
  return [1, 2, 5, 10].map((m) => m * pow).find((s) => s >= raw) ?? raw;
}

export function ElevationChart({ leg, title }: { leg: Leg; title: string }) {
  const points: [number, number][] = (leg.elevation ?? []).map((p) => [p[0] ?? 0, p[1] ?? 0]);
  const [index, setIndex] = useState<number | null>(null);
  const titleId = useId();
  if (points.length < 2) return null;

  const maxD = points[points.length - 1]?.[0] ?? 1;
  const elevations = points.map((p) => p[1]);
  const lo = Math.floor(Math.min(...elevations) - 2);
  const hi = Math.ceil(Math.max(...elevations) + 2);
  const x = (d: number) => PAD.left + (d / maxD) * (W - PAD.left - PAD.right);
  const y = (e: number) => PAD.top + (1 - (e - lo) / (hi - lo)) * (H - PAD.top - PAD.bottom);
  const path = points.map(([d, e], i) => `${i ? "L" : "M"}${x(d).toFixed(1)},${y(e).toFixed(1)}`).join("");
  const yStep = niceStep(hi - lo, 4);
  const yTicks: number[] = [];
  for (let v = Math.ceil(lo / yStep) * yStep; v <= hi; v += yStep) yTicks.push(v);
  const xStep = niceStep(maxD, 5);
  const xTicks: number[] = [];
  for (let v = 0; v <= maxD; v += xStep) xTicks.push(v);
  const rise = Math.max(0, (points[points.length - 1]?.[1] ?? 0) - (points[0]?.[1] ?? 0));

  const nearest = (d: number) =>
    points.reduce((best, p, i) => (Math.abs(p[0] - d) < Math.abs((points[best]?.[0] ?? 0) - d) ? i : best), 0);
  const onPointer = (event: PointerEvent<SVGSVGElement>) => {
    const rect = event.currentTarget.getBoundingClientRect();
    const px = ((event.clientX - rect.left) / rect.width) * W;
    setIndex(nearest(((px - PAD.left) / (W - PAD.left - PAD.right)) * maxD));
  };
  const onKey = (event: KeyboardEvent<SVGSVGElement>) => {
    if (event.key === "ArrowRight") setIndex((i) => Math.min(points.length - 1, (i ?? -1) + 1));
    else if (event.key === "ArrowLeft") setIndex((i) => Math.max(0, (i ?? 1) - 1));
    else return;
    event.preventDefault();
  };
  const current = index === null ? null : points[index];

  return (
    <figure className="elevation">
      <figcaption id={titleId}>
        {title}（{Math.round(maxD)}m、上り {Math.round(rise)}m）
        {leg.steep_sections.length > 0 && <span className="steep-tag">急な坂 {leg.steep_sections.length}か所</span>}
      </figcaption>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-labelledby={titleId}
        tabIndex={0}
        onPointerMove={onPointer}
        onPointerLeave={() => setIndex(null)}
        onKeyDown={onKey}
        onBlur={() => setIndex(null)}
      >
        {yTicks.map((v) => (
          <g key={`y${v}`}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(v)} y2={y(v)} className="grid" />
            <text x={PAD.left - 8} y={y(v)} className="axis" textAnchor="end" dominantBaseline="middle">
              {v}m
            </text>
          </g>
        ))}
        {xTicks.map((v) => (
          <text key={`x${v}`} x={x(v)} y={H - PAD.bottom + 32} className="axis" textAnchor="middle">
            {v}m
          </text>
        ))}
        {leg.steep_sections.map((s, i) => (
          <g key={i}>
            <rect
              x={x(s.start_m)}
              width={Math.max(2, x(s.end_m) - x(s.start_m))}
              y={PAD.top}
              height={H - PAD.top - PAD.bottom}
              fill={STEEP}
              opacity={0.14}
            />
            <text x={(x(s.start_m) + x(s.end_m)) / 2} y={PAD.top - 8} className="steep-label" textAnchor="middle">
              急な坂 {Math.round(s.max_grade_percent)}%
            </text>
          </g>
        ))}
        <path d={path} fill="none" stroke={LINE} strokeWidth={2} strokeLinejoin="round" />
        {leg.steep_sections.map((s, i) => {
          const seg = points.filter(([d]) => d >= s.start_m && d <= s.end_m);
          if (seg.length < 2) return null;
          const d = seg.map(([dd, e], j) => `${j ? "L" : "M"}${x(dd).toFixed(1)},${y(e).toFixed(1)}`).join("");
          return <path key={`s${i}`} d={d} fill="none" stroke={STEEP} strokeWidth={4} strokeLinecap="round" />;
        })}
        {current && (
          <g>
            <line x1={x(current[0])} x2={x(current[0])} y1={PAD.top} y2={H - PAD.bottom} className="crosshair" />
            <circle cx={x(current[0])} cy={y(current[1])} r={5} fill={LINE} stroke="#fff" strokeWidth={2} />
          </g>
        )}
      </svg>
      <p className="readout" aria-live="polite">
        {current
          ? `始まりから ${Math.round(current[0])}m：標高 ${current[1].toFixed(1)}m`
          : "グラフに触れる（または選んで ← → キー）と、その地点の標高を出します"}
      </p>
      <details>
        <summary>表で見る</summary>
        <table className="data-table">
          <thead>
            <tr>
              <th scope="col">始まりからの距離</th>
              <th scope="col">標高</th>
            </tr>
          </thead>
          <tbody>
            {points
              .filter((_, i) => i % Math.max(1, Math.ceil(points.length / 15)) === 0 || i === points.length - 1)
              .map(([d, e]) => (
                <tr key={d}>
                  <td>{Math.round(d)}m</td>
                  <td>{e.toFixed(1)}m</td>
                </tr>
              ))}
          </tbody>
        </table>
      </details>
    </figure>
  );
}
