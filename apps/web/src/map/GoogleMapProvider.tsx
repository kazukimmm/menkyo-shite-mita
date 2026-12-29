// Google Maps（@vis.gl/react-google-maps）で表示する実装。
// - ストリートビューはこの地図のときだけ出す
// - Map ID（VITE_GOOGLE_MAP_ID）があれば、その淡い配色を使う。無ければ淡い配色のスタイルを当てる
// - Google の行き先情報（Places）は使わない（規約上、Google 以外の地図に出せないため）
// - 読み込みの失敗・認証エラーは onFailure で知らせる（呼ぶ側が地理院地図に切り替える）

import { APILoadingStatus, APIProvider, Map, useApiLoadingStatus, useMap } from "@vis.gl/react-google-maps";
import { useEffect, useRef } from "react";

import { labelZoom, MESH_COLORS, MESH_VIEW } from "./meshStyle";
import { markerElement, popupElement } from "./markerElement";
import type { MapController, MapMarker, MapProviderProps, MeshFill, RouteLine } from "./types";

// Map ID が無いときの淡い配色（ラベルと道路を薄くする）
const PALE_STYLES: google.maps.MapTypeStyle[] = [
  { elementType: "geometry", stylers: [{ saturation: -80 }, { lightness: 30 }] },
  { featureType: "poi", stylers: [{ visibility: "off" }] },
  { featureType: "transit", elementType: "labels.icon", stylers: [{ visibility: "off" }] },
];

const DIMMED = 0.25;
/** 倍率 0 のときの世界の幅（px） */
const WORLD_PX = 256;

function toLatLng([lon, lat]: [number, number]): google.maps.LatLngLiteral {
  return { lat, lng: lon };
}

/** HTML の印を置くための重ね合わせ（google を読み込んだ後に作る） */
function createHtmlOverlay(position: google.maps.LatLngLiteral, element: HTMLElement): google.maps.OverlayView {
  class HtmlOverlay extends google.maps.OverlayView {
    onAdd() {
      element.style.position = "absolute";
      element.style.transform = "translate(-50%, -50%)";
      this.getPanes()?.overlayMouseTarget.appendChild(element);
    }
    draw() {
      const point = this.getProjection()?.fromLatLngToDivPixel(position);
      if (point) {
        element.style.left = `${point.x}px`;
        element.style.top = `${point.y}px`;
      }
    }
    onRemove() {
      element.remove();
    }
  }
  return new HtmlOverlay();
}

export class GoogleController implements MapController {
  private polylines: { line: RouteLine; polyline: google.maps.Polyline }[] = [];
  private overlays: google.maps.OverlayView[] = [];
  private meshes: { mesh: MeshFill; polygon: google.maps.Polygon }[] = [];
  private info: google.maps.InfoWindow | null = null;

  constructor(
    private readonly map: google.maps.Map,
    private readonly container: HTMLElement,
  ) {
    container.dataset.mapReady = "true";
    map.addListener("zoom_changed", () => this.styleMeshes());
    // 引いているときは、押した所を印が読める大きさまで寄せる
    map.addListener("click", (e: google.maps.MapMouseEvent) => this.zoomTo(e.latLng));
  }

  drawRoute(lines: RouteLine[]): void {
    this.polylines.forEach((p) => p.polyline.setMap(null));
    this.polylines = lines.map((line) => ({
      line,
      polyline: new google.maps.Polyline({
        map: this.map,
        path: line.coordinates.map(toLatLng),
        strokeColor: line.color,
        strokeWeight: line.width,
        strokeOpacity: line.dashed ? 0 : 1,
        icons: line.dashed
          ? [{ icon: { path: "M 0,-1 0,1", strokeOpacity: 1, scale: line.width / 1.5 }, offset: "0", repeat: "12px" }]
          : [],
      }),
    }));
    this.container.dataset.highlightedLegs = "";
  }

  highlightLegs(legIds: string[] | null): void {
    const set = new Set(legIds ?? []);
    const any = legIds !== null && legIds.length > 0;
    for (const { line, polyline } of this.polylines) {
      const on = set.has(line.legId);
      const opacity = any && !on ? DIMMED : 1;
      polyline.setOptions({
        strokeWeight: on ? line.width + 5 : line.width,
        strokeOpacity: line.dashed ? 0 : opacity,
        zIndex: on ? 10 : 1,
      });
    }
    this.container.dataset.highlightedLegs = [...set].join(" ");
  }

  setMarkers(markers: MapMarker[]): void {
    this.overlays.forEach((o) => o.setMap(null));
    this.overlays = markers.map((marker) => {
      const el = markerElement(marker, (m) => m.popup && this.showPopup({ position: m.position, text: m.popup }));
      const overlay = createHtmlOverlay(toLatLng(marker.position), el);
      overlay.setMap(this.map);
      return overlay;
    });
  }

  showPopup(popup: Parameters<MapController["showPopup"]>[0]): void {
    this.info?.close();
    this.info = null;
    if (!popup) return;
    this.info = new google.maps.InfoWindow({ content: popupElement(popup.text), position: toLatLng(popup.position) });
    this.info.open({ map: this.map });
  }

  fitBounds([west, south, east, north]: Parameters<MapController["fitBounds"]>[0]): void {
    this.map.fitBounds({ west, south, east, north }, 48);
  }

  fillMeshes(meshes: MeshFill[] | null): void {
    this.meshes.forEach((m) => m.polygon.setMap(null));
    this.meshes = (meshes ?? []).map((mesh) => ({
      mesh,
      polygon: new google.maps.Polygon({
        map: this.map,
        paths: mesh.rings.map((ring) => ring.map(toLatLng)),
        fillColor: MESH_COLORS[mesh.status].fill,
        clickable: false,
      }),
    }));
    this.styleMeshes(true);
  }

  private labelZoom(): number | null {
    return labelZoom(
      this.meshes.map((m) => m.mesh),
      WORLD_PX,
    );
  }

  private zoomTo(at: google.maps.LatLng | null): void {
    const zoom = this.labelZoom();
    if (!at || zoom === null || this.container.dataset.meshLabels === "on") return;
    this.map.setCenter(at);
    this.map.setZoom(Math.ceil(zoom));
  }

  /** 倍率に合わせて、色だけ／印つきを切り替える（印は CSS で隠す） */
  private styleMeshes(force = false): void {
    const near = (this.map.getZoom() ?? 0) >= (this.labelZoom() ?? 0);
    const next = near ? "on" : "off";
    if (!force && this.container.dataset.meshLabels === next) return;
    this.container.dataset.meshLabels = next;
    const view = near ? MESH_VIEW.near : MESH_VIEW.far;
    for (const { mesh, polygon } of this.meshes)
      polygon.setOptions({
        fillOpacity: view.fillOpacity,
        strokeColor: near ? MESH_VIEW.near.lineColor : MESH_COLORS[mesh.status].fill,
        strokeWeight: view.lineWidth,
      });
  }
}

function Bridge({
  onReady,
  onFailure,
  container,
}: {
  onReady: MapProviderProps["onReady"];
  onFailure: (reason: string) => void;
  container: React.RefObject<HTMLDivElement | null>;
}) {
  const map = useMap();
  const status = useApiLoadingStatus();

  useEffect(() => {
    if (status === APILoadingStatus.FAILED) onFailure("Google 地図を読み込めませんでした");
    if (status === APILoadingStatus.AUTH_FAILURE) onFailure("Google 地図の鍵が使えませんでした（認証エラー）");
  }, [status, onFailure]);

  useEffect(() => {
    if (!map || !container.current) return;
    onReady(new GoogleController(map, container.current));
  }, [map, onReady, container]);
  return null;
}

export interface GoogleMapProviderProps extends MapProviderProps {
  apiKey: string;
  mapId: string | null;
  onFailure: (reason: string) => void;
}

export function GoogleMapProvider({
  apiKey,
  mapId,
  onReady,
  onFailure,
  ariaLabel,
  className,
  onMapClick,
}: GoogleMapProviderProps) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <div ref={ref} className={className ?? "map"} role="region" aria-label={ariaLabel} data-map-kind="google">
      <APIProvider apiKey={apiKey} language="ja" region="JP" onError={() => onFailure("Google 地図を読み込めませんでした")}>
        <Map
          defaultCenter={{ lat: 35.681, lng: 139.767 }}
          defaultZoom={14}
          gestureHandling="cooperative"
          streetViewControl
          mapTypeControl={false}
          clickableIcons={false}
          {...(mapId ? { mapId } : { styles: PALE_STYLES })}
          style={{ width: "100%", height: "100%" }}
          onClick={(e) => {
            const p = e.detail.latLng;
            if (p && onMapClick) onMapClick([p.lng, p.lat]);
          }}
        />
        <Bridge onReady={onReady} onFailure={onFailure} container={ref} />
      </APIProvider>
    </div>
  );
}
