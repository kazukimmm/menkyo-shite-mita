// 画面から使う地図。描くもの（線・印・吹き出し・範囲・メッシュ・光らせる区間）を渡すと、
// 選ばれた地図（Google か地理院地図）の MapController を通して描く。

import { lazy, Suspense, useCallback, useEffect, useState } from "react";

import { useMapKind } from "./mapKind";
import { MapLibreProvider } from "./MapLibreProvider";
import type { Bounds, MapController, MapKind, MapProviderProps, MapMarker, MapPopup, MeshFill, RouteLine } from "./types";

const GoogleMapProvider = lazy(() =>
  import("./GoogleMapProvider").then((m) => ({ default: m.GoogleMapProvider })),
);

export interface MapViewProps {
  ariaLabel: string;
  lines?: RouteLine[];
  markers?: MapMarker[];
  highlighted?: string[] | null;
  popup?: MapPopup | null;
  bounds?: Bounds | null;
  meshes?: MeshFill[] | null;
  className?: string;
  onMapClick?: MapProviderProps["onMapClick"];
}

export function MapView({
  ariaLabel,
  lines,
  markers,
  highlighted = null,
  popup = null,
  bounds = null,
  meshes = null,
  className,
  onMapClick,
}: MapViewProps) {
  const { kind, apiKey, mapId, failure, fallBack } = useMapKind();
  // 地図の種類が変わったら、新しい地図の準備を待つ（前の地図の操作は使わない）
  const [ready, setReady] = useState<{ kind: MapKind; controller: MapController } | null>(null);
  const controller = ready?.kind === kind ? ready.controller : null;
  const onReady = useCallback((c: MapController) => setReady({ kind, controller: c }), [kind]);

  useEffect(() => {
    if (controller && lines) controller.drawRoute(lines);
  }, [controller, lines]);
  useEffect(() => {
    if (controller && lines) controller.highlightLegs(highlighted);
  }, [controller, lines, highlighted]);
  useEffect(() => {
    if (controller && markers) controller.setMarkers(markers);
  }, [controller, markers]);
  useEffect(() => {
    if (controller) controller.showPopup(popup);
  }, [controller, popup]);
  useEffect(() => {
    if (controller && bounds) controller.fitBounds(bounds);
  }, [controller, bounds]);
  useEffect(() => {
    if (controller) controller.fillMeshes(meshes);
  }, [controller, meshes]);

  const cls = className ?? "map";
  return (
    <div className="map-frame">
      {kind === "google" && apiKey ? (
        <Suspense fallback={<div className={cls} aria-busy="true" />}>
          <GoogleMapProvider
            key="google"
            apiKey={apiKey}
            mapId={mapId}
            onReady={onReady}
            onFailure={fallBack}
            ariaLabel={ariaLabel}
            className={cls}
            onMapClick={onMapClick}
          />
        </Suspense>
      ) : (
        <MapLibreProvider
          key="maplibre"
          onReady={onReady}
          ariaLabel={ariaLabel}
          className={cls}
          onMapClick={onMapClick}
        />
      )}
      {failure && (
        <p className="map-note" role="status">
          {failure}。地理院地図で表示しています。
        </p>
      )}
    </div>
  );
}
