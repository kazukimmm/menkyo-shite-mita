// 家を選ぶ：市や町を1つ押し、出てきた場所を1つ押すだけ。文字は打たない。

import { useState } from "react";

import type { DemoLink } from "../api/port";
import { Icon } from "../art/Icon";

/** ふりがな付きの名前（読みが分からなければ名前だけ） */
export function Ruby({ text, reading }: { text: string; reading: string }) {
  if (!reading) return <>{text}</>;
  return (
    <ruby>
      {text}
      {/* 読み上げが二重にならないように */}
      <rt aria-hidden="true">{reading}</rt>
    </ruby>
  );
}

/** 「高知駅前（高知市）」→「高知駅前」。市町村は先に選んでいるので、くり返さない */
export const shortLabel = (label: string) => label.replace(/（[^（）]*）$/, "");

export function HomeList({ homes, picked, onPick }: { homes: DemoLink[]; picked: string | null; onPick: (home: DemoLink) => void }) {
  const towns = homes.filter((h, i) => homes.findIndex((x) => x.municipality === h.municipality) === i);
  const only = towns.length === 1 ? towns[0]!.municipality : null;
  const [town, setTown] = useState<string | null>(only ?? homes.find((h) => h.label === picked)?.municipality ?? null);
  const shown = town === null ? null : towns.find((t) => t.municipality === town);
  return (
    <>
      <p className="trial-note" role="note">
        今回はお試し版（デモ）のため、<strong>選べるのは下に出る場所だけ</strong>です。家にいちばん近い所を押してください。
      </p>
      {!shown && (
        <>
          <h3>市や町を押してください</h3>
          <ul className="home-list">
            {towns.map((t) => (
              <li key={t.municipality}>
                <button type="button" className="home-list__item home-list__item--town" onClick={() => setTown(t.municipality)}>
                  <Ruby text={t.municipality} reading={t.municipality_reading} />
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {shown && (
        <>
          <h3>
            <Ruby text={shown.municipality} reading={shown.municipality_reading} />の、どこの近くですか？
          </h3>
          <ul className="home-list">
            {homes
              .filter((h) => h.municipality === town)
              .map((h) => (
                <li key={h.home_id}>
                  <button type="button" className="home-list__item" aria-pressed={h.label === picked} onClick={() => onPick(h)}>
                    <span>
                      <Ruby text={shortLabel(h.label)} reading={h.reading} />
                    </span>
                    {h.label === picked && <Icon name="home" size={36} />}
                  </button>
                </li>
              ))}
          </ul>
          {!only && (
            <button type="button" className="button button--quiet" onClick={() => setTown(null)}>
              ほかの市や町にする
            </button>
          )}
        </>
      )}
    </>
  );
}
