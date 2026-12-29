// どちらの地図を使うかの決まり。
// - VITE_GOOGLE_MAPS_API_KEY が空、読み込みに失敗、認証エラーのどれかなら地理院地図（MapLibre）
// - 一度切り替えたら、画面のすべての地図を地理院地図にする（種類の違う地図を混ぜない）

import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import type { MapKind } from "./types";

export interface MapKindInput {
  apiKey: string | null;
  /** 読み込みの失敗・認証エラーの理由。無ければ null */
  failure: string | null;
}

export function chooseMapKind({ apiKey, failure }: MapKindInput): MapKind {
  if (!apiKey || failure) return "maplibre";
  return "google";
}

interface MapKindState {
  kind: MapKind;
  apiKey: string | null;
  mapId: string | null;
  failure: string | null;
  fallBack: (reason: string) => void;
}

const MapKindContext = createContext<MapKindState | null>(null);

export function MapKindProvider({
  apiKey,
  mapId,
  children,
}: {
  apiKey: string | null;
  mapId: string | null;
  children: ReactNode;
}) {
  const [failure, setFailure] = useState<string | null>(null);
  const fallBack = useCallback((reason: string) => {
    setFailure((current) => current ?? reason);
  }, []);
  const value = useMemo(
    () => ({ kind: chooseMapKind({ apiKey, failure }), apiKey, mapId, failure, fallBack }),
    [apiKey, mapId, failure, fallBack],
  );
  return <MapKindContext.Provider value={value}>{children}</MapKindContext.Provider>;
}

export function useMapKind(): MapKindState {
  const value = useContext(MapKindContext);
  if (!value) throw new Error("MapKindProvider の中で使ってください");
  return value;
}
