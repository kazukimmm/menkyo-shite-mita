// テスト用の偽の地図（WebGL なしで動く）。受け取った操作を記録する。

import { useEffect } from "react";

import type { MapController, MapProviderProps } from "../map/types";

export interface RecordedMap extends MapController {
  calls: { name: keyof MapController; args: unknown[] }[];
  highlighted: string[] | null;
}

export function createRecordingController(): RecordedMap {
  const rec: RecordedMap = {
    calls: [],
    highlighted: null,
    drawRoute: (...args) => void rec.calls.push({ name: "drawRoute", args }),
    highlightLegs: (ids) => {
      rec.highlighted = ids;
      rec.calls.push({ name: "highlightLegs", args: [ids] });
    },
    setMarkers: (...args) => void rec.calls.push({ name: "setMarkers", args }),
    showPopup: (...args) => void rec.calls.push({ name: "showPopup", args }),
    fitBounds: (...args) => void rec.calls.push({ name: "fitBounds", args }),
    fillMeshes: (...args) => void rec.calls.push({ name: "fillMeshes", args }),
  };
  return rec;
}

export const recorded: { current: RecordedMap | null } = { current: null };

export function FakeMapProvider({ onReady, ariaLabel }: MapProviderProps & { kind?: string }) {
  useEffect(() => {
    const controller = createRecordingController();
    recorded.current = controller;
    onReady(controller);
  }, [onReady]);
  return <div role="region" aria-label={ariaLabel} data-map-kind="fake" />;
}
