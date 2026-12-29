// 画面の切り替え（URL の # で決める。入力は # 以降に入れるのでサーバーに送られない）。

import { useEffect, useState } from "react";

import { decodeShare, encodeShare, type SharedInput } from "./share";

export type Route =
  | { page: "top" }
  | { page: "input"; input?: SharedInput }
  | { page: "demo"; homeId: string }
  | { page: "shared"; input: SharedInput }
  | { page: "area" }
  | { page: "about" }
  | { page: "invalid" };

export function parseRoute(hash: string): Route {
  if (hash === "" || hash === "#" || hash === "#/") return { page: "top" };
  if (hash === "#/input") return { page: "input" };
  if (hash === "#/area") return { page: "area" };
  if (hash === "#/about") return { page: "about" };
  const demo = /^#\/demo\/([\w-]+)$/.exec(hash);
  if (demo?.[1]) return { page: "demo", homeId: demo[1] };
  if (hash.startsWith("#/edit/")) {
    const input = decodeShare(hash.replace("#/edit/", "#/r/"));
    return input ? { page: "input", input } : { page: "invalid" };
  }
  if (hash.startsWith("#/r/")) {
    const input = decodeShare(hash);
    return input ? { page: "shared", input } : { page: "invalid" };
  }
  return { page: "invalid" };
}

export function useRoute(): Route {
  const [hash, setHash] = useState(() => window.location.hash);
  useEffect(() => {
    const on = () => {
      setHash(window.location.hash);
      window.scrollTo({ top: 0 });
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return parseRoute(hash);
}

/** いまの入力を入れたまま、入力の画面を開くリンク */
export const editHash = (input: SharedInput) => encodeShare(input).replace("#/r/", "#/edit/");

export function go(hash: string): void {
  window.location.hash = hash;
}
