// 市町村向けの地図：市町村を選ぶと、メッシュを3色（＋記号）で塗り、
// 「家族なしでは暮らせない地区に住む75歳以上の人数」を大きく出す。
// メッシュの GeoJSON は設定（VITE_MESH_GEOJSON_URL）で差し替える。無ければ架空町の見本（SAMPLE）。

import { useEffect, useMemo, useState } from "react";

import sampleMeshUrl from "../../../../data/fixtures/mesh_map_sample.geojson?url";
import { SampleBanner } from "../components/SampleNotice";
import { MESH_COLORS } from "../map/meshStyle";
import { MapView } from "../map/MapView";
import { boundsOf } from "../map/polyline";
import type { LonLat, MapMarker, MeshFill, MeshStatus } from "../map/types";
import { STATUS_LABEL } from "../reasons";

export interface MeshProperties {
  mesh_code: string;
  municipality_code: string;
  municipality_name: string;
  status: MeshStatus;
  /** 将来推計の75歳以上人口。null は「不明」（0人ではない） */
  pop_75plus: number | null;
  is_sample?: boolean;
}

export interface MeshFeature {
  type: "Feature";
  properties: MeshProperties;
  geometry: { type: "Polygon"; coordinates: LonLat[][] };
}

export interface MeshCollection {
  type: "FeatureCollection";
  name?: string;
  note?: string;
  attributions?: string[];
  features: MeshFeature[];
}

// 仮: 「家族なしでは暮らせない地区」＝ RED（バスと歩きでは行けない用事がある）のメッシュ。docs/open-questions.md #33
export const CANNOT_LIVE_WITHOUT_FAMILY: MeshStatus = "RED";

export function municipalities(data: MeshCollection): { code: string; name: string }[] {
  const seen = new Map<string, string>();
  for (const f of data.features) seen.set(f.properties.municipality_code, f.properties.municipality_name);
  return [...seen].map(([code, name]) => ({ code, name }));
}

export function areaSummary(features: MeshFeature[]) {
  // 人数の分からないメッシュは unknown に数え、人数には足さない（0人として扱わない）
  const count = (status: MeshStatus) => {
    const own = features.filter((f) => f.properties.status === status).map((f) => f.properties.pop_75plus);
    const known = own.filter((p): p is number => p !== null);
    // メッシュがあるのに1つも人数が分からなければ「不明」（null）
    const people = own.length > 0 && known.length === 0 ? null : known.reduce((s, p) => s + p, 0);
    return { meshes: own.length, people };
  };
  const by: Record<MeshStatus, { meshes: number; people: number | null }> = {
    GREEN: count("GREEN"),
    YELLOW: count("YELLOW"),
    RED: count("RED"),
  };
  const unknown = features.filter((f) => f.properties.pop_75plus === null).length;
  return {
    by,
    headline: by[CANNOT_LIVE_WITHOUT_FAMILY].people,
    unknown,
    /** 人数が1つも分からない（集計を出さず、色分けだけ出す） */
    populationHidden: unknown === features.length,
  };
}

const AREA_TEXT: Record<MeshStatus, string> = {
  GREEN: "バスや列車と歩きで暮らせる",
  YELLOW: "片道はタクシーか送迎が要る",
  RED: "家族なしでは暮らせない",
};

function peopleText(people: number | null, before: string, after = ""): string {
  return people === null ? "" : `${before}75歳以上 ${people}人${after}`;
}

function centerOf(ring: LonLat[]): LonLat {
  const pts = ring.slice(0, -1);
  return [pts.reduce((s, p) => s + p[0], 0) / pts.length, pts.reduce((s, p) => s + p[1], 0) / pts.length];
}

/** 地図の色と同じ色の印 */
function Swatch({ status }: { status: MeshStatus }) {
  const { fill, mark } = MESH_COLORS[status];
  return (
    <span className="swatch" style={{ background: fill, borderColor: fill, color: mark }}>
      {STATUS_LABEL[status].mark}
    </span>
  );
}

const STATUSES = ["GREEN", "YELLOW", "RED"] as const;

export function AreaPage({ url }: { url: string | null }) {
  const source = url ?? sampleMeshUrl;
  const [data, setData] = useState<MeshCollection | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [code, setCode] = useState<string>("");

  useEffect(() => {
    let cancelled = false;
    fetch(source)
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.json() as Promise<MeshCollection>;
      })
      .then((d) => {
        if (cancelled) return;
        setData(d);
        setCode(municipalities(d)[0]?.code ?? "");
      })
      .catch(() => !cancelled && setError("メッシュの地図を読み込めませんでした"));
    return () => {
      cancelled = true;
    };
  }, [source]);

  const features = useMemo(
    () => (data ? data.features.filter((f) => f.properties.municipality_code === code) : []),
    [data, code],
  );
  const meshes = useMemo<MeshFill[]>(
    () =>
      features.map((f) => ({
        id: f.properties.mesh_code,
        rings: f.geometry.coordinates,
        status: f.properties.status,
        label: `${AREA_TEXT[f.properties.status]}${peopleText(f.properties.pop_75plus, "（", "）")}`,
      })),
    [features],
  );
  const markers = useMemo<MapMarker[]>(
    () =>
      features.map((f) => {
        const s = STATUS_LABEL[f.properties.status];
        return {
          id: `mesh-${f.properties.mesh_code}`,
          position: centerOf(f.geometry.coordinates[0] ?? []),
          kind: "mesh",
          text: `${s.mark}${f.properties.pop_75plus ?? ""}`,
          label: `${AREA_TEXT[f.properties.status]}${peopleText(f.properties.pop_75plus, "：")}`,
        };
      }),
    [features],
  );
  const bounds = useMemo(() => boundsOf(features.flatMap((f) => f.geometry.coordinates[0] ?? [])), [features]);

  if (error) return <p role="alert">{error}</p>;
  if (!data) return <p role="status">読み込んでいます…</p>;
  const list = municipalities(data);
  const summary = areaSummary(features);
  const isSample = data.features.some((f) => f.properties.is_sample);

  return (
    <div className="area">
      {isSample && <SampleBanner text={`サンプルデータで表示中（${data.note ?? "架空町の見本"}）`} />}
      <h2>市町村の地区ごとの地図</h2>
      <label htmlFor="municipality">市町村</label>
      <select id="municipality" value={code} onChange={(e) => setCode(e.target.value)}>
        {list.map((m) => (
          <option key={m.code} value={m.code}>
            {m.name}
          </option>
        ))}
      </select>
      {summary.populationHidden ? (
        <p className="area__unknown">75歳以上の人口のデータがないため、色分けだけを表示しています。</p>
      ) : (
        <div className="area__headline">
          <p className="area__label">家族なしでは暮らせない地区に住む75歳以上の人</p>
          <p className="area__number">
            {summary.headline === null ? (
              "不明"
            ) : (
              <>
                {summary.headline.toLocaleString("ja-JP")}
                <span>人</span>
              </>
            )}
          </p>
        </div>
      )}
      <ul className="area__legend" aria-label="地図の色">
        {STATUSES.map((s) => (
          <li key={s}>
            <Swatch status={s} />
            {AREA_TEXT[s]}
          </li>
        ))}
      </ul>
      <MapView ariaLabel="地区ごとの暮らしやすさの地図" meshes={meshes} markers={markers} bounds={bounds} />
      <p className="hint">地図の見たい所を押すと大きくなり、地区ごとの○△×{!summary.populationHidden && "と、75歳以上の人数"}が出ます。</p>
      <table className="data-table area__table">
        <caption>地区の分かれ方（約250m四方のメッシュ）</caption>
        <thead>
          <tr>
            <th scope="col">地区</th>
            <th scope="col">メッシュ数</th>
            {!summary.populationHidden && <th scope="col">75歳以上</th>}
          </tr>
        </thead>
        <tbody>
          {STATUSES.map((s) => (
            <tr key={s}>
              <th scope="row">
                <Swatch status={s} />
                {AREA_TEXT[s]}
              </th>
              <td>{summary.by[s].meshes}</td>
              {!summary.populationHidden && (
                <td>{summary.by[s].people === null ? "不明" : `${summary.by[s].people}人`}</td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
      {!summary.populationHidden && summary.unknown > 0 && (
        <p>
          人口がとても少ない {summary.unknown} 個のメッシュは、人数が公表されていません（近くのメッシュの人数に足されています）。
        </p>
      )}
      {data.attributions && data.attributions.length > 0 && (
        <p className="area__source">出典：{data.attributions.join("／")}</p>
      )}
    </div>
  );
}
