// 地図の差し替え口（MapProvider）。画面はここに書いた操作だけを使う。
// 実装は MapLibreProvider（地理院地図）と GoogleMapProvider（Google Maps）の2つ。

/** [経度, 緯度] */
export type LonLat = [number, number];
/** [西, 南, 東, 北] */
export type Bounds = [number, number, number, number];

export type LineKind = "walk" | "steep" | "transit" | "taxi";

/** 地図に描く線1本。1つの区間（leg）が、徒歩の普通の部分と急坂の部分のように何本かに分かれることがある */
export interface RouteLine {
  /** 線の ID（同じ区間でも部分ごとに違う） */
  id: string;
  /** もとの区間の ID（光らせるときに使う） */
  legId: string;
  kind: LineKind;
  coordinates: LonLat[];
  color: string;
  width: number;
  dashed: boolean;
}

export type MarkerKind = "home" | "place" | "blocked" | "wait" | "route" | "tracer" | "mesh";

export interface MapMarker {
  id: string;
  position: LonLat;
  kind: MarkerKind;
  /** 印に書く文字（例「12分待ち」「1番」「×」） */
  text: string;
  /** 読み上げ用の説明 */
  label: string;
  /** 押したときに出す吹き出しの文 */
  popup?: string;
}

export interface MapPopup {
  position: LonLat;
  text: string;
}

export type MeshStatus = "GREEN" | "YELLOW" | "RED";

export interface MeshFill {
  id: string;
  rings: LonLat[][];
  status: MeshStatus;
  label: string;
}

/** 地図の操作。どちらの地図でも同じように動く */
export interface MapController {
  /** 経路の区間を描く（前に描いたものは消す） */
  drawRoute(lines: RouteLine[]): void;
  /** 区間を光らせる（null で元に戻す） */
  highlightLegs(legIds: string[] | null): void;
  /** 印を置く（前に置いたものは消す） */
  setMarkers(markers: MapMarker[]): void;
  /** 吹き出しを出す（null で閉じる） */
  showPopup(popup: MapPopup | null): void;
  /** 範囲に合わせる */
  fitBounds(bounds: Bounds): void;
  /** メッシュを塗る（null で消す） */
  fillMeshes(meshes: MeshFill[] | null): void;
}

export type MapKind = "google" | "maplibre";

export interface MapProviderProps {
  /** 地図の準備ができたら操作を渡す */
  onReady: (controller: MapController) => void;
  /** 読み上げ用の地図の説明 */
  ariaLabel: string;
  /** 光らせている区間（テストと支援技術のため、地図の外枠の data 属性にも書く） */
  className?: string;
  /** 地図を押したとき（住所を地図で選ぶ画面だけで使う） */
  onMapClick?: (position: LonLat) => void;
}
