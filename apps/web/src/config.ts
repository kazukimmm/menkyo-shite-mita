// 画面の設定。import.meta.env はここでだけ読む（ほかのファイルは appConfig を使う）。
// VITE_ で始まる値と CONTACT はブラウザに渡るので、秘密の値を入れない。

export interface AppConfig {
  /** API の URL。null ならデモモード（data/fixtures/demo の結果だけで動く） */
  apiBaseUrl: string | null;
  /** 地図の希望：google = Google Maps（鍵があるとき） / maplibre = 地理院地図。失敗したら maplibre に戻る */
  mapMode: "google" | "maplibre";
  googleMapsApiKey: string | null;
  googleMapId: string | null;
  /** 自治体向け地図のメッシュ（GeoJSON）の URL。null なら架空町の見本（SAMPLE） */
  meshGeojsonUrl: string | null;
  /** 問い合わせ先（CONTACT）。null なら何も出さない */
  contact: Contact | null;
}

export interface Contact {
  text: string;
  href: string;
}

export interface ConfigResult {
  config: AppConfig;
  /** 空欄（未設定）の項目と、その結果どう動いているか */
  unset: { name: string; note: string }[];
}

type Env = Record<string, string | boolean | undefined>;

function value(env: Env, name: string): string | null {
  const raw = env[name];
  if (typeof raw !== "string") return null;
  const trimmed = raw.trim();
  return trimmed === "" ? null : trimmed;
}

/** メールアドレスか http(s) の URL だけを受け付ける（それ以外は未設定と同じ） */
export function readContact(raw: string | null): Contact | null {
  if (raw === null) return null;
  if (/^https?:\/\/[^\s]+$/.test(raw)) return { text: raw, href: raw };
  if (/^[^\s@:/?]+@[^\s@:/?]+\.[^\s@:/?]+$/.test(raw)) return { text: raw, href: `mailto:${raw}` };
  return null;
}

export function readConfig(env: Env): ConfigResult {
  const unset: ConfigResult["unset"] = [];

  const apiBaseUrl = value(env, "VITE_API_BASE_URL");
  if (!apiBaseUrl) {
    unset.push({ name: "VITE_API_BASE_URL", note: "デモモード（見本の結果だけで動作中）" });
  }

  const googleMapsApiKey = value(env, "VITE_GOOGLE_MAPS_API_KEY");
  if (!googleMapsApiKey) {
    unset.push({ name: "VITE_GOOGLE_MAPS_API_KEY", note: "地理院地図（MapLibre）で動作中" });
  }

  const googleMapId = value(env, "VITE_GOOGLE_MAP_ID");
  if (!googleMapId) {
    unset.push({ name: "VITE_GOOGLE_MAP_ID", note: "Google 地図は標準の配色" });
  }

  const meshGeojsonUrl = value(env, "VITE_MESH_GEOJSON_URL");
  if (!meshGeojsonUrl) {
    unset.push({ name: "VITE_MESH_GEOJSON_URL", note: "架空町の見本（SAMPLE）のメッシュで動作中" });
  }

  const contact = readContact(value(env, "CONTACT"));
  if (!contact) {
    unset.push({ name: "CONTACT", note: "問い合わせ先は出さない。出すならメールアドレスか URL を入れる" });
  }

  return {
    config: {
      apiBaseUrl: apiBaseUrl ? apiBaseUrl.replace(/\/+$/, "") : null,
      mapMode: googleMapsApiKey ? "google" : "maplibre",
      googleMapsApiKey,
      googleMapId,
      meshGeojsonUrl,
      contact,
    },
    unset,
  };
}

/** 起動時に「未設定：〇〇（…）」を出す */
export function logUnset(result: ConfigResult, log: (message: string) => void = console.info): void {
  for (const item of result.unset) {
    log(`未設定：${item.name}（${item.note}）`);
  }
}

const loaded = readConfig(import.meta.env);
export const appConfig: AppConfig = loaded.config;
export const configStatus: ConfigResult = loaded;
