// デモモード：見本の住所3軒の結果（data/fixtures/demo。make demo-results で作る）だけで動く。

import index from "../../../../data/fixtures/demo/index_SAMPLE.json";
import { outcomeOf } from "../result/model";
import type { DemoLink, DemoStart } from "./port";
import type { Feed, GeocodeResponse, PlacesResponse, RegionSummary, RehearsalRequest, RehearsalResponse } from "./client";

export interface DemoItem {
  home_id: string;
  label: string;
  address: string;
  expected: string;
  file: string;
}

export interface DemoDocument {
  home_id: string;
  label: string;
  reading: string;
  municipality: string;
  municipality_reading: string;
  address: string;
  expected: string;
  request: RehearsalRequest;
  response: RehearsalResponse;
}

export const DEMO_ITEMS: DemoItem[] = index.items;
export const DEMO_CHANGED_NOTE =
  "デモモードのため、見本の入力で計算した結果を表示しています（入力の変更は反映されません）";

const loaders = import.meta.glob<DemoDocument>("../../../../data/fixtures/demo/home-*_SAMPLE.json", {
  import: "default",
});

export async function loadDemo(homeId: string): Promise<DemoDocument> {
  const item = DEMO_ITEMS.find((i) => i.home_id === homeId);
  const loader = item && Object.entries(loaders).find(([path]) => path.endsWith(`/${item.file}`))?.[1];
  if (!loader) throw new Error(`見本が見つかりません：${homeId}`);
  return loader();
}

export async function loadAllDemos(): Promise<DemoDocument[]> {
  return Promise.all(DEMO_ITEMS.map((i) => loadDemo(i.home_id)));
}

/** 選べる家の一覧。結果の要点を付ける */
export async function loadDemoLinks(): Promise<DemoLink[]> {
  return (await loadAllDemos()).map((d) => ({ ...d, outcome: outcomeOf(d.response) }));
}

const normalize = (s: string) => s.replace(/[\s（）()]/g, "").toLowerCase();

/** 2点が同じ家とみなせるか（約 30m 以内） */
export function sameHome(a: { lat: number; lon: number }, b: { lat: number; lon: number }): boolean {
  return Math.abs(a.lat - b.lat) < 0.0003 && Math.abs(a.lon - b.lon) < 0.0003;
}

function sameInput(a: RehearsalRequest, b: RehearsalRequest): boolean {
  const pick = (r: RehearsalRequest) =>
    JSON.stringify({
      errands: r.errands.map((e) => ({
        category: e.category,
        times_per_week: e.weekdays?.length ? 0 : (e.times_per_week ?? 1),
        window: e.window ?? null,
        weekdays: e.weekdays ?? null,
        place_id: e.place_id ?? null,
        stay_minutes: e.stay_minutes ?? null,
      })),
      walk: { max_meters: r.walk.max_meters, avoid_steep: r.walk.avoid_steep ?? false },
      age_group: r.age_group,
      family_pickup_days: [...(r.family_pickup_days ?? [])].sort(),
    });
  return pick(a) === pick(b);
}

export class DemoRehearsalApi {
  readonly mode = "demo" as const;

  async region(): Promise<RegionSummary> {
    const [doc] = await loadAllDemos();
    if (!doc) throw new Error("見本がありません");
    return doc.response.assumptions.region;
  }

  /** 見本の結果に書いてある時刻表（有効期間のあるデータ） */
  async feeds(): Promise<Feed[]> {
    const [doc] = await loadAllDemos();
    return (doc?.response.assumptions.data_as_of ?? [])
      .filter((d) => d.valid_from !== null && d.valid_to !== null)
      .map((d) => ({
        id: d.name,
        name: d.name,
        status: "used",
        valid_from: d.valid_from,
        valid_to: d.valid_to,
        is_sample: d.is_sample,
      }));
  }

  async geocode(q: string): Promise<GeocodeResponse> {
    const query = normalize(q);
    const docs = await loadAllDemos();
    return {
      candidates: docs
        .filter((d) => query !== "" && (normalize(d.address).includes(query) || normalize(d.label).includes(query)))
        .map((d) => ({
          label: d.address,
          lat: d.request.home.lat,
          lon: d.request.home.lon,
          source: "SAMPLE",
          is_sample: true,
        })),
    };
  }

  /** 見本では行き先を選べない（「おまかせ」で計算した結果だけを持つ） */
  async places(): Promise<PlacesResponse["places"]> {
    return [];
  }

  demos(): Promise<DemoLink[]> {
    return loadDemoLinks();
  }

  async demo(homeId: string): Promise<DemoStart> {
    const { label, request, response } = await loadDemo(homeId);
    return { label, request, response, quick: true };
  }

  /** 家が見本と同じならその結果。入力が見本と違えば、そのことを前提と注意に書いて返す */
  async rehearse(request: RehearsalRequest): Promise<RehearsalResponse> {
    const docs = await loadAllDemos();
    const doc = docs.find((d) => sameHome(d.request.home, request.home));
    if (!doc) {
      throw new Error("デモモードでは見本の住所（駅前の家・坂の上の家・奥集落の家）だけを表示できます");
    }
    if (sameInput(doc.request, request)) return doc.response;
    const a = doc.response.assumptions;
    return {
      ...doc.response,
      assumptions: { ...a, notice: DEMO_CHANGED_NOTE, notes: [DEMO_CHANGED_NOTE, ...a.notes] },
    };
  }
}
