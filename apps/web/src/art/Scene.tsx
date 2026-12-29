// 体験の舞台。していること（歩く・待つ・乗る・用事・家）に合わせて、町の絵と動きを変える。
// 動きは飾りなので、端末の「視差効果を減らす」設定のときは止める（app.css）。

import type { ReactNode } from "react";

import { CATEGORY_TEXT, type PlaceCategory } from "../reasons";

export type SceneKind = "home" | "walk" | "bus" | "train" | "taxi" | "family" | "wait" | "errand" | "worry";

const INK = "#2b2622";
const MOVING: SceneKind[] = ["walk", "bus", "train", "taxi", "family"];

/** 時刻で空の色を変える */
export function skyOf(minute: number): "morning" | "day" | "evening" {
  if (minute < 8 * 60) return "morning";
  return minute < 16 * 60 ? "day" : "evening";
}
const SKY = {
  morning: ["#ffe3c2", "#fff6e6"],
  day: ["#a9dcf5", "#eef9ff"],
  evening: ["#f8b98a", "#fdeccf"],
} as const;

function Person({ x, y = 0, walking = false }: { x: number; y?: number; walking?: boolean }) {
  return (
    <g transform={`translate(${x} ${y})`} className={walking ? "scene__bob" : undefined}>
      <g stroke={INK} strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
        <path className={walking ? "scene__leg scene__leg--a" : undefined} d="M-4 138l-3 22h-5" fill="none" strokeWidth="6" />
        <path className={walking ? "scene__leg scene__leg--b" : undefined} d="M5 138l2 22h6" fill="none" strokeWidth="6" />
        <path d="M-12 142c-1-20 2-34 12-34s14 14 13 34z" fill="#2f8f6b" />
        <path d="M6 116l13 14" fill="none" strokeWidth="5" />
        <path d="M20 128v32" fill="none" stroke="#8a5a34" strokeWidth="4" />
        <circle cx="1" cy="96" r="13" fill="#f3c9a5" />
        <path d="M-13 94c-2-16 26-20 28-3-8 1-14-1-18-5-2 5-6 7-10 8z" fill="#e8e4df" />
        <circle cx="8" cy="97" r="1.5" fill={INK} stroke="none" />
        <path d="M5 103c2 2 4 2 6 0" fill="none" strokeWidth="2" />
      </g>
    </g>
  );
}

function Wheel({ x }: { x: number }) {
  return (
    <g transform={`translate(${x} 160)`}>
      <g className="scene__wheel">
        <circle r="11" fill="#3a3a3a" stroke={INK} strokeWidth="2.5" />
        <path d="M-6 0H6M0-6V6" stroke="#d9d9d9" strokeWidth="2.5" />
      </g>
    </g>
  );
}

function Head({ x, y }: { x: number; y: number }) {
  return (
    <g stroke={INK} strokeWidth="2">
      <circle cx={x} cy={y} r="8" fill="#f3c9a5" />
      <path d={`M${x - 8} ${y - 1}c-1-11 16-13 17-2-5 0-8-1-11-3-1 3-3 4-6 5z`} fill="#e8e4df" />
    </g>
  );
}

function Transit({ train, sign }: { train: boolean; sign: string }) {
  return (
    <g>
      {train && <path d="M180 76V60M150 60h60" stroke={INK} strokeWidth="3" />}
      <rect x="82" y="76" width="196" height="80" rx="12" fill={train ? "#c9583f" : "#2f8f6b"} stroke={INK} strokeWidth="3" />
      <rect x="82" y="128" width="196" height="10" fill="#fff6dc" />
      {[96, 134, 172].map((x) => (
        <rect key={x} x={x} y="96" width="32" height="26" rx="3" fill="#dff3fb" stroke={INK} strokeWidth="2.5" />
      ))}
      <path d="M216 96h22v58h-22zM248 96h28v26h-28z" fill="#dff3fb" stroke={INK} strokeWidth="2.5" />
      <Head x={150} y={112} />
      <rect x="96" y="79" width="150" height="15" rx="3" fill={INK} />
      {/* 目に見えないほど傾けると、文字も端数の位置に描かれ、バスと一緒になめらかに動く */}
      <text x="171" y="91" transform="rotate(0.1 171 91)" textRendering="geometricPrecision" textAnchor="middle" fontSize="12" fontWeight="700" fill="#ffd76a">
        {sign.length > 11 ? `${sign.slice(0, 10)}…` : sign}
      </text>
      <Wheel x={118} />
      <Wheel x={242} />
    </g>
  );
}

function Car({ taxi }: { taxi: boolean }) {
  return (
    <g stroke={INK} strokeWidth="3" strokeLinejoin="round">
      {taxi && <rect x="168" y="88" width="30" height="12" rx="3" fill="#fff" />}
      <path d="M104 156v-24l24-5 20-27h62l24 27 24 7v22z" fill={taxi ? "#f7c948" : "#5bb0de"} />
      <path d="M138 126l15-19h22v19zM182 126v-19h24l16 19z" fill="#dff3fb" />
      <g strokeWidth="2">
        <Head x={162} y={119} />
      </g>
      <Wheel x={136} />
      <Wheel x={226} />
    </g>
  );
}

function House({ x }: { x: number }) {
  return (
    <g transform={`translate(${x} 0)`} stroke={INK} strokeWidth="3" strokeLinejoin="round">
      <path d="M10 100h92v60H10z" fill="#fff8ea" />
      <path d="M0 104 56 62l56 42z" fill="#d9704a" />
      <path d="M66 160v-38h22v38z" fill="#b57b4a" />
      <path d="M22 116h28v22H22zM36 116v22" fill="#ffe9a8" />
    </g>
  );
}

function Building({ category }: { category: PlaceCategory }) {
  const color = { hospital: "#ffffff", clinic: "#eaf6fb", supermarket: "#ffe9a8", pharmacy: "#fbe0d2", city_office: "#e3efe2", community_center: "#dcebf4", senior_center: "#eef3d8", other: "#f3ece0" }[category];
  // 看板に入る長さにする（長い名前は、はじめの1つだけ・字を小さく）
  const sign = CATEGORY_TEXT[category].split("・")[0] ?? "";
  return (
    <g stroke={INK} strokeWidth="3" strokeLinejoin="round">
      <path d="M150 62h150v98H150z" fill={color} />
      <path d="M170 44h110v26H170z" fill={INK} />
      <text x="225" y="63" textAnchor="middle" fontSize={Math.min(17, 104 / sign.length)} fontWeight="700" fill="#fff" stroke="none">
        {sign}
      </text>
      <path d="M164 84h30v24h-30zM256 84h30v24h-30z" fill="#bfe0f5" />
      <path d="M208 160v-44h34v44zM225 116v44" fill="#dff3fb" />
    </g>
  );
}

function BusStop({ worry }: { worry: boolean }) {
  return (
    <g stroke={INK} strokeWidth="3" strokeLinejoin="round">
      <path d="M222 160V78" strokeWidth="5" />
      <circle cx="222" cy="70" r="19" fill="#ef8354" />
      <text x="222" y="75" textAnchor="middle" fontSize="13" fontWeight="700" fill="#fff" stroke="none">
        バス
      </text>
      <path d="M206 98h32v32h-32z" fill="#fff" />
      <path d="M211 107h22M211 114h22M211 121h14" strokeWidth="2" />
      <path d="M96 146h54M102 146v14M144 146v14" strokeWidth="5" />
      {worry && (
        <g className="scene__pop">
          <path d="M112 34h50a8 8 0 0 1 8 8v28a8 8 0 0 1-8 8h-12l2 12-16-12h-24a8 8 0 0 1-8-8V42a8 8 0 0 1 8-8z" fill="#fff" />
          <text x="137" y="68" textAnchor="middle" fontSize="34" fontWeight="700" fill="#b3261e" stroke="none">
            ？
          </text>
        </g>
      )}
    </g>
  );
}

function Trees({ offset }: { offset: number }) {
  return (
    <g transform={`translate(${offset} 0)`} stroke={INK} strokeWidth="2.5">
      {[30, 150, 262].map((x, i) => (
        <g key={x} transform={`translate(${x} ${i % 2 === 0 ? 0 : 5})`}>
          <path d="M0 146v-20" strokeWidth="5" stroke="#8a5a34" />
          <ellipse cx="0" cy="112" rx={i === 1 ? 14 : 18} ry="21" fill={i === 1 ? "#8fbf6a" : "#6fae74"} />
        </g>
      ))}
    </g>
  );
}

export function Scene({
  kind,
  minute,
  label,
  sign = "",
  category = "other",
}: {
  kind: SceneKind;
  /** その日の 0 時からの分（空の色） */
  minute: number;
  /** 絵の説明（読み上げ用） */
  label: string;
  /** バスの行き先に出す路線名 */
  sign?: string;
  category?: PlaceCategory;
}) {
  const sky = SKY[skyOf(minute)];
  const moving = MOVING.includes(kind);
  let actor: ReactNode;
  if (kind === "bus" || kind === "train") actor = <Transit train={kind === "train"} sign={sign} />;
  else if (kind === "taxi" || kind === "family") actor = <Car taxi={kind === "taxi"} />;
  else if (kind === "walk") actor = <Person x={180} walking />;
  else if (kind === "wait" || kind === "worry") {
    actor = (
      <>
        <BusStop worry={kind === "worry"} />
        <Person x={176} />
      </>
    );
  } else if (kind === "errand") {
    actor = (
      <>
        <Building category={category} />
        <Person x={112} />
      </>
    );
  } else {
    actor = (
      <>
        <House x={70} />
        <Person x={226} />
      </>
    );
  }
  const box = kind === "worry" ? "0 26 360 146" : "0 0 360 190";
  // 乗り物は、背景と別の1枚の絵にして、絵ごと上下に動かす。
  // 絵の中の文字だけを動かすと、文字は1ドット単位でしか動けず、看板の中でちらつく
  const shaking = kind === "bus" || kind === "train" || kind === "taxi" || kind === "family";
  return (
    <span className={`scene${moving ? " scene--moving" : ""}${kind === "worry" ? " scene--worry" : ""}`} {...(label ? { role: "img", "aria-label": label } : { "aria-hidden": true })}>
      <svg viewBox={box} preserveAspectRatio="xMidYMax slice">
        <rect width="360" height="190" fill={sky[1]} />
        <rect width="360" height="90" fill={sky[0]} opacity="0.75" />
        <circle cx="312" cy="34" r="17" fill="#ffd76a" />
        <path d="M0 122c50-42 96-42 140-12s86-34 128-26 62 26 92 38v68H0z" fill="#cfe3b4" />
        <g className="scene__trees">
          <Trees offset={0} />
          <Trees offset={360} />
        </g>
        <rect y="146" width="360" height="44" fill="#d8cfc0" />
        <rect y="160" width="360" height="30" fill="#8d8a86" />
        <path className="scene__line" d="M-60 177H420" stroke="#fff" strokeWidth="4" strokeDasharray="30 30" />
      </svg>
      <svg className={shaking ? "scene__shake" : undefined} viewBox={box} preserveAspectRatio="xMidYMax slice">
        {actor}
      </svg>
    </span>
  );
}
