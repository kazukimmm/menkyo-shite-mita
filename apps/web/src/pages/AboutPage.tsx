import { useEffect, useState } from "react";

import type { Feed, RegionSummary } from "../api/client";
import type { RehearsalApi } from "../api/port";
import { ContactLine } from "../components/Contact";
import { Sources } from "../components/Sources";
import { uncoveredRailText } from "../components/UncoveredRail";
import type { Contact } from "../config";
import type { MapKind } from "../map/types";

type FeedsLoad = { kind: "loading" } | { kind: "ok"; feeds: Feed[] } | { kind: "error" };
type Load = { kind: "loading" } | { kind: "ok"; region: RegionSummary } | { kind: "error" };

/** データ一覧：使っている時刻表と、期限切れで対象外の時刻表 */
function FeedList({ load }: { load: FeedsLoad }) {
  if (load.kind === "loading") return <p role="status">確かめています…</p>;
  if (load.kind === "error") return <p>時刻表の一覧を読み込めませんでした。時間をおいて開き直してください。</p>;
  return (
    <ul className="feeds">
      {load.feeds.map((f) => (
        <li key={f.id}>
          {f.name}
          {f.valid_from && f.valid_to && `（${f.valid_from}〜${f.valid_to} 有効）`}
          {f.is_sample && "【架空 SAMPLE】"}
          {f.status === "expired" && <strong>：対象外（時刻表の期限切れ）</strong>}
        </li>
      ))}
    </ul>
  );
}

/** 公開されていないため、手で作った鉄道の時刻表・運賃の説明と出典 */
function HandmadeRail({ rail }: { rail: NonNullable<RegionSummary["handmade_rail"]> }) {
  return (
    <section aria-labelledby="about-rail">
      <h3 id="about-rail">鉄道の時刻表と運賃</h3>
      <p>{rail.text}</p>
      {rail.station_attribution && <p>駅の位置：{rail.station_attribution}</p>}
      <details>
        <summary>使った資料（{rail.sources.length}件）</summary>
        <ul className="sources">
          {rail.sources.map((s) => (
            <li key={s.url}>
              {s.operator}「
              <a href={s.url} target="_blank" rel="noreferrer">
                {s.title}
              </a>
              」{s.revised && ` ${s.revised}`}
              {s.used_for && <span className="sources__use">使った所：{s.used_for}</span>}
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

/** 使っているデータについて：何を計算し、何が入っていないか、どのデータを使っているか */
export function AboutPage({ api, mapKind, contact }: { api: RehearsalApi; mapKind: MapKind; contact: Contact | null }) {
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [feeds, setFeeds] = useState<FeedsLoad>({ kind: "loading" });
  useEffect(() => {
    let cancelled = false;
    api
      .region()
      .then((region) => !cancelled && setLoad({ kind: "ok", region }))
      .catch(() => !cancelled && setLoad({ kind: "error" }));
    api
      .feeds()
      .then((list) => !cancelled && setFeeds({ kind: "ok", feeds: list }))
      .catch(() => !cancelled && setFeeds({ kind: "error" }));
    return () => {
      cancelled = true;
    };
  }, [api]);

  return (
    <article className="about">
      <h2>使っているデータについて</h2>
      <p>
        家の住所といつもの用事から、車を手放したあとの1週間を、公共交通の時刻表で先に試すページです。
        公共交通オープンデータチャレンジ2026 の応募作品です。
      </p>
      <section aria-labelledby="about-missing">
        <h3 id="about-missing">計算に入っていないもの</h3>
        {load.kind === "loading" && <p role="status">確かめています…</p>}
        {load.kind === "error" && <p role="alert">対象の地域の情報を読み込めませんでした。時間をおいて開き直してください。</p>}
        {load.kind === "ok" &&
          (load.region.uncovered_rail ? (
            <p>
              <strong>{uncoveredRailText(load.region)}</strong>
              駅の近くでは、列車を使えば結果より安く、または楽に行けることがあります。
            </p>
          ) : (
            <p>{load.region.name}では、時刻表が無いために外した鉄道はありません。</p>
          ))}
      </section>
      {load.kind === "ok" && load.region.handmade_rail && <HandmadeRail rail={load.region.handmade_rail} />}
      <section aria-labelledby="about-feeds">
        <h3 id="about-feeds">データ一覧（時刻表）</h3>
        <p>計算に使う週より前に有効期限が切れる時刻表は、計算に入れていません。</p>
        <FeedList load={feeds} />
      </section>
      <section aria-labelledby="about-basis">
        <h3 id="about-basis">結果の見方</h3>
        <p>
          時刻表と公示運賃にもとづく<strong>目安</strong>です。実際の運行や運賃は、事業者に確かめてください。
        </p>
      </section>
      <Sources api={api} mapKind={mapKind} />
      <ContactLine contact={contact} />
      <p>
        <a href="#/">はじめに戻る</a>
      </p>
    </article>
  );
}
