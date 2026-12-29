import { useEffect, useMemo, useState } from "react";

import { createRehearsalApi, type DemoStart, type RehearsalApi } from "./api/port";
import { Icon } from "./art/Icon";
import { SampleBanner } from "./components/SampleNotice";
import { appConfig, type AppConfig } from "./config";
import { MapKindProvider, useMapKind } from "./map/mapKind";
import { AboutPage } from "./pages/AboutPage";
import { AreaPage } from "./pages/AreaPage";
import { InputPage } from "./pages/InputPage";
import { ResultPage } from "./pages/ResultPage";
import { TopPage } from "./pages/TopPage";
import { useRoute, type Route } from "./router";

import "./app.css";

function DemoResult({ api, homeId }: { api: RehearsalApi; homeId: string }) {
  const [doc, setDoc] = useState<DemoStart | null>(null);
  const [error, setError] = useState(false);
  useEffect(() => {
    let cancelled = false;
    api
      .demo(homeId)
      .then((d) => !cancelled && setDoc(d))
      .catch(() => !cancelled && setError(true));
    return () => {
      cancelled = true;
    };
  }, [api, homeId]);
  if (error) return <p role="alert">見本が見つかりません。<a href="#/">はじめに戻る</a></p>;
  if (!doc) return <p role="status">読み込んでいます…</p>;
  return (
    <ResultPage
      key={homeId}
      api={api}
      request={doc.request}
      label={doc.label}
      quick={doc.quick}
      {...(doc.response ? { initialResponse: doc.response } : {})}
    />
  );
}

function Page({ route, api, config }: { route: Route; api: RehearsalApi; config: AppConfig }) {
  const { kind } = useMapKind();
  switch (route.page) {
    case "top":
      return <TopPage api={api} />;
    case "input":
      return <InputPage key={route.input ? "edit" : "new"} api={api} {...(route.input ? { initial: route.input } : {})} />;
    case "demo":
      return <DemoResult key={route.homeId} api={api} homeId={route.homeId} />;
    case "shared":
      return <ResultPage api={api} request={route.input.request} label={route.input.label} />;
    case "area":
      return <AreaPage url={config.meshGeojsonUrl} />;
    case "about":
      return <AboutPage api={api} mapKind={kind} contact={config.contact} />;
    case "invalid":
      return (
        <p role="alert">
          このリンクは開けませんでした。<a href="#/">はじめに戻る</a>
        </p>
      );
  }
}

function Shell({ api, config }: { api: RehearsalApi; config: AppConfig }) {
  const route = useRoute();
  return (
    <>
      <a className="skip" href="#main">
        本文へ
      </a>
      {/* 結果と市町村の画面は、それぞれが自分の帯を出す */}
      {api.mode === "demo" && (route.page === "top" || route.page === "input") && <SampleBanner text="サンプルデータで表示中（デモモード：見本の結果だけで動いています）" />}
      <header className="site-header">
        <a href="#/" className="site-title">
          <Icon name="bus" size={30} />
          免許返納してみた
        </a>
      </header>
      <main id="main" tabIndex={-1}>
        <Page route={route} api={api} config={config} />
      </main>
      {/* 出典・ライセンス・問い合わせ先は「使っているデータについて」のページにまとめ、どの画面からも開けるようにする */}
      <footer className="footer">
        {route.page === "top" && <a href="#/area">市町村の担当の方へ：地区ごとの地図</a>}
        {route.page !== "about" && <a href="#/about">使っているデータについて</a>}
      </footer>
    </>
  );
}

export function App({ api, config = appConfig }: { api?: RehearsalApi; config?: AppConfig }) {
  const rehearsalApi = useMemo(() => api ?? createRehearsalApi(config), [api, config]);
  return (
    <MapKindProvider apiKey={config.googleMapsApiKey} mapId={config.googleMapId}>
      <Shell api={rehearsalApi} config={config} />
    </MapKindProvider>
  );
}
