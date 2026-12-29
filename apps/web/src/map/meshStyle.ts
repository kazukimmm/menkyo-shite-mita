// 市町村の地図（メッシュ）の見せ方。引いたときは色だけで全体を見せ、
// メッシュが印より大きくなるまで寄ったら、印（○△×）と人数を出す。

import type { LonLat, MeshFill, MeshStatus } from "./types";

/**
 * 塗る色。色の見え方がちがう人にも分かるよう、明るさも変える（黄がいちばん明るく、赤がいちばん暗い）。
 * mark は、その色の上に書く印の色
 */
export const MESH_COLORS: Record<MeshStatus, { fill: string; mark: string }> = {
  GREEN: { fill: "#3aa99f", mark: "#1b1b1b" },
  YELLOW: { fill: "#f7c948", mark: "#1b1b1b" },
  RED: { fill: "#a3121a", mark: "#ffffff" },
};

/** 引いたとき（far）は、小さくても色が見えるように濃く、同じ色で縁取る。寄ったとき（near）は下の地図を透かす */
export const MESH_VIEW = {
  far: { fillOpacity: 0.9, lineWidth: 1.5 },
  near: { fillOpacity: 0.5, lineWidth: 1, lineColor: "#ffffff" },
} as const;

/** 印がとなりと重ならない、メッシュの幅（画面の px） */
const LABEL_MIN_PX = 44;

/**
 * 印を出してよい倍率。worldPx は、倍率 0 のときの世界の幅（MapLibre は 512、Google は 256）。
 * メッシュの無い地図では null
 */
export function labelZoom(meshes: MeshFill[], worldPx: number): number | null {
  const ring: LonLat[] = meshes[0]?.rings[0] ?? [];
  if (ring.length === 0) return null;
  const lons = ring.map((p) => p[0]);
  const width = Math.max(...lons) - Math.min(...lons);
  return Math.log2((LABEL_MIN_PX * 360) / (width * worldPx));
}
