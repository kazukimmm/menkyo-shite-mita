import { describe, expect, it, vi } from "vitest";

import { createApiClient, type RehearsalJob, type RehearsalRequest } from "./client";
import { rehearseWithJob, type RehearsalProgress } from "./jobs";
import { HttpRehearsalApi } from "./port";

const request: RehearsalRequest = {
  home: { lat: 0, lon: 0 },
  errands: [{ category: "hospital", times_per_week: 1 }],
  walk: { max_meters: 500 },
  age_group: "75_84",
};
const RESULT = { week: [] } as unknown as RehearsalJob["result"];
const job = (over: Partial<RehearsalJob>): RehearsalJob => ({
  job_id: "job-0123456789abcdef",
  status: "running",
  position: null,
  progress: { done: 0, total: 0, percent: 0 },
  result: null,
  error: null,
  ...over,
});

type Reply = { status: number; body: unknown } | "offline";
const ok = (body: unknown): Reply => ({ status: 200, body });

function server(replies: Reply[]) {
  const calls: string[] = [];
  const client = createApiClient("http://api.test", (req) => {
    calls.push(`${req.method} ${new URL(req.url).pathname}`);
    const reply = replies.shift();
    if (!reply) throw new Error("呼びすぎ");
    if (reply === "offline") return Promise.reject(new TypeError("network"));
    return Promise.resolve(
      new Response(JSON.stringify(reply.body), {
        status: reply.status,
        headers: { "Content-Type": "application/json" },
      }),
    );
  });
  return { client, calls };
}

const sleep = () => Promise.resolve();
const POST = "POST /rehearsal/jobs";
const GET = "GET /rehearsal/jobs/job-0123456789abcdef";

describe("受付 → 進み具合 → 結果", () => {
  it("順番待ちと進み具合を知らせ、終わったら結果を返す", async () => {
    const { client, calls } = server([
      ok(job({ status: "waiting", position: 2 })),
      ok(job({ progress: { done: 3, total: 9, percent: 30 } })),
      ok(job({ status: "done", result: RESULT })),
    ]);
    const seen: RehearsalProgress[] = [];
    const result = await rehearseWithJob(client, request, { onProgress: (p) => seen.push(p), sleep });
    expect(result).toEqual(RESULT);
    expect(calls).toEqual([POST, GET, GET]);
    expect(seen.map((p) => [p.status, p.position, p.done, p.total])).toEqual([
      ["waiting", 2, 0, 0],
      ["running", null, 3, 9],
    ]);
  });

  it("通信が切れても、同じ job_id で続きを取る", async () => {
    const { client, calls } = server([
      ok(job({})),
      "offline",
      { status: 502, body: {} },
      ok(job({ status: "done", result: RESULT })),
    ]);
    const seen: boolean[] = [];
    await rehearseWithJob(client, request, { onProgress: (p) => seen.push(p.offline), sleep });
    expect(calls).toEqual([POST, GET, GET, GET]);
    expect(seen).toEqual([false, true, true]);
  });

  it("計算が消えていたら（API の再起動）、もう一度受け付けてもらう", async () => {
    const { client, calls } = server([
      ok(job({})),
      { status: 404, body: { detail: "その計算は見つかりません" } },
      ok(job({ status: "done", result: RESULT })),
    ]);
    await rehearseWithJob(client, request, { sleep });
    expect(calls).toEqual([POST, GET, POST]);
  });

  it("失敗と、順番待ちがいっぱいのときは、理由の文をそのまま伝える", async () => {
    const failed = server([ok(job({ status: "failed", error: "経路計算エンジンが使えません" }))]);
    await expect(rehearseWithJob(failed.client, request, { sleep })).rejects.toThrow("経路計算エンジンが使えません");
    const busy = server([{ status: 503, body: { detail: "いまは混み合っています。しばらくしてからお試しください" } }]);
    await expect(rehearseWithJob(busy.client, request, { sleep })).rejects.toThrow(/混み合っています/);
  });

  it("画面を離れたら、聞くのをやめる", async () => {
    const { client, calls } = server([ok(job({}))]);
    const abort = new AbortController();
    const run = rehearseWithJob(client, request, {
      signal: abort.signal,
      sleep: () => {
        abort.abort();
        return Promise.resolve();
      },
    });
    await expect(run).rejects.toThrow();
    expect(calls).toEqual([POST]);
  });
});

describe("どちらの呼び方を使うか", () => {
  it("すぐ返る見本の住所は POST /rehearsal、自由入力は受付を使う", async () => {
    const quick = server([ok(RESULT)]);
    await new HttpRehearsalApi(quick.client).rehearse(request, { quick: true });
    expect(quick.calls).toEqual(["POST /rehearsal"]);
    const free = server([ok(job({ status: "done", result: RESULT }))]);
    await new HttpRehearsalApi(free.client).rehearse(request, { onProgress: vi.fn() });
    expect(free.calls).toEqual([POST]);
  });

  it("本物のデータで見本が無いときは、架空町の見本を出さない", async () => {
    const health = (is_fake: boolean) => ok({ components: { data: { is_fake } } });
    const real = server([ok({ demos: [] }), health(false)]);
    expect(await new HttpRehearsalApi(real.client).demos()).toEqual([]);
    const sample = server([ok({ demos: [] }), health(true)]);
    expect((await new HttpRehearsalApi(sample.client).demos()).length).toBeGreaterThan(0);
  });
});
