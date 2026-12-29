// 入力：1画面に1つだけ聞く。家 → 1週間の予定 → いつも行く所（予定に入れた種類ごと） → 歩ける距離 → 年齢 → 家族の手伝い。
// 入れたものはサーバーに保存せず、URL の # 以降に入れて次の画面へ進む。

import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from "react";

import type { GeocodeResponse, RehearsalRequest } from "../api/client";
import type { DemoLink, RehearsalApi } from "../api/port";
import { Icon } from "../art/Icon";
import { MapView } from "../map/MapView";
import type { LonLat, MapMarker } from "../map/types";
import {
  buildRequest,
  DEFAULT_PROFILE,
  ERRAND_CATEGORIES,
  fromErrand,
  MAX_ITEMS,
  profileOf,
  detailText,
  TEMPLATE,
  WALK_CHOICES,
  walkMinutes,
  type Home,
  type PlanItem,
  type Profile,
} from "../plan/plan";
import { HomeList } from "../plan/HomeList";
import { newItem, PlanSheet } from "../plan/PlanSheet";
import { PLACE_QUESTION, PlaceList } from "../plan/PlaceStep";
import { CATEGORY_TEXT, WEEKDAY_TEXT, WEEKDAYS, type Weekday } from "../reasons";
import { go } from "../router";
import { encodeShare, type SharedInput } from "../share";

type Candidate = GeocodeResponse["candidates"][number];
type AgeGroup = RehearsalRequest["age_group"];

const AGE_GROUPS: { value: AgeGroup; label: string }[] = [
  { value: "under_65", label: "65歳未満" },
  { value: "65_74", label: "65〜74歳" },
  { value: "75_84", label: "75〜84歳" },
  { value: "85_plus", label: "85歳以上" },
];
type Step = "home" | "plan" | "place" | "walk" | "age" | "family";
const STEPS: { id: Step; name: string; question: string }[] = [
  { id: "home", name: "家", question: "おうちは、どこですか？" },
  { id: "plan", name: "予定", question: "1週間の予定は？" },
  { id: "place", name: "行き先", question: "いつも行く所は？" },
  { id: "walk", name: "歩く", question: "どのくらい歩けますか？" },
  { id: "age", name: "年齢", question: "何歳ですか？" },
  { id: "family", name: "手伝い", question: "家族が車で送れる日は？" },
];
const HERE_LABEL = "いまいる場所";
const MAP_LABEL = "地図で選んだ場所";

function BigChoice({ name, checked, type = "radio", onChange, children }: { name: string; checked: boolean; type?: "radio" | "checkbox"; onChange: () => void; children: ReactNode }) {
  return (
    <label className={`big-choice${checked ? " big-choice--on" : ""}`}>
      <input type={type} name={name} checked={checked} onChange={onChange} />
      <span>{children}</span>
    </label>
  );
}

/** 選べる家の一覧が無いとき（手元の開発など）だけ、住所や地図から選ぶ */
function AddressStep({ api, home, setHome }: { api: RehearsalApi; home: Home | null; setHome: (h: Home) => void }) {
  const [query, setQuery] = useState("");
  const [candidates, setCandidates] = useState<Candidate[] | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  const [showMap, setShowMap] = useState(false);
  const [region, setRegion] = useState<string | null>(null);
  useEffect(() => {
    let cancelled = false;
    api
      .region()
      .then((r) => !cancelled && setRegion(r.name))
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [api]);

  const search = async (event: FormEvent) => {
    event.preventDefault();
    if (query.trim() === "") return setMessage("住所を入れてください。");
    setMessage(null);
    setSearching(true);
    try {
      setCandidates((await api.geocode(query)).candidates);
    } catch {
      setMessage("住所を探せませんでした。もう一度お試しください。");
    } finally {
      setSearching(false);
    }
  };
  const pick = (h: Home) => {
    setHome(h);
    setCandidates(null);
    setMessage(null);
  };
  /** いまいる場所・地図で選んだ場所は、遠くの地域のこともある。最後の計算で断られる前に、ここで伝える */
  const pickPoint = async (h: Home) => {
    if (api.mode === "api") {
      setMessage("この場所で使えるか、確かめています…");
      // 確かめられなかったときは止めない（計算するときにもう一度確かめる）
      const near = await api.places(h).catch(() => null);
      if (near?.length === 0) {
        return setMessage(`この場所の近くは、まだ使えません。${region ? `${region}の` : ""}住所を入れてください。`);
      }
    }
    pick(h);
  };
  const locate = () => {
    setMessage("場所を調べています…");
    navigator.geolocation.getCurrentPosition(
      (p) => void pickPoint({ lat: p.coords.latitude, lon: p.coords.longitude, label: HERE_LABEL }),
      () => setMessage("いまいる場所が分かりませんでした。住所を入れるか、地図で選んでください。"),
      { timeout: 10_000 },
    );
  };
  const markers = useMemo<MapMarker[]>(
    () => (home ? [{ id: "home", position: [home.lon, home.lat], kind: "home", text: "家", label: "家の場所" }] : []),
    [home],
  );
  const bounds = useMemo(
    () => (home ? ([home.lon - 0.004, home.lat - 0.003, home.lon + 0.004, home.lat + 0.003] as const) : null),
    [home],
  );

  return (
    <>
      <form onSubmit={search} className="address-form">
        <label htmlFor="address">住所{region && <span className="hint">（いま使えるのは {region} だけです）</span>}</label>
        <div className="search">
          <input id="address" value={query} onChange={(e) => setQuery(e.target.value)} autoComplete="street-address" enterKeyHint="search" placeholder="市町村名から入れる" />
          <button type="submit" className="button button--primary" disabled={searching}>
            {searching ? "探し中" : "探す"}
          </button>
        </div>
      </form>
      {message && (
        <p role="status" className="picked">
          {message}
        </p>
      )}
      {candidates && candidates.length === 0 && <p role="status">見つかりませんでした。番地をぬいて、町の名前までで探してみてください。</p>}
      {candidates && candidates.length > 0 && (
        <>
          <p>どれですか？</p>
          <ul className="place-list">
            {candidates.map((c) => (
              <li key={`${c.label}-${c.lat}-${c.lon}`}>
                <button type="button" className="place-list__item" onClick={() => pick({ lat: c.lat, lon: c.lon, label: c.label })}>
                  <span>
                    {c.label}
                    {c.is_sample && "（見本）"}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </>
      )}
      {home && !candidates && (
        <p role="status" className="picked">
          <Icon name="home" size={36} />
          <span>家：{home.label}</span>
        </p>
      )}
      <div className="other-ways">
        {"geolocation" in navigator && (
          <button type="button" className="button button--quiet" onClick={locate}>
            <Icon name="pin" size={24} /> いまいる場所
          </button>
        )}
        <button type="button" className="button button--quiet" aria-expanded={showMap} onClick={() => setShowMap(!showMap)}>
          <Icon name="map" size={24} /> 地図で選ぶ
        </button>
      </div>
      {showMap && (
        <>
          <p className="hint">地図を動かして、家のある所を押してください。</p>
          <MapView
            ariaLabel="家の場所を選ぶ地図（押すとその場所を家にします）"
            markers={markers}
            bounds={bounds ? [...bounds] : null}
            onMapClick={(p: LonLat) => void pickPoint({ lon: p[0], lat: p[1], label: MAP_LABEL })}
            className="map map--input"
          />
        </>
      )}
    </>
  );
}

/** 「火曜に病院」「週2回 買い物」 */
const summaryText = (i: PlanItem) =>
  `${i.weekdays.length ? `${i.weekdays.map((d) => WEEKDAY_TEXT[d]).join("・")}曜に` : `週${i.timesPerWeek}回 `}${CATEGORY_TEXT[i.category]}`;

function ItemButton({ item, onClick }: { item: PlanItem; onClick: () => void }) {
  const text = `${CATEGORY_TEXT[item.category]}、${detailText(item, "、")}`;
  return (
    <button type="button" className="plan-item" onClick={onClick} aria-label={`${text}（押すと直せます）`}>
      <Icon name={item.category} size={30} />
      <span className="plan-item__text">
        <strong>{CATEGORY_TEXT[item.category]}</strong>
        <span>{detailText(item)}</span>
        {item.place && <span>{item.place.name}</span>}
      </span>
    </button>
  );
}

function WeekPlanner({ items, open }: { items: PlanItem[]; open: (index: number | null, day: Weekday | null) => void }) {
  const full = items.length >= MAX_ITEMS;
  const free = items.map((item, index) => ({ item, index })).filter((x) => x.item.weekdays.length === 0);
  return (
    <>
      <ul className="planner" aria-label="1週間の予定">
        {WEEKDAYS.map((d) => (
          <li key={d} className={`planner__day planner__day--${d}`}>
            <span className="planner__name">{WEEKDAY_TEXT[d]}</span>
            <div className="planner__items">
              {items.map((item, i) => item.weekdays.includes(d) && <ItemButton key={i} item={item} onClick={() => open(i, null)} />)}
            </div>
            <button type="button" className="planner__add" disabled={full} aria-label={`${WEEKDAY_TEXT[d]}曜日に予定を入れる`} onClick={() => open(null, d)}>
              <Icon name="plus" size={26} />
            </button>
          </li>
        ))}
        {free.length > 0 && (
          <li className="planner__day">
            <span className="planner__name planner__name--free">いつでも</span>
            <div className="planner__items">
              {free.map(({ item, index }) => (
                <ItemButton key={index} item={item} onClick={() => open(index, null)} />
              ))}
            </div>
          </li>
        )}
      </ul>
      {full && <p role="status">予定は{MAX_ITEMS}個まで入れられます。</p>}
    </>
  );
}

export function InputPage({ api, initial }: { api: RehearsalApi; initial?: SharedInput }) {
  // 選べる家。null は読み込み中、空なら住所から選ぶ
  const [homes, setHomes] = useState<DemoLink[] | null>(null);
  useEffect(() => {
    let cancelled = false;
    api
      .demos()
      .then((d) => !cancelled && setHomes(d))
      .catch(() => !cancelled && setHomes([]));
    return () => {
      cancelled = true;
    };
  }, [api]);
  // 前の入力から始めるときは、直したいことの多い「予定」から開く
  const [step, setStep] = useState<Step>(initial ? "plan" : "home");
  const [home, setHome] = useState<Home | null>(initial ? { ...initial.request.home, label: initial.label } : null);
  const [items, setItems] = useState<PlanItem[]>(initial ? initial.request.errands.map(fromErrand) : []);
  const [profile, setProfile] = useState(initial ? profileOf(initial.request) : DEFAULT_PROFILE);
  // 予定や条件を自分で直したか（直したものは、家を選び直しても消さない）
  const [touched, setTouched] = useState(initial !== undefined);
  const [kindAt, setKindAt] = useState(0);
  const [sheet, setSheet] = useState<{ index: number | null; item: PlanItem } | null>(null);
  const title = useRef<HTMLHeadingElement>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) {
      first.current = false;
      return;
    }
    title.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, [step, kindAt]);

  // 行き先は、予定に入れた種類（病院・買い物など）ごとに1画面ずつ聞く
  const kinds = ERRAND_CATEGORIES.filter((c) => items.some((i) => i.category === c));
  const kind = kinds[Math.min(kindAt, kinds.length - 1)];
  const at = STEPS.findIndex((s) => s.id === step);
  const pickedPlace = items.find((i) => i.category === kind)?.place ?? null;
  const move = (by: 1 | -1) => {
    if (step === "place" && kinds[kindAt + by]) return setKindAt(kindAt + by);
    const to = STEPS[at + by];
    if (!to) return;
    if (to.id === "place") setKindAt(by === 1 ? 0 : kinds.length - 1);
    setStep(to.id);
  };
  const ready = step === "home" ? home !== null : step === "plan" ? items.length > 0 : true;
  const next = () => {
    if (at < STEPS.length - 1) return move(1);
    if (home) go(encodeShare({ request: buildRequest(home, items, profile), label: home.label }));
  };
  const changeItems = (list: PlanItem[]) => {
    setTouched(true);
    setItems(list);
  };
  const changeProfile = (p: Profile) => {
    setTouched(true);
    setProfile(p);
  };
  /** 一覧の家を選ぶと、その家で前もって計算した条件が入る。予定は空のまま（本人の予定を入れてもらう） */
  const pickHome = (h: DemoLink) => {
    setHome({ ...h.request.home, label: h.label });
    if (!touched) {
      setProfile(profileOf(h.request));
    } else if (h.label !== home?.label) {
      // 前の家の近くで選んだ場所は、遠くなるかもしれないので外す
      setItems(items.map((i) => ({ ...i, place: null })));
    }
  };
  // よくある予定：選んだ家で前もって計算してある予定（すぐ結果が出る）。無ければ決まった形
  const picked = homes?.find((h) => h.label === home?.label);
  const template = picked ? picked.request.errands.map(fromErrand) : TEMPLATE;
  const openSheet = (index: number | null, day: Weekday | null) =>
    setSheet({ index, item: index === null ? newItem(day) : (items[index] ?? newItem(day)) });

  return (
    <div className="wizard">
      <div className="wizard__progress">
        <ol aria-label="入力の手順">
          {STEPS.map(({ id, name }, i) => (
            <li key={id} aria-current={i === at ? "step" : undefined} className={i <= at ? "is-done" : ""}>
              <span>{name}</span>
            </li>
          ))}
        </ol>
      </div>
      <section className="wizard__body" aria-labelledby="question">
        <h2 id="question" ref={title} tabIndex={-1}>
          {step === "place" && kind ? PLACE_QUESTION[kind] : STEPS[at]?.question}
        </h2>

        {step === "home" && homes === null && <p role="status">選べる場所を読み込んでいます…</p>}
        {step === "home" && homes?.length === 0 && <AddressStep api={api} home={home} setHome={setHome} />}
        {step === "home" && homes && homes.length > 0 && <HomeList homes={homes} picked={home?.label ?? null} onPick={pickHome} />}

        {step === "plan" && (
          <>
            <p className="hint">
              {items.length > 0 ? "このままでよければ「次へ」。変えたい所は、押すと直せます。" : "「＋」を押して、病院や買い物に行く日を入れます。"}
            </p>
            {items.length === 0 && (
              <button type="button" className="template" onClick={() => changeItems(template)}>
                <Icon name="calendar" size={40} />
                <span>
                  <strong>よくある予定を入れてみる</strong>
                  <span>{template.map(summaryText).join("、")}（あとで直せます）</span>
                </span>
              </button>
            )}
            <WeekPlanner items={items} open={openSheet} />
          </>
        )}

        {step === "place" && home && kind && (
          <>
            <p className="hint">
              {kinds.length > 1 && `${kindAt + 1}／${kinds.length}：`}
              わからなければ、そのまま「次へ」。
            </p>
            <PlaceList
              key={kind}
              api={api}
              home={home}
              category={kind}
              picked={pickedPlace}
              onPick={(place) => changeItems(items.map((i) => (i.category === kind ? { ...i, place } : i)))}
            />
          </>
        )}

        {step === "walk" && (
          <>
            <p className="hint">休まずに歩ける長さです。わからなければ、そのまま「次へ」。</p>
            <div className="big-choices" role="radiogroup" aria-labelledby="question">
              {WALK_CHOICES.map((m) => (
                <BigChoice key={m} name="walk" checked={profile.walk === m} onChange={() => changeProfile({ ...profile, walk: m })}>
                  <strong>{walkMinutes(m)}分くらい</strong>
                  <span className="big-choice__sub">{m}m</span>
                </BigChoice>
              ))}
            </div>
            <BigChoice name="steep" type="checkbox" checked={profile.avoidSteep} onChange={() => changeProfile({ ...profile, avoidSteep: !profile.avoidSteep })}>
              急な坂は避けたい
            </BigChoice>
          </>
        )}

        {step === "age" && (
          <>
            <p className="hint">免許を返す方の年齢です。使える割引が変わります。</p>
            <div className="big-choices" role="radiogroup" aria-labelledby="question">
              {AGE_GROUPS.map((a) => (
                <BigChoice key={a.value} name="age" checked={profile.age === a.value} onChange={() => changeProfile({ ...profile, age: a.value })}>
                  <strong>{a.label}</strong>
                </BigChoice>
              ))}
            </div>
          </>
        )}

        {step === "family" && (
          <>
            <p className="hint">送ってもらえる日を押します。その日の用事は、バスがあっても家族の車で行きます。なければ、そのまま下のボタンへ。</p>
            <div className="days days--big">
              {WEEKDAYS.map((d) => {
                const on = profile.family.includes(d);
                return (
                  <button
                    key={d}
                    type="button"
                    className={`day${on ? " day--on" : ""}`}
                    aria-pressed={on}
                    aria-label={`${WEEKDAY_TEXT[d]}曜日`}
                    onClick={() => changeProfile({ ...profile, family: on ? profile.family.filter((x) => x !== d) : [...profile.family, d] })}
                  >
                    {WEEKDAY_TEXT[d]}
                  </button>
                );
              })}
            </div>
            <p role="status" className="picked">
              <Icon name="family" size={36} />
              <span>{profile.family.length === 0 ? "送ってもらえる日はない" : `${WEEKDAYS.filter((d) => profile.family.includes(d)).map((d) => WEEKDAY_TEXT[d]).join("・")}曜日に送ってもらえる`}</span>
            </p>
          </>
        )}
      </section>

      <div className="bottom-bar">
        {at > 0 ? (
          <button type="button" className="button button--quiet" onClick={() => move(-1)}>
            戻る
          </button>
        ) : (
          <a className="button button--quiet" href="#/">
            やめる
          </a>
        )}
        <button type="button" className="button button--primary button--grow" disabled={!ready} onClick={next}>
          {at < STEPS.length - 1 ? "次へ" : "免許を返してみる"}
        </button>
      </div>

      {sheet && home && (
        <PlanSheet
          api={api}
          home={home}
          initial={sheet.item}
          editing={sheet.index !== null}
          onClose={() => setSheet(null)}
          onDelete={() => {
            changeItems(items.filter((_, i) => i !== sheet.index));
            setSheet(null);
          }}
          onSave={(item) => {
            changeItems(sheet.index === null ? [...items, item] : items.map((x, i) => (i === sheet.index ? item : x)));
            setSheet(null);
          }}
        />
      )}
    </div>
  );
}
