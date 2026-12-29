import { describe, expect, it, vi } from "vitest";

import { logUnset, readConfig, readContact } from "./config";

describe("readConfig", () => {
  it("空の環境でも動き、デモモードと地理院地図を使う", () => {
    const { config, unset } = readConfig({});
    expect(config.apiBaseUrl).toBeNull();
    expect(config.mapMode).toBe("maplibre");
    expect(config.meshGeojsonUrl).toBeNull();
    expect(unset.map((u) => u.name)).toEqual([
      "VITE_API_BASE_URL",
      "VITE_GOOGLE_MAPS_API_KEY",
      "VITE_GOOGLE_MAP_ID",
      "VITE_MESH_GEOJSON_URL",
      "CONTACT",
    ]);
    expect(config.contact).toBeNull();
  });

  it("空白だけの値は未設定として扱う", () => {
    const { config } = readConfig({ VITE_GOOGLE_MAPS_API_KEY: "  ", VITE_API_BASE_URL: " " });
    expect(config.mapMode).toBe("maplibre");
    expect(config.apiBaseUrl).toBeNull();
  });

  it("鍵があれば Google 地図を選び、URL の末尾の / を取る", () => {
    const { config, unset } = readConfig({
      VITE_API_BASE_URL: "https://api.example.jp/",
      VITE_GOOGLE_MAPS_API_KEY: "key",
      VITE_GOOGLE_MAP_ID: "map",
      VITE_MESH_GEOJSON_URL: "https://data.example.jp/mesh.geojson",
      CONTACT: "https://example.com/contact",
    });
    expect(config.apiBaseUrl).toBe("https://api.example.jp");
    expect(config.mapMode).toBe("google");
    expect(config.meshGeojsonUrl).toBe("https://data.example.jp/mesh.geojson");
    expect(unset).toEqual([]);
  });
});

describe("readContact", () => {
  it("メールアドレスと http(s) の URL だけをリンクにする", () => {
    expect(readContact("a@example.com")).toEqual({ text: "a@example.com", href: "mailto:a@example.com" });
    expect(readContact("https://example.com/c")?.href).toBe("https://example.com/c");
    expect(readContact("javascript:alert(1)")).toBeNull();
    expect(readContact("電話してください")).toBeNull();
    expect(readContact(null)).toBeNull();
  });
});

describe("logUnset", () => {
  it("未設定：〇〇（…）の形で出す", () => {
    const log = vi.fn();
    logUnset(readConfig({}), log);
    expect(log).toHaveBeenCalledWith("未設定：VITE_GOOGLE_MAPS_API_KEY（地理院地図（MapLibre）で動作中）");
  });
});
