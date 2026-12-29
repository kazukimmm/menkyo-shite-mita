import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { chooseMapKind, MapKindProvider } from "./mapKind";
import { MapView } from "./MapView";

// 本物の地図（WebGL・Google の読み込み）は使わず、どちらが選ばれたかだけを見る
const googleFailure: { trigger: ((reason: string) => void) | null } = { trigger: null };

vi.mock("./MapLibreProvider", () => ({
  MapLibreProvider: ({ ariaLabel }: { ariaLabel: string }) => (
    <div role="region" aria-label={ariaLabel} data-map-kind="maplibre" />
  ),
}));
vi.mock("./GoogleMapProvider", () => ({
  GoogleMapProvider: ({ ariaLabel, apiKey, onFailure }: { ariaLabel: string; apiKey: string; onFailure: (r: string) => void }) => {
    googleFailure.trigger = onFailure;
    return <div role="region" aria-label={ariaLabel} data-map-kind="google" data-key-set={apiKey ? "yes" : "no"} />;
  },
}));

afterEach(cleanup);

describe("chooseMapKind", () => {
  it("鍵が空なら地理院地図（MapLibre）", () => {
    expect(chooseMapKind({ apiKey: null, failure: null })).toBe("maplibre");
    expect(chooseMapKind({ apiKey: "", failure: null })).toBe("maplibre");
  });

  it("鍵を入れると Google 地図", () => {
    expect(chooseMapKind({ apiKey: "test-key-not-real", failure: null })).toBe("google");
  });

  it("読み込みの失敗・認証エラーがあれば、鍵があっても地理院地図", () => {
    expect(chooseMapKind({ apiKey: "test-key-not-real", failure: "認証エラー" })).toBe("maplibre");
  });
});

function twoMaps(apiKey: string | null) {
  return render(
    <MapKindProvider apiKey={apiKey} mapId={null}>
      <MapView ariaLabel="地図1" />
      <MapView ariaLabel="地図2" />
    </MapKindProvider>,
  );
}

const kinds = () => screen.getAllByRole("region").map((e) => e.getAttribute("data-map-kind"));

describe("MapView の切り替え", () => {
  it("鍵が空なら、すべての地図が地理院地図", () => {
    twoMaps(null);
    expect(kinds()).toEqual(["maplibre", "maplibre"]);
  });

  it("鍵を入れると、すべての地図が Google 地図に切り替わる", async () => {
    twoMaps("test-key-not-real");
    expect(await screen.findAllByLabelText(/地図[12]/)).toHaveLength(2);
    await vi.waitFor(() => expect(kinds()).toEqual(["google", "google"]));
  });

  it("1つでも読み込みに失敗したら、すべて地理院地図に戻す（種類を混ぜない）", async () => {
    twoMaps("test-key-not-real");
    await vi.waitFor(() => expect(kinds()).toEqual(["google", "google"]));
    act(() => googleFailure.trigger?.("Google 地図の鍵が使えませんでした（認証エラー）"));
    expect(kinds()).toEqual(["maplibre", "maplibre"]);
    expect(screen.getAllByRole("status")[0]?.textContent).toContain("地理院地図で表示しています");
  });
});
