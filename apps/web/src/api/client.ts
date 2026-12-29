// API の呼び出し口。型は packages/contracts/openapi.yaml から自動生成した schema.gen.ts を使う。
import createClient from "openapi-fetch";

import { appConfig } from "../config";
import type { components, paths } from "./schema.gen";

type Schemas = components["schemas"];
export type HealthResponse = Schemas["HealthResponse"];
export type GeocodeResponse = Schemas["GeocodeResponse"];
export type PlacesResponse = Schemas["PlacesResponse"];
export type PlaceCategory = Schemas["PlaceCategory"];
export type SupportResponse = Schemas["SupportResponse"];
export type RehearsalRequest = Schemas["RehearsalRequest"];
export type RehearsalResponse = Schemas["RehearsalResponse"];
export type RehearsalJob = Schemas["RehearsalJob"];
export type DemoHome = Schemas["DemoHomeOut"];
export type RegionSummary = Schemas["RegionSummary"];
export type Feed = Schemas["FeedOut"];
export type Assumptions = Schemas["AssumptionsOut"];

/** fetchImpl を渡すとネットワークに出ずに試せる（テスト用の偽物） */
export function createApiClient(
  baseUrl: string = appConfig.apiBaseUrl ?? "/api",
  fetchImpl?: (request: Request) => Promise<Response>,
) {
  return createClient<paths>({ baseUrl, ...(fetchImpl ? { fetch: fetchImpl } : {}) });
}

export type ApiClient = ReturnType<typeof createApiClient>;

/** API が返したエラー。422 のときは、正しくない項目の場所と文を持つ */
export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
    readonly details: { loc: (string | number)[]; msg: string }[] = [],
  ) {
    super(message);
    this.name = "ApiError";
  }
}

function toError(status: number | undefined, error: unknown): ApiError {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (Array.isArray(detail)) {
    const items = detail as { loc: (string | number)[]; msg: string }[];
    // 家が地域の外のときは、理由をそのまま見せる（ほかは項目名が英語なので出さない）
    const outside = (detail as { type?: string; msg: string }[]).find((d) => d.type === "outside_region");
    return new ApiError(outside ? `${outside.msg}。家の場所を選び直してください` : "入力を確かめてください", status ?? null, items);
  }
  if (typeof detail === "string") return new ApiError(detail, status ?? null);
  return new ApiError("API に接続できませんでした", status ?? null);
}

async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result: { data?: T; error?: unknown; response: Response };
  try {
    result = await call;
  } catch {
    throw new ApiError("API に接続できませんでした", null);
  }
  if (result.error !== undefined || result.data === undefined) {
    throw toError(result.response.status, result.error);
  }
  return result.data;
}

export function fetchHealth(client: ApiClient): Promise<HealthResponse> {
  return unwrap(client.GET("/health"));
}

export function geocode(client: ApiClient, q: string): Promise<GeocodeResponse> {
  return unwrap(client.GET("/geocode", { params: { query: { q } } }));
}

export function listPlaces(
  client: ApiClient,
  query: { lat: number; lon: number; category?: PlaceCategory; radius_m?: number; limit?: number },
): Promise<PlacesResponse> {
  return unwrap(client.GET("/places", { params: { query } }));
}

export function listSupport(client: ApiClient, municipalityCode: string): Promise<SupportResponse> {
  return unwrap(
    client.GET("/support", { params: { query: { municipality_code: municipalityCode } } }),
  );
}

export function runRehearsal(client: ApiClient, body: RehearsalRequest): Promise<RehearsalResponse> {
  return unwrap(client.POST("/rehearsal", { body }));
}

/** 計算を受け付けてもらう（すぐ job_id が返る） */
export function createRehearsalJob(client: ApiClient, body: RehearsalRequest): Promise<RehearsalJob> {
  return unwrap(client.POST("/rehearsal/jobs", { body }));
}

export function getRehearsalJob(client: ApiClient, jobId: string): Promise<RehearsalJob> {
  return unwrap(client.GET("/rehearsal/jobs/{job_id}", { params: { path: { job_id: jobId } } }));
}

/** 時刻表の一覧（使っているもの・期限切れで対象外のもの） */
export async function listFeeds(client: ApiClient): Promise<Feed[]> {
  return (await unwrap(client.GET("/feeds"))).feeds;
}

export async function listDemos(client: ApiClient): Promise<DemoHome[]> {
  return (await unwrap(client.GET("/demos"))).demos;
}

/** 結果の前提から、画面に出す注意（「サンプルデータで表示中」など）。出さなくてよければ null */
export function sampleNotice(assumptions: Assumptions): string | null {
  if (assumptions.notice) return assumptions.notice;
  if (assumptions.uses_sample_data) return "サンプルデータで表示中";
  return null;
}
