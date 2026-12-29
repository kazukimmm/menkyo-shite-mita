// 地図の印（HTML）。どちらの地図でも同じ見た目にする。押せる印は <button>（キーボードで操作できる）。

import type { MapMarker } from "./types";

export function markerElement(marker: MapMarker, onSelect?: (marker: MapMarker) => void): HTMLElement {
  const interactive = Boolean(marker.popup && onSelect);
  const el = document.createElement(interactive ? "button" : "div");
  el.className = `map-marker map-marker--${marker.kind}`;
  el.textContent = marker.text;
  el.setAttribute("aria-label", marker.label);
  el.title = marker.label;
  el.dataset.markerId = marker.id;
  if (interactive && onSelect) {
    (el as HTMLButtonElement).type = "button";
    el.addEventListener("click", (event) => {
      event.stopPropagation();
      onSelect(marker);
    });
  }
  return el;
}

/** 吹き出しの中身（文字だけ。HTML として解釈しない） */
export function popupElement(text: string): HTMLElement {
  const el = document.createElement("div");
  el.className = "map-popup";
  el.setAttribute("role", "status");
  el.textContent = text;
  return el;
}
