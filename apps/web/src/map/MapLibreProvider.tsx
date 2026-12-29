// 地理院地図（淡色地図）を MapLibre GL JS で表示する実装。出典「国土地理院」を表示する。

import "maplibre-gl/dist/maplibre-gl.css";

import type { FeatureCollection } from "geojson";
import * as maplibregl from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url";
import { useEffect, useRef } from "react";

import { labelZoom, MESH_COLORS, MESH_VIEW } from "./meshStyle";
import { markerElement, popupElement } from "./markerElement";
import type { MapController, MapProviderProps, MeshFill, RouteLine } from "./types";

// MapLibre の描画用 worker を、バンドルした URL から読む
maplibregl.setWorkerUrl(workerUrl);

export const GSI_PALE_TILES = "https://cyberjapandata.gsi.go.jp/xyz/pale/{z}/{x}/{y}.png";
export const GSI_ATTRIBUTION =
  '<a href="https://maps.gsi.go.jp/development/ichiran.html" target="_blank" rel="noreferrer">国土地理院</a>';

const ROUTE_SOURCE = "route";
const MESH_SOURCE = "mesh";
const DIMMED = 0.25;
/** 倍率 0 のときの世界の幅（px） */
const WORLD_PX = 512;

export function gsiStyle(): maplibregl.StyleSpecification {
  return {
    version: 8,
    sources: {
      gsi: {
        type: "raster",
        tiles: [GSI_PALE_TILES],
        tileSize: 256,
        minzoom: 2,
        maxzoom: 18,
        attribution: GSI_ATTRIBUTION,
      },
    },
    layers: [{ id: "gsi", type: "raster", source: "gsi" }],
  };
}

function routeCollection(lines: RouteLine[]): FeatureCollection {
  return {
    type: "FeatureCollection",
    features: lines.map((l, i) => ({
      type: "Feature",
      id: i,
      properties: { lineId: l.id, legId: l.legId, kind: l.kind, color: l.color, width: l.width, dashed: l.dashed },
      geometry: { type: "LineString", coordinates: l.coordinates },
    })),
  };
}

function meshCollection(meshes: MeshFill[]): FeatureCollection {
  return {
    type: "FeatureCollection",
    features: meshes.map((m) => ({
      type: "Feature",
      properties: { id: m.id, status: m.status, color: MESH_COLORS[m.status].fill },
      geometry: { type: "Polygon", coordinates: m.rings },
    })),
  };
}

class MapLibreController implements MapController {
  private markers: maplibregl.Marker[] = [];
  private popup: maplibregl.Popup | null = null;
  private lines: RouteLine[] = [];
  private meshes: MeshFill[] = [];
  private near: boolean | null = null;

  constructor(
    private readonly map: maplibregl.Map,
    private readonly container: HTMLElement,
  ) {
    map.addSource(ROUTE_SOURCE, { type: "geojson", data: routeCollection([]) });
    map.addSource(MESH_SOURCE, { type: "geojson", data: meshCollection([]) });
    map.addLayer({
      id: "mesh-fill",
      type: "fill",
      source: MESH_SOURCE,
      paint: { "fill-color": ["get", "color"], "fill-opacity": MESH_VIEW.far.fillOpacity },
    });
    map.addLayer({
      id: "mesh-line",
      type: "line",
      source: MESH_SOURCE,
      paint: { "line-color": ["get", "color"], "line-width": MESH_VIEW.far.lineWidth },
    });
    map.on("zoom", () => this.styleMeshes());
    // 引いているときは、押した所を印が読める大きさまで寄せる
    map.on("click", (e) => {
      const zoom = labelZoom(this.meshes, WORLD_PX);
      if (zoom !== null && !this.near) map.easeTo({ center: e.lngLat, zoom: zoom + 0.1 });
    });
    const opacity: maplibregl.ExpressionSpecification = [
      "case",
      ["boolean", ["feature-state", "dimmed"], false],
      DIMMED,
      1,
    ];
    const width: maplibregl.ExpressionSpecification = [
      "case",
      ["boolean", ["feature-state", "highlighted"], false],
      ["+", ["get", "width"], 5],
      ["get", "width"],
    ];
    // 光らせた区間の下に白い縁を出す
    map.addLayer({
      id: "route-glow",
      type: "line",
      source: ROUTE_SOURCE,
      layout: { "line-cap": "round", "line-join": "round" },
      paint: {
        "line-color": "#ffd400",
        "line-width": ["+", ["get", "width"], 12],
        "line-opacity": ["case", ["boolean", ["feature-state", "highlighted"], false], 0.9, 0],
      },
    });
    map.addLayer({
      id: "route-solid",
      type: "line",
      source: ROUTE_SOURCE,
      filter: ["!", ["get", "dashed"]],
      layout: { "line-cap": "round", "line-join": "round" },
      paint: { "line-color": ["get", "color"], "line-width": width, "line-opacity": opacity },
    });
    map.addLayer({
      id: "route-dashed",
      type: "line",
      source: ROUTE_SOURCE,
      filter: ["get", "dashed"],
      paint: {
        "line-color": ["get", "color"],
        "line-width": width,
        "line-opacity": opacity,
        "line-dasharray": [1.5, 1.5],
      },
    });
  }

  drawRoute(lines: RouteLine[]): void {
    this.lines = lines;
    this.map.removeFeatureState({ source: ROUTE_SOURCE });
    (this.map.getSource(ROUTE_SOURCE) as maplibregl.GeoJSONSource).setData(routeCollection(lines));
    this.container.dataset.highlightedLegs = "";
  }

  highlightLegs(legIds: string[] | null): void {
    const set = new Set(legIds ?? []);
    this.lines.forEach((line, i) => {
      const highlighted = set.has(line.legId);
      this.map.setFeatureState(
        { source: ROUTE_SOURCE, id: i },
        { highlighted, dimmed: legIds !== null && legIds.length > 0 && !highlighted },
      );
    });
    this.container.dataset.highlightedLegs = [...set].join(" ");
  }

  setMarkers(markers: Parameters<MapController["setMarkers"]>[0]): void {
    this.markers.forEach((m) => m.remove());
    this.markers = markers.map((marker) =>
      new maplibregl.Marker({
        element: markerElement(marker, (m) => m.popup && this.showPopup({ position: m.position, text: m.popup })),
      })
        .setLngLat(marker.position)
        .addTo(this.map),
    );
  }

  showPopup(popup: Parameters<MapController["showPopup"]>[0]): void {
    this.popup?.remove();
    this.popup = null;
    if (!popup) return;
    this.popup = new maplibregl.Popup({ closeButton: true, maxWidth: "280px" })
      .setLngLat(popup.position)
      .setDOMContent(popupElement(popup.text))
      .addTo(this.map);
  }

  fitBounds(bounds: Parameters<MapController["fitBounds"]>[0]): void {
    this.map.fitBounds(bounds, { padding: 48, maxZoom: 17, duration: 0 });
  }

  fillMeshes(meshes: MeshFill[] | null): void {
    (this.map.getSource(MESH_SOURCE) as maplibregl.GeoJSONSource).setData(meshCollection(meshes ?? []));
    this.meshes = meshes ?? [];
    this.styleMeshes();
  }

  /** 倍率に合わせて、色だけ／印つきを切り替える（印は CSS で隠す） */
  private styleMeshes(): void {
    const near = this.map.getZoom() >= (labelZoom(this.meshes, WORLD_PX) ?? 0);
    if (near === this.near) return;
    this.near = near;
    this.container.dataset.meshLabels = near ? "on" : "off";
    const view = near ? MESH_VIEW.near : MESH_VIEW.far;
    this.map.setPaintProperty("mesh-fill", "fill-opacity", view.fillOpacity);
    this.map.setPaintProperty("mesh-line", "line-color", near ? MESH_VIEW.near.lineColor : ["get", "color"]);
    this.map.setPaintProperty("mesh-line", "line-width", view.lineWidth);
  }
}

export function MapLibreProvider({ onReady, ariaLabel, className, onMapClick }: MapProviderProps) {
  const ref = useRef<HTMLDivElement>(null);
  const onReadyRef = useRef(onReady);
  const onClickRef = useRef(onMapClick);
  useEffect(() => {
    onReadyRef.current = onReady;
    onClickRef.current = onMapClick;
  });

  useEffect(() => {
    const container = ref.current;
    if (!container) return;
    const map = new maplibregl.Map({
      container,
      style: gsiStyle(),
      center: [139.767, 35.681],
      zoom: 14,
      attributionControl: { compact: false },
      cooperativeGestures: false,
      locale: { "NavigationControl.ZoomIn": "地図を大きくする", "NavigationControl.ZoomOut": "地図を小さくする" },
    });
    map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");
    map.on("click", (e: maplibregl.MapMouseEvent) => onClickRef.current?.([e.lngLat.lng, e.lngLat.lat]));
    map.on("load", () => {
      container.dataset.mapReady = "true";
      onReadyRef.current(new MapLibreController(map, container));
    });
    return () => map.remove();
  }, []);

  return (
    <div
      ref={ref}
      className={className ?? "map"}
      role="region"
      aria-label={ariaLabel}
      data-map-kind="maplibre"
    />
  );
}
