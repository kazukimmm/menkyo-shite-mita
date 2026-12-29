import { useEffect, useState } from "react";

import type { RehearsalApi } from "../api/port";
import type { MapKind } from "../map/types";

/** 使っているデータの出典・ライセンスと、家の場所の扱い（「使っているデータについて」のページに出す） */
export function Sources({ api, mapKind }: { api: RehearsalApi; mapKind: MapKind }) {
  // 架空の町（SAMPLE）を使っているときだけ、架空だと書く。本物の地域のデータを架空と書かないため
  const [sample, setSample] = useState(false);
  useEffect(() => {
    let cancelled = false;
    api
      .feeds()
      .then((feeds) => !cancelled && setSample(feeds.some((f) => f.is_sample)))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [api]);
  return (
    <section aria-labelledby="about-sources" className="credits">
      <h3 id="about-sources">データの出典</h3>
      <ul>
        <li>
          地図：
          {mapKind === "google" ? (
            "Google（地図データ ©Google）"
          ) : (
            <a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noreferrer">
              国土地理院（地理院タイル 淡色地図）
            </a>
          )}
        </li>
        <li>時刻表・運賃：各交通事業者の GTFS データ（公共交通オープンデータ）</li>
        <li>
          道路：©{" "}
          <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">
            OpenStreetMap contributors
          </a>
          （ODbL）
        </li>
        <li>店・薬局・役場：OpenStreetMap と、各社が公開している店舗一覧（2026年12月に確認）</li>
        <li>公民館・老人福祉センター：国土数値情報（公的集会施設・福祉施設）（国土交通省）を加工して作成。時間は市町村の公開情報（2026年12月に確認）</li>
        <li>標高：国土地理院 基盤地図情報（数値標高モデル）</li>
        <li>タクシー運賃：各運輸局の公示運賃／返納支援：各市町村・事業者の公開情報</li>
        <li>行政区域・将来推計人口・医療機関：国土数値情報（国土交通省）を加工して作成</li>
        <li>
          このサービスは、国土交通省の不動産情報ライブラリのAPI機能を使用していますが、提供情報の最新性、正確性、完全性等が保証されたものではありません。
        </li>
        {sample && <li>見本（SAMPLE）の町・住所・バス・支援はすべて架空です。</li>}
      </ul>
      <h3>家の場所の扱い</h3>
      <p>
        選んだ家の場所は、そのままではサーバーに保存しません。計算の結果は、場所を約25mの升目に丸めてサーバーに残し、同じ条件のときに使い回します。
      </p>
    </section>
  );
}
