// 予定を1つ入れる画面（下から出る1枚）。上から「何をしに・何曜日・何時ごろ・どのくらい・どこへ」を押していくだけ。

import { useEffect, useRef, useState, type ReactNode } from "react";

import type { RehearsalApi } from "../api/port";
import { Icon } from "../art/Icon";
import { CATEGORY_TEXT, mayBeClosed, MSG_MAY_BE_CLOSED, WEEKDAY_TEXT, WEEKDAYS, type Weekday } from "../reasons";
import {
  DEFAULT_STAY,
  detailText,
  ERRAND_CATEGORIES,
  REPEATS,
  STAY_CHOICES,
  minutesOf,
  sortDays,
  type Home,
  type PlanItem,
  type When,
} from "./plan";
import { PlaceList } from "./PlaceStep";

export function newItem(day: Weekday | null): PlanItem {
  return { category: "hospital", weekdays: day ? [day] : [], when: { kind: "am" }, timesPerWeek: 1, place: null };
}

const stayText = (m: number) => (m < 60 ? `${m}分` : `${m / 60}時間`);

/** 押して選ぶ札。選んでいることは、色のほかに印（✓）でも示す */
export function Chip({ on, onClick, children, className = "", label }: { on: boolean; onClick: () => void; children: ReactNode; className?: string; label?: string }) {
  return (
    <button type="button" className={`chip${on ? " chip--on" : ""} ${className}`} aria-pressed={on} aria-label={label} onClick={onClick}>
      {children}
    </button>
  );
}

function PlacePicker({ api, home, item, onPick }: { api: RehearsalApi; home: Home; item: PlanItem; onPick: (p: PlanItem["place"]) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <fieldset className="sheet__group">
      <legend>どこへ？</legend>
      <div className="chips">
        <Chip on onClick={() => setOpen(!open)}>
          {item.place?.name ?? "おまかせ（近い所）"}
        </Chip>
        {!open && (
          <Chip on={false} onClick={() => setOpen(true)}>
            場所を選ぶ
          </Chip>
        )}
      </div>
      {open && (
        <PlaceList
          key={item.category}
          api={api}
          home={home}
          category={item.category}
          picked={item.place}
          onPick={(p) => {
            onPick(p);
            setOpen(false);
          }}
        />
      )}
    </fieldset>
  );
}

export function PlanSheet({
  api,
  home,
  initial,
  editing,
  onSave,
  onDelete,
  onClose,
}: {
  api: RehearsalApi;
  home: Home;
  initial: PlanItem;
  /** 前に入れた予定を直しているか */
  editing: boolean;
  onSave: (item: PlanItem) => void;
  onDelete: () => void;
  onClose: () => void;
}) {
  const [item, setItem] = useState(initial);
  // 時刻まで決めてある予定を直すときは、はじめから開いておく
  const [detailed] = useState(initial.when.kind === "at" || initial.when.kind === "keep");
  const panel = useRef<HTMLDivElement>(null);
  const set = (change: Partial<PlanItem>) => setItem((i) => ({ ...i, ...change }));

  // 開いている間は、後ろの画面を動かさず、入力の場所もこの中にとどめる。閉じたら元の場所へ戻す
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    panel.current?.focus();
    document.body.classList.add("no-scroll");
    return () => {
      document.body.classList.remove("no-scroll");
      before?.focus();
    };
  }, []);
  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Escape") return onClose();
    if (e.key !== "Tab" || !panel.current) return;
    const all = [...panel.current.querySelectorAll<HTMLElement>("button:not(:disabled), input, select, summary")].filter(
      (x) => x.tagName === "SUMMARY" || !x.closest("details:not([open])"),
    );
    const first = all[0];
    const last = all[all.length - 1];
    if (e.shiftKey && (document.activeElement === first || document.activeElement === panel.current)) {
      e.preventDefault();
      last?.focus();
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault();
      first?.focus();
    }
  };

  const toggleDay = (d: Weekday) => {
    const weekdays = item.weekdays.includes(d) ? item.weekdays.filter((x) => x !== d) : sortDays([...item.weekdays, d]);
    set({ weekdays });
  };
  const whens: { label: string; when: When }[] = [
    { label: "午前", when: { kind: "am" } },
    { label: "午後", when: { kind: "pm" } },
    { label: "何時でも", when: { kind: "any" } },
    { label: "時刻を決める", when: { kind: "at", time: "10:00", stay: DEFAULT_STAY[item.category] } },
  ];
  const at = item.when.kind === "at" ? item.when : null;
  const badTime = at !== null && (!/^\d\d:\d\d$/.test(at.time) || minutesOf(at.time) + at.stay > 24 * 60);

  return (
    <div className="sheet-back" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title" tabIndex={-1} ref={panel} onKeyDown={onKeyDown}>
        <div className="sheet__head">
          <h2 id="sheet-title">{editing ? "予定を直す" : "予定を入れる"}</h2>
          <button type="button" className="sheet__close" onClick={onClose}>
            閉じる
          </button>
        </div>
        <div className="sheet__body">
          <fieldset className="sheet__group">
            <legend>何をしに？</legend>
            <div className="tiles">
              {ERRAND_CATEGORIES.map((c) => (
                <Chip key={c} className="chip--tile" label={CATEGORY_TEXT[c]} on={item.category === c} onClick={() => set({ category: c, place: c === item.category ? item.place : null })}>
                  <Icon name={c} size={40} />
                  <span>
                    {/* 長い名前は「センター」の前などで折り返す。読み上げには label の、切れ目のない名前を使う */}
                    {CATEGORY_TEXT[c].split(/(?=センター|公民館)/).map((part) => (
                      <span key={part} className="nobreak">
                        {part}
                      </span>
                    ))}
                  </span>
                </Chip>
              ))}
            </div>
          </fieldset>
          <fieldset className="sheet__group">
            <legend>何曜日？（いくつでも）</legend>
            <div className="days">
              {WEEKDAYS.map((d) => (
                <button key={d} type="button" className={`day${item.weekdays.includes(d) ? " day--on" : ""}`} aria-pressed={item.weekdays.includes(d)} aria-label={`${WEEKDAY_TEXT[d]}曜日`} onClick={() => toggleDay(d)}>
                  {WEEKDAY_TEXT[d]}
                </button>
              ))}
            </div>
            <Chip on={item.weekdays.length === 0} onClick={() => set({ weekdays: [] })}>
              いつでもいい（行きやすい日）
            </Chip>
            {item.weekdays.some((d) => mayBeClosed(item.category, d)) && <p className="hint">{MSG_MAY_BE_CLOSED}</p>}
          </fieldset>
          <PlacePicker api={api} home={home} item={item} onPick={(place) => set({ place })} />
          <details className="sheet__more" open={detailed}>
            <summary>
              <strong>くわしく決める</strong>
              <span>{detailText(item)}</span>
            </summary>
          <fieldset className="sheet__group">
            <legend>何時ごろ？</legend>
            <div className="chips">
              {whens.map(({ label, when }) => (
                <Chip key={label} on={item.when.kind === when.kind} onClick={() => item.when.kind !== when.kind && set({ when })}>
                  {label}
                </Chip>
              ))}
            </div>
            {at && (
              <div className="at">
                <label>
                  始まる時刻
                  <input type="time" value={at.time} step={300} onChange={(e) => set({ when: { ...at, time: e.target.value } })} />
                </label>
                <label>
                  かかる時間
                  <select value={at.stay} onChange={(e) => set({ when: { ...at, stay: Number(e.target.value) } })}>
                    {STAY_CHOICES.map((m) => (
                      <option key={m} value={m}>
                        {stayText(m)}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}
            {badTime && <p role="alert">時刻を入れてください（日をまたぐ予定は入れられません）。</p>}
          </fieldset>
          {/* 曜日を決めたら、その曜日に1回ずつなので聞かない */}
          {item.weekdays.length === 0 && (
            <fieldset className="sheet__group">
              <legend>1週間に何回行く？</legend>
              <div className="chips">
                {REPEATS.map((o) => (
                  <Chip key={o.value} on={item.timesPerWeek === o.value} onClick={() => set({ timesPerWeek: o.value })}>
                    {o.label}
                  </Chip>
                ))}
              </div>
            </fieldset>
          )}
          </details>
        </div>
        <div className="sheet__foot">
          {editing && (
            <button type="button" className="button button--quiet" onClick={onDelete}>
              消す
            </button>
          )}
          <button type="button" className="button button--primary button--grow" disabled={badTime} onClick={() => onSave(item)}>
            {editing ? "これで直す" : "この予定を入れる"}
          </button>
        </div>
      </div>
    </div>
  );
}
