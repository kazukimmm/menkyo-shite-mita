import { useEffect, useState } from "react";

import type { DemoLink, RehearsalApi } from "../api/port";
import { Icon, type IconName } from "../art/Icon";
import { Scene } from "../art/Scene";

const HOW: { icon: IconName; title: string; text: string }[] = [
  { icon: "home", title: "家と、いつも行く所を選ぶ", text: "文字は打ちません。押すだけです" },
  { icon: "bus", title: "1週間くらしてみる", text: "時刻表のとおりに、バスや列車で出かけてみる" },
  { icon: "yen", title: "結果が出る", text: "行ける用事・移動のお金・返す前にやること" },
];

export function TopPage({ api }: { api: RehearsalApi }) {
  const demoMode = api.mode === "demo";
  // 一覧が取れなくても、住所を入れて試すことはできるので、見本の欄を出さないだけにする
  const [demos, setDemos] = useState<DemoLink[]>([]);
  useEffect(() => {
    let cancelled = false;
    api
      .demos()
      .then((d) => !cancelled && setDemos(d))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [api]);
  return (
    <div className="top">
      <section className="hero" aria-labelledby="hero-title">
        <Scene kind="bus" sign="おでかけ" minute={10 * 60} label="町を走るバスの絵" />
        <h2 id="hero-title">
          免許返納してみた
          <small>車のない1週間 シミュレーション</small>
        </h2>
        <p className="hero__lead">もし、免許を返したら？ 返す前に、1週間くらしてみよう。</p>
        <a className="button button--primary button--big" href="#/input">
          はじめる
        </a>
        <p className="hint">押すだけ。文字を打つことも、登録もいりません</p>
        {demoMode && <p className="hint">いまはデモモードのため、見本の住所だけを計算できます。</p>}
      </section>

      <section aria-labelledby="how-title">
        <h2 id="how-title">やること</h2>
        <ol className="how">
          {HOW.map((h) => (
            <li key={h.title}>
              <Icon name={h.icon} size={48} />
              <span>
                <strong>{h.title}</strong>
                <span>{h.text}</span>
              </span>
            </li>
          ))}
        </ol>
      </section>

      {demos.length > 0 && (
        <details className="top__demos">
          <summary>見本の結果をすぐ見る</summary>
          <ul className="demo-buttons">
            {demos.map((item) => (
              <li key={item.home_id}>
                <a className="demo-button" href={`#/demo/${item.home_id}`}>
                  <Icon name="home" size={40} />
                  <span className="demo-button__label">{item.label}</span>
                  {item.address && <span className="demo-button__address">{item.address}</span>}
                </a>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
