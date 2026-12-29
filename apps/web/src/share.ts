// 結果の画面の URL。入力を URL の # 以降に入れる（# 以降はサーバーに送られない。保存もしない）。

import type { RehearsalRequest } from "./api/client";

export interface SharedInput {
  request: RehearsalRequest;
  /** 住所の表示名（画面に出すだけ） */
  label: string;
}

const PREFIX = "#/r/";

function toBase64Url(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = "";
  for (const b of bytes) binary += String.fromCharCode(b);
  return btoa(binary).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function fromBase64Url(text: string): string {
  const b64 = text.replace(/-/g, "+").replace(/_/g, "/");
  const binary = atob(b64 + "=".repeat((4 - (b64.length % 4)) % 4));
  return new TextDecoder().decode(Uint8Array.from(binary, (c) => c.charCodeAt(0)));
}

/** 前の形（月の回数 per_month）のリンクも開けるように、1週間の回数に直す */
function withWeeklyTimes(request: RehearsalRequest): RehearsalRequest {
  type Old = RehearsalRequest["errands"][number] & { per_month?: number };
  return {
    ...request,
    errands: (request.errands as Old[]).map(({ per_month, ...e }) =>
      per_month === undefined || e.weekdays?.length ? e : { ...e, times_per_week: Math.min(7, Math.max(1, Math.round(per_month / 4))) },
    ),
  };
}

export function encodeShare(input: SharedInput): string {
  return PREFIX + toBase64Url(JSON.stringify({ v: 1, ...input }));
}

/** # 以降から入力を取り出す。形が違えば null */
export function decodeShare(hash: string): SharedInput | null {
  if (!hash.startsWith(PREFIX)) return null;
  try {
    const data = JSON.parse(fromBase64Url(hash.slice(PREFIX.length))) as Partial<SharedInput> & { v?: number };
    if (data.v !== 1 || !data.request || typeof data.label !== "string") return null;
    const r = data.request;
    if (!r.home || !Array.isArray(r.errands) || !r.walk || !r.age_group) return null;
    return { request: withWeeklyTimes(r), label: data.label };
  } catch {
    return null;
  }
}
