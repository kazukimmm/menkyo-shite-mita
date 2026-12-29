// 時間のかかる計算：受け付けてもらい、終わるまで様子を聞く。
// 通信が切れても job_id で続きを取り、計算が消えていたら（API の再起動など）もう一度受け付けてもらう。

import {
  ApiError,
  createRehearsalJob,
  getRehearsalJob,
  type ApiClient,
  type RehearsalJob,
  type RehearsalRequest,
  type RehearsalResponse,
} from "./client";

export interface RehearsalProgress {
  status: "waiting" | "running";
  /** 順番待ちの何番目か（1 から）。計算中なら null */
  position: number | null;
  /** 調べ終わった行き先と、調べる行き先の数（まだ決まっていなければ 0） */
  done: number;
  total: number;
  percent: number;
  /** 通信が切れていて、つなぎ直しているところ */
  offline: boolean;
}

export interface JobOptions {
  onProgress?: ((p: RehearsalProgress) => void) | undefined;
  signal?: AbortSignal | undefined;
  sleep?: (ms: number) => Promise<void>;
}

export const POLL_MS = 1000;
// 続けてこの回数つながらなければ、あきらめて知らせる（約 5 分）
const MAX_FAILURES = 100;
const RETRY_MS = 3000;
const MAX_RESUBMITS = 3;

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** 通信が切れたか、入口だけが動いている（API の再起動中など） */
const isTemporary = (e: unknown) => e instanceof ApiError && (e.status === null || e.status >= 500);

function toProgress(job: RehearsalJob, offline: boolean): RehearsalProgress | null {
  if (job.status !== "waiting" && job.status !== "running") return null;
  return { status: job.status, position: job.position, ...job.progress, offline };
}

export async function rehearseWithJob(
  client: ApiClient,
  request: RehearsalRequest,
  { onProgress, signal, sleep = wait }: JobOptions = {},
): Promise<RehearsalResponse> {
  let job = await createRehearsalJob(client, request);
  let failures = 0;
  let resubmits = 0;
  for (;;) {
    signal?.throwIfAborted();
    if (job.status === "done" && job.result) return job.result;
    if (job.status === "failed") throw new ApiError(job.error ?? "計算できませんでした", null);
    const progress = toProgress(job, failures > 0);
    if (progress) onProgress?.(progress);
    await sleep(failures > 0 ? RETRY_MS : POLL_MS);
    signal?.throwIfAborted();
    try {
      job = await getRehearsalJob(client, job.job_id);
      failures = 0;
    } catch (e) {
      if (e instanceof ApiError && e.status === 404 && resubmits < MAX_RESUBMITS) {
        resubmits += 1;
        job = await createRehearsalJob(client, request);
      } else if (isTemporary(e) && failures < MAX_FAILURES) {
        failures += 1;
      } else {
        throw e;
      }
    }
  }
}
