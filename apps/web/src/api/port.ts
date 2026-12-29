// API を呼ぶ部分の差し替え口。
//  - HttpRehearsalApi：本物の API（VITE_API_BASE_URL）
//  - DemoRehearsalApi：デモモード。API を呼ばず、data/fixtures/demo の見本の結果だけで動く
// どちらを使うかは createRehearsalApi（設定）だけで決める。入力した住所はサーバーに保存しない（結果は、場所を約 25m に丸めて残る）。

import type { AppConfig } from "../config";
import {
  createApiClient,
  fetchHealth,
  geocode,
  listDemos,
  listFeeds,
  listPlaces,
  runRehearsal,
  type ApiClient,
  type Feed,
  type GeocodeResponse,
  type PlaceCategory,
  type PlacesResponse,
  type RegionSummary,
  type RehearsalRequest,
  type RehearsalResponse,
} from "./client";
import type { Outcome } from "../result/model";
import { DemoRehearsalApi, loadDemo, loadDemoLinks } from "./demo";
import { rehearseWithJob, type RehearsalProgress } from "./jobs";

/** 選べる家（見本の住所）。request は、その家で前もって計算したときの条件 */
export interface DemoLink {
  home_id: string;
  label: string;
  /** 読みがな（分からなければ空） */
  reading: string;
  municipality: string;
  municipality_reading: string;
  request: RehearsalRequest;
  address: string;
  expected: string;
  /** 前もって計算した結果の要点（無ければ null） */
  outcome: Outcome | null;
}

/** 見本の住所を選んだときの、はじめの条件 */
export interface DemoStart {
  label: string;
  request: RehearsalRequest;
  /** 画面に入っている結果（架空町の見本だけ） */
  response?: RehearsalResponse;
  /** 前もって計算した結果があり、すぐ返る */
  quick: boolean;
}

export interface RehearseOptions {
  /** すぐ返ると分かっている計算（見本の住所）。受付をせず、結果を直接もらう */
  quick?: boolean;
  onProgress?: (p: RehearsalProgress) => void;
  signal?: AbortSignal;
}

export interface RehearsalApi {
  readonly mode: "api" | "demo";
  /** 対象の地域（計算に入っていない鉄道の名前を含む） */
  region(): Promise<RegionSummary>;
  /** 時刻表の一覧（使っているもの・期限切れで対象外のもの） */
  feeds(): Promise<Feed[]>;
  geocode(q: string): Promise<GeocodeResponse>;
  /** 家から近い順の行き先（かかりつけの病院などを選ぶため） */
  places(home: { lat: number; lon: number }, category?: PlaceCategory): Promise<PlacesResponse["places"]>;
  rehearse(request: RehearsalRequest, options?: RehearseOptions): Promise<RehearsalResponse>;
  demos(): Promise<DemoLink[]>;
  /** 無ければエラー */
  demo(homeId: string): Promise<DemoStart>;
}

/** 行き先を選ぶときに並べる数 */
const PLACE_LIMIT = 50;

export class HttpRehearsalApi implements RehearsalApi {
  readonly mode = "api" as const;
  constructor(private readonly client: ApiClient) {}

  async region(): Promise<RegionSummary> {
    return (await fetchHealth(this.client)).region;
  }

  feeds(): Promise<Feed[]> {
    return listFeeds(this.client);
  }

  geocode(q: string): Promise<GeocodeResponse> {
    return geocode(this.client, q);
  }

  async places(home: { lat: number; lon: number }, category?: PlaceCategory): Promise<PlacesResponse["places"]> {
    const query = { lat: home.lat, lon: home.lon, ...(category ? { category } : {}), limit: PLACE_LIMIT };
    return (await listPlaces(this.client, query)).places;
  }

  rehearse(request: RehearsalRequest, options: RehearseOptions = {}): Promise<RehearsalResponse> {
    if (options.quick) return runRehearsal(this.client, request);
    return rehearseWithJob(this.client, request, options);
  }

  /** API がデータの版を持たない（手元の開発など）ときは、架空町を使っている場合だけ、画面に入っている見本を出す */
  async demos(): Promise<DemoLink[]> {
    const demos = await listDemos(this.client);
    if (demos.length > 0) return demos;
    const { components } = await fetchHealth(this.client);
    return components.data.is_fake ? loadDemoLinks() : [];
  }

  async demo(homeId: string): Promise<DemoStart> {
    const found = (await listDemos(this.client)).find((d) => d.home_id === homeId);
    if (found) return { label: found.label, request: found.request, quick: found.ready };
    const { label, request, response } = await loadDemo(homeId);
    return { label, request, response, quick: false };
  }
}

export function createRehearsalApi(config: Pick<AppConfig, "apiBaseUrl">): RehearsalApi {
  if (config.apiBaseUrl === null) return new DemoRehearsalApi();
  return new HttpRehearsalApi(createApiClient(config.apiBaseUrl));
}
