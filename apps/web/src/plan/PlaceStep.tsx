// 「いつも行く病院は？」「いつも買い物に行く店は？」。家から近い順に並べ、押して選ぶ。分からなければ「おまかせ」のまま次へ。

import { useEffect, useState } from "react";

import type { PlacesResponse } from "../api/client";
import type { RehearsalApi } from "../api/port";
import { Icon } from "../art/Icon";
import { meters } from "../format";
import { CATEGORY_TEXT, WEEKDAY_TEXT, WEEKDAYS, type PlaceCategory } from "../reasons";
import type { Home, PlanItem } from "./plan";

type Found = PlacesResponse["places"][number];
type Hours = NonNullable<Found["open_windows"]>;

/** はじめに見せる数と、「もっと見る」で足す数 */
export const FIRST_PLACES = 6;
export const MORE_PLACES = 10;

export const PLACE_QUESTION: Record<PlaceCategory, string> = {
  hospital: "いつも行く病院は？",
  clinic: "いつも行く診療所は？",
  supermarket: "いつも買い物に行く店は？",
  pharmacy: "いつも行く薬局は？",
  city_office: "いつも行く役場は？",
  community_center: "いつも行く市民センターや公民館は？",
  senior_center: "いつも行く老人福祉センターは？",
  other: "いつも行く所は？",
};

/** 「病院」に通っていても、実は診療所（小さな医院）のことが多いので、どちらも並べる */
const SEARCH: Partial<Record<PlaceCategory, PlaceCategory[]>> = { hospital: ["hospital", "clinic"], clinic: ["clinic", "hospital"] };

export async function findPlaces(api: RehearsalApi, home: { lat: number; lon: number }, category: PlaceCategory): Promise<Found[]> {
  const lists = await Promise.all((SEARCH[category] ?? [category]).map((c) => api.places(home, c)));
  return lists.flat().sort((a, b) => a.distance_m - b.distance_m);
}

const clock = (t: string) => t.replace(/^0(\d)/, "$1");

/** 毎日同じ時間なら「9:00〜21:00」、休みの日があれば「月〜土 9:00〜16:00」。曜日で違うときや、時間が分からないときは出さない */
export function hoursText(hours: Hours | null): string | null {
  const open = WEEKDAYS.filter((d) => hours?.[d]?.length);
  const texts = new Set(open.map((d) => (hours?.[d] ?? []).map((x) => `${clock(x.start)}〜${clock(x.end)}`).join("・")));
  const [text] = texts;
  if (!text || texts.size !== 1) return null;
  if (open.length === WEEKDAYS.length) return text === "0:00〜24:00" ? "24時間" : text;
  const first = open[0];
  const last = open[open.length - 1];
  const inRow = first && last && WEEKDAYS.indexOf(last) - WEEKDAYS.indexOf(first) === open.length - 1;
  const days = inRow && open.length > 2 ? `${WEEKDAY_TEXT[first]}〜${WEEKDAY_TEXT[last]}` : open.map((d) => WEEKDAY_TEXT[d]).join("・");
  return `${days} ${text}`;
}

/** 近い順の一覧。家か種類を変えるときは key を変えて作り直す */
export function PlaceList({ api, home, category, picked, onPick }: { api: RehearsalApi; home: Home; category: PlaceCategory; picked: PlanItem["place"]; onPick: (p: PlanItem["place"]) => void }) {
  // null は読み込み中、"error" は読み込めなかった
  const [places, setPlaces] = useState<Found[] | "error" | null>(null);
  const [more, setMore] = useState(FIRST_PLACES);
  const { lat, lon } = home;
  useEffect(() => {
    let cancelled = false;
    findPlaces(api, { lat, lon }, category)
      .then((p) => !cancelled && setPlaces(p))
      .catch(() => !cancelled && setPlaces("error"));
    return () => {
      cancelled = true;
    };
  }, [api, lat, lon, category]);

  const list = Array.isArray(places) ? places : [];
  // 選んである所が下のほうにあるときは、そこまで見せる
  const count = Math.max(more, list.findIndex((p) => p.id === picked?.id) + 1);
  return (
    <>
      <ul className="place-list">
        <li>
          <button type="button" className="place-list__item" aria-pressed={picked === null} onClick={() => onPick(null)}>
            <span>おまかせ</span>
            <span className="place-list__far">近い3か所のうち、バスや列車で行きやすい所にします</span>
          </button>
        </li>
        {list.slice(0, count).map((p) => {
          const hours = hoursText(p.open_windows);
          return (
            <li key={p.id}>
              <button type="button" className="place-list__item" aria-pressed={picked?.id === p.id} onClick={() => onPick({ id: p.id, name: p.name })}>
                <span>{p.name}</span>
                <span className="place-list__far">
                  家から約{meters(p.distance_m)}
                  {p.category !== category && `・${CATEGORY_TEXT[p.category]}`}
                  {hours && `・${hours}`}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {places === null && <p role="status">近くの{CATEGORY_TEXT[category]}を探しています…</p>}
      {(places === "error" || (places !== null && list.length === 0)) && <p role="status">いまは選べる所がありません。「おまかせ」で計算します。</p>}
      {list.length > count && (
        <button type="button" className="button button--quiet place-more" onClick={() => setMore(count + MORE_PLACES)}>
          <Icon name="plus" size={24} /> もっと見る（あと{list.length - count}か所）
        </button>
      )}
      {list.length > 0 && <p className="hint">「家から」は、まっすぐ測った長さです。</p>}
    </>
  );
}
