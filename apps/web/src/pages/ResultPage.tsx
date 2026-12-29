// 計算の待ち時間 → はじまり → 1週間の体験（WeekPlay） → 結果。
// 結果は、ひとことの答えと困るところ → バスや列車に合わせる案 → 数字3つ → 返す前にやること → 調べたもの → （くわしく見る）1週間のようす（押すと地図） → お金の内訳。
// 数字と地図はつながっている：内訳を押すと区間が光り、用事を押すとその日の往復を描く。

import { useEffect, useMemo, useRef, useState } from "react";

import type { RehearsalRequest } from "../api/client";
import type { RehearsalProgress } from "../api/jobs";
import type { RehearsalApi } from "../api/port";
import { Icon } from "../art/Icon";
import { Scene } from "../art/Scene";
import { BasisStrip } from "../components/BasisStrip";
import { CalcProgress } from "../components/CalcProgress";
import { CostBreakdown, OneTimeSupports, costLineKey } from "../components/CostBreakdown";
import { DataNotes } from "../components/DataNotes";
import { DayTracer, traceRange } from "../components/DayTracer";
import { ElevationChart } from "../components/ElevationChart";
import { PrintSheet } from "../components/PrintSheet";
import { SampleNotice } from "../components/SampleNotice";
import { StatusBadge } from "../components/StatusBadge";
import { SummaryNumbers } from "../components/SummaryNumbers";
import { Timetable, visitKey } from "../components/Timetable";
import { fareNotes } from "../result/railFare";
import { UncoveredRailNotice } from "../components/UncoveredRail";
import { TodoList } from "../components/TodoList";
import { hhmm, monthDay } from "../format";
import { MapView } from "../map/MapView";
import { boundsOfLegs, routeLines, routeMarkers } from "../map/routeStyle";
import type { LonLat, MapMarker, MapPopup } from "../map/types";
import { WALK_CHOICES } from "../plan/plan";
import { overlappingDays, troublesOf, verdictOf, type Tally } from "../play/story";
import { WeekPlay } from "../play/WeekPlay";
import { CATEGORY_TEXT, reasonsText, STATUS_LABEL, WEEKDAY_TEXT } from "../reasons";
import {
  changedLegIds,
  costLines,
  legsById,
  outcomeOf,
  summarize,
  traceAt,
  traceSteps,
  visitLegIds,
  type CostLine,
  type Leg,
  type Response,
} from "../result/model";
import { Compare, Options, TransitDays } from "../result/Options";
import { PlayedWeek, VerdictCard } from "../result/Verdict";
import { editHash } from "../router";

const BLINK_MS = 450;
const BLINK_TIMES = 6;

/** はじまり → 体験 → 結果 */
type Phase = "intro" | "play" | "result";

/** 前もって計算してあるのは、見本の条件から歩ける距離だけを変えたものと、はじめの結果に出た案 */
function isPrecomputed(request: RehearsalRequest, original: RehearsalRequest, options: RehearsalRequest[]): boolean {
  if (options.includes(request)) return true;
  const rest = (r: RehearsalRequest) => JSON.stringify({ ...r, walk: { ...r.walk, max_meters: 0 } });
  return rest(request) === rest(original);
}

type Load = { kind: "loading" } | { kind: "ok"; response: Response } | { kind: "error"; message: string };

function placeMarkers(response: Response): MapMarker[] {
  const markers: MapMarker[] = [];
  for (const errand of response.errands) {
    if (!errand.place) continue;
    const visits = response.week.flatMap((d) => d.visits.filter((v) => v.errand_id === errand.errand_id));
    const worst = visits.find((v) => v.status === "RED") ?? visits.find((v) => v.status === "YELLOW") ?? visits[0];
    const status = worst?.status ?? (errand.unassigned > 0 ? "RED" : "GREEN");
    const s = STATUS_LABEL[status];
    const reasons = worst ? reasonsText(worst.reasons) : "";
    markers.push({
      id: `place-${errand.errand_id}`,
      position: [errand.place.lon, errand.place.lat],
      kind: status === "RED" ? "blocked" : "place",
      text: status === "RED" ? "×" : `${s.mark} ${errand.place.name}`,
      label: `${errand.place.name}：${s.text}`,
      ...(status !== "GREEN" ? { popup: `${errand.place.name}（${s.text}）\n${reasons || s.detail}` } : {}),
    });
  }
  return markers;
}

export function ResultPage({
  api,
  request: initialRequest,
  label,
  initialResponse,
  quick = false,
}: {
  api: RehearsalApi;
  request: RehearsalRequest;
  label: string;
  initialResponse?: Response;
  /** 見本の住所（前もって計算した結果がすぐ返る） */
  quick?: boolean;
}) {
  const [request, setRequest] = useState(initialRequest);
  const [phase, setPhase] = useState<Phase>("intro");
  const [played, setPlayed] = useState<Tally | null>(null);
  const [mapOpen, setMapOpen] = useState(false);
  const [before, setBefore] = useState<{ request: RehearsalRequest; response: Response } | null>(null);
  const suggested = useRef<RehearsalRequest[]>([]);
  const optionsSection = useRef<HTMLElement>(null);
  const mapSection = useRef<HTMLElement>(null);
  const [load, setLoad] = useState<Load>(initialResponse ? { kind: "ok", response: initialResponse } : { kind: "loading" });
  // 結果かエラーが出そろった入力。いまの入力と違えば、計算しているところ
  const [settled, setSettled] = useState<RehearsalRequest | null>(initialResponse ? initialRequest : null);
  const calculating = settled !== request;
  const [reported, setReported] = useState<{ request: RehearsalRequest; value: RehearsalProgress } | null>(null);
  const progress = reported?.request === request ? reported.value : null;
  const [attempt, setAttempt] = useState(0);
  const [previous, setPrevious] = useState<Response | null>(null);
  const currentRef = useRef<Response | null>(initialResponse ?? null);
  const [withSupport, setWithSupport] = useState(true);
  const [costKey, setCostKey] = useState<string | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [minute, setMinute] = useState<number | null>(null);
  const [popup, setPopup] = useState<MapPopup | null>(null);
  const [blinkOn, setBlinkOn] = useState(false);

  // 入力が変わったら計算し直す（最初の結果を渡されたときは、入力が変わるまで計算しない）
  useEffect(() => {
    if (initialResponse && request === initialRequest) return;
    let cancelled = false;
    const abort = new AbortController();
    api
      .rehearse(request, {
        quick: quick && isPrecomputed(request, initialRequest, suggested.current),
        signal: abort.signal,
        onProgress: (p) => {
          if (!cancelled) setReported({ request, value: p });
        },
      })
      .then((response) => {
        if (cancelled) return;
        setSettled(request);
        setPrevious(currentRef.current);
        currentRef.current = response;
        setLoad({ kind: "ok", response });
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        setSettled(request);
        setLoad({ kind: "error", message: e instanceof Error ? e.message : "計算できませんでした" });
      });
    return () => {
      cancelled = true;
      abort.abort();
    };
  }, [api, request, initialRequest, initialResponse, quick, attempt]);

  const response = load.kind === "ok" ? load.response : null;
  const changed = useMemo(() => (response ? changedLegIds(previous, response) : []), [previous, response]);
  const changedSet = useMemo(() => new Set(changed), [changed]);

  // 変わった区間を点滅させる
  useEffect(() => {
    if (changed.length === 0) return;
    let count = 0;
    const timer = window.setInterval(() => {
      count += 1;
      setBlinkOn(count % 2 === 1);
      if (count >= BLINK_TIMES) window.clearInterval(timer);
    }, BLINK_MS);
    return () => window.clearInterval(timer);
  }, [changed]);

  const legs = useMemo(() => (response ? legsById(response) : new Map<string, Leg>()), [response]);
  const selectedVisit = useMemo(() => {
    if (!response || !selected) return null;
    const all = response.week.flatMap((day) => day.visits.map((visit) => ({ day, visit })));
    return all.find((x) => visitKey(x.day, x.visit) === selected) ?? null;
  }, [response, selected]);

  const shownLegs = useMemo<Leg[]>(() => {
    if (!response) return [];
    const ids = selectedVisit
      ? visitLegIds(selectedVisit.visit)
      : [
          ...response.week.flatMap((d) => d.visits.flatMap(visitLegIds)),
          ...response.week_cost.items.flatMap((i) => i.leg_ids),
        ];
    return [...new Set(ids)].map((id) => legs.get(id)).filter((l): l is Leg => Boolean(l));
  }, [response, selectedVisit, legs]);

  const homeLon = request.home.lon;
  const homeLat = request.home.lat;
  const steps = useMemo(() => {
    if (!selectedVisit || !response) return [];
    const errand = response.errands.find((e) => e.errand_id === selectedVisit.visit.errand_id);
    const place: LonLat | null = errand?.place ? [errand.place.lon, errand.place.lat] : null;
    return traceSteps(selectedVisit.visit, legs, place);
  }, [selectedVisit, response, legs]);
  const tracePoint = useMemo(
    () => (minute !== null && steps.length ? traceAt(steps, minute) : null),
    [minute, steps],
  );

  const lines = useMemo(() => routeLines(shownLegs), [shownLegs]);
  const markers = useMemo<MapMarker[]>(() => {
    if (!response) return [];
    const list: MapMarker[] = [
      { id: "home", position: [homeLon, homeLat], kind: "home", text: "家", label: `家（${label}）` },
      ...placeMarkers(response),
      ...routeMarkers(shownLegs),
    ];
    if (tracePoint?.position) {
      list.push({ id: "tracer", position: tracePoint.position, kind: "tracer", text: "●", label: tracePoint.message });
    }
    return list;
  }, [response, homeLon, homeLat, label, shownLegs, tracePoint]);
  const bounds = useMemo(() => boundsOfLegs(shownLegs, [[homeLon, homeLat]]), [shownLegs, homeLon, homeLat]);

  const activeCost = response && costKey ? costLines(response, withSupport).find((l) => costLineKey(l) === costKey) : null;
  const highlighted = activeCost ? activeCost.leg_ids : blinkOn ? changed : tracePoint?.step?.legId ? [tracePoint.step.legId] : null;

  if (load.kind === "loading") {
    return (
      <div className="waiting">
        <Scene kind="bus" sign="計算中" minute={10 * 60} label="バスが走っている絵" />
        <h2>あなたの1週間を作っています</h2>
        <CalcProgress progress={progress} />
        <p className="hint">行き先ごとに、曜日のちがう時刻表を1本ずつ調べています。初めての場所は30秒ほどかかります。</p>
      </div>
    );
  }
  if (load.kind === "error" || !response) {
    return (
      <div role="alert" className="error">
        <p>{load.kind === "error" ? load.message : "結果がありません"}</p>
        <p>
          <button
            type="button"
            className="button"
            onClick={() => {
              setLoad({ kind: "loading" });
              setSettled(null);
              setReported(null);
              setAttempt((n) => n + 1);
            }}
          >
            もう一度試す
          </button>
        </p>
        <p>
          <a href="#/input">入力からやり直す</a>
        </p>
        <a href="#/">はじめに戻る</a>
      </div>
    );
  }

  const summary = summarize(response, withSupport);
  const walkLegs = selectedVisit
    ? visitLegIds(selectedVisit.visit)
        .map((id) => legs.get(id))
        .filter((l): l is Leg => Boolean(l && l.mode === "WALK" && l.elevation && l.elevation.length > 1))
    : [];

  const showMap = () => {
    setMapOpen(true);
    // 地図の欄が開いてから動かす
    window.setTimeout(() => mapSection.current?.scrollIntoView?.({ behavior: "smooth", block: "start" }), 0);
  };
  const change = (next: RehearsalRequest) => {
    setBefore({ request, response });
    setSelected(null);
    setCostKey(null);
    setRequest(next);
  };
  /** 案の入力。家の場所は、いま見ている場所のままにする（応答の場所は約 25m に丸めてある） */
  const tryOption = (next: RehearsalRequest) => {
    const chosen = { ...next, home: request.home };
    if (request === initialRequest) suggested.current.push(chosen);
    change(chosen);
    optionsSection.current?.scrollIntoView?.({ block: "start" });
  };
  const enter = (next: Phase) => {
    setPhase(next);
    window.scrollTo({ top: 0 });
  };
  const selectCost = (line: CostLine | null) => {
    setCostKey(line ? costLineKey(line) : null);
    if (line) {
      setSelected(null);
      showMap();
    }
  };
  const selectVisit = (key: string | null) => {
    setSelected(key);
    setCostKey(null);
    setPopup(null);
    setMinute(null);
    if (key) showMap();
  };
  const blocked = response.week.flatMap((d) => d.visits.filter((v) => v.status === "RED").map((v) => ({ d, v })));

  const title = `${label}の「車なしの1週間」`;
  const nowhere = [...new Set(response.errands.filter((e) => !e.place).map((e) => CATEGORY_TEXT[e.category]))];
  const missing = nowhere.length > 0 && (
    <p role="alert" className="overlap">
      この家の近くには、{nowhere.join("・")}のデータがありません。まだ使えない地域かもしれません。
    </p>
  );
  const notices = (
    <>
      {missing}
      <SampleNotice assumptions={response.assumptions} />
      <UncoveredRailNotice assumptions={response.assumptions} />
    </>
  );

  if (phase === "intro") {
    const count = response.week.reduce((n, d) => n + d.visits.length, 0);
    return (
      <div className="intro">
        <SampleNotice assumptions={response.assumptions} />
        <Scene kind="home" minute={7 * 60} label="家の前に立っている人" />
        <h2>{title}</h2>
        <p className="intro__lead">
          今日、免許を返しました。
          <br />
          車のない1週間が始まります。
        </p>
        <p>
          用事は{count}回。時刻表のとおりに出かけてみましょう。
        </p>
        {missing}
        <div className="intro__buttons">
          <button type="button" className="button button--primary button--big" onClick={() => enter("play")}>
            <Icon name="play" size={26} /> 1週間を体験する
          </button>
          <button type="button" className="button button--quiet" onClick={() => enter("result")}>
            結果だけ見る
          </button>
        </div>
        <UncoveredRailNotice assumptions={response.assumptions} />
      </div>
    );
  }
  if (phase === "play") {
    return (
      <WeekPlay
        request={request}
        response={response}
        legs={legs}
        onQuit={() => enter("result")}
        onFinish={(t) => {
          setPlayed(t);
          enter("result");
        }}
      />
    );
  }

  const overlaps = overlappingDays(response);
  const allReachable = outcomeOf(response).reachable === outcomeOf(response).total;
  return (
    <div className="result">
      <header className="result__head">
        <h2>{title}</h2>
      </header>
      <VerdictCard verdict={verdictOf(response)} troubles={troublesOf(response)} weekYen={summary.weekYen} />
      {played && <PlayedWeek tally={played} />}

      {(response.options.length > 0 || calculating || before || !allReachable) && (
        <section aria-labelledby="options-title" className="try" ref={optionsSection}>
          <h3 id="options-title">{response.options.length > 0 ? "こうすると、バスや列車で行けます" : before ? "変えてみた1週間" : "バスや列車に合わせると"}</h3>
          {calculating ? (
            <CalcProgress progress={progress} />
          ) : (
            before && (
              <Compare
                before={summarize(before.response, withSupport)}
                after={summary}
                onUndo={() => {
                  setRequest(before.request);
                  setBefore(null);
                }}
              />
            )
          )}
          {response.options.length > 0 && <p className="hint">時刻表で計算し直して、行って帰れることを確かめた便です。</p>}
          <Options
            response={response}
            now={outcomeOf(response)}
            withSupport={withSupport}
            busy={calculating}
            {...(api.mode === "demo" ? {} : { onTry: tryOption })}
          />
          {!calculating && <TransitDays response={response} />}
        </section>
      )}

      <section aria-labelledby="numbers-title">
        <h3 id="numbers-title">この1週間の数字</h3>
        <SummaryNumbers summary={summary} withSupport={withSupport} />
        <p className="hint">家族が送れる日は家族の車（お金は0円と数えます）、ほかの日にバスや列車で行けないときはタクシーを使ったときの目安です。</p>
        <label className="check">
          <input type="checkbox" checked={withSupport} onChange={(e) => setWithSupport(e.target.checked)} />
          返納の割引・助成を使う
        </label>
      </section>
      <section aria-labelledby="todo-title">
        <h3 id="todo-title">返す前にやること</h3>
        <TodoList todo={response.todo} />
      </section>

      <BasisStrip response={response} />
      {notices}

      {/* 答え・お金・やることだけを先に見せ、残りは開いた人にだけ見せる */}
      <details className="result__more">
        <summary>
          <strong>くわしく見る</strong>
          <span>曜日ごとの行き方・地図・お金の内訳</span>
        </summary>
      <section aria-labelledby="try-title" className="try">
        <h3 id="try-title">条件を変える</h3>
        <div className="try__walk">
          <label htmlFor="walk-change">歩ける距離</label>
          <select
            id="walk-change"
            value={request.walk.max_meters}
            onChange={(e) => change({ ...request, walk: { ...request.walk, max_meters: Number(e.target.value) } })}
          >
            {[...new Set([...WALK_CHOICES, request.walk.max_meters])]
              .sort((a, b) => a - b)
              .map((m) => (
                <option key={m} value={m}>
                  {m}m
                </option>
              ))}
          </select>
        </div>
      </section>

      <section aria-labelledby="week-title" className="result__week">
        <h3 id="week-title">1週間のようす</h3>
        <p className="hint">用事を押すと、行き方を地図で見られます。</p>
        {overlaps.length > 0 && (
          <p className="overlap" role="note">
            {overlaps.map((d) => WEEKDAY_TEXT[d]).join("・")}曜は、用事の時間が重なっています。用事ごとに家から往復する計算のためです。「予定を変えてやり直す」で曜日か時刻を決めると、ずらせます。
          </p>
        )}
        <Timetable week={response.week} selected={selected} changed={changedSet} onSelect={selectVisit} />
        <button type="button" className="button button--wide" onClick={() => enter("play")}>
          <Icon name="play" size={22} /> {played ? "もう一度体験する" : "1週間を体験する"}
        </button>
      </section>

      <section aria-labelledby="map-title" className="result__map" ref={mapSection}>
        <h3 id="map-title">
          地図
          {selectedVisit && `：${WEEKDAY_TEXT[selectedVisit.day.weekday]}曜 ${selectedVisit.visit.place_name}への往復`}
        </h3>
        {!mapOpen && (
          <button type="button" className="button button--wide" onClick={() => setMapOpen(true)}>
            <Icon name="map" size={26} /> 地図を開く
          </button>
        )}
        {mapOpen && (
          <>
            <MapView
              ariaLabel="経路の地図"
              lines={lines}
              markers={markers}
              highlighted={highlighted}
              popup={popup}
              bounds={bounds}
            />
            <ul className="legend" aria-label="地図の見方">
              <li><span className="legend__walk" aria-hidden="true" />歩く</li>
              <li><span className="legend__steep" aria-hidden="true" />急な坂</li>
              <li><span className="legend__bus" aria-hidden="true" />バス・列車</li>
              <li><span className="legend__taxi" aria-hidden="true" />タクシー</li>
              <li><span className="legend__blocked" aria-hidden="true">×</span>バスや列車で行けない</li>
            </ul>
            {selectedVisit && steps.length > 0 && (
              <DayTracer
                steps={steps}
                minute={minute ?? traceRange(steps)[0]}
                point={tracePoint ?? traceAt(steps, traceRange(steps)[0])}
                onChange={setMinute}
              />
            )}
            {selectedVisit && (
              <div className="elevations">
                <h4>歩く区間の標高</h4>
                {walkLegs.length === 0 && <p>この往復には歩く区間の標高がありません。</p>}
                {walkLegs.map((leg) => (
                  <ElevationChart key={leg.id} leg={leg} title={`${hhmm(leg.start_time)} ${leg.from_name} → ${leg.to_name}`} />
                ))}
              </div>
            )}
          </>
        )}
        {blocked.length > 0 && (
          <ul className="blocked">
            {blocked.map(({ d, v }) => (
              <li key={`${d.date}-${v.errand_id}`}>
                <button
                  type="button"
                  className="link-button"
                  onClick={() => {
                    const place = response.errands.find((e) => e.errand_id === v.errand_id)?.place;
                    if (place) setPopup({ position: [place.lon, place.lat], text: `${v.place_name}：${reasonsText(v.reasons)}` });
                    showMap();
                  }}
                >
                  <StatusBadge status="RED" /> {WEEKDAY_TEXT[d.weekday]}曜 {v.place_name}：{reasonsText(v.reasons)}
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="cost-title">
        <h3 id="cost-title">1週間の移動費の内訳</h3>
        <p className="hint">押すと、その区間が地図で光ります。</p>
        <CostBreakdown
          lines={costLines(response, withSupport)}
          total={summary.weekYen}
          fareUnknownLegs={summary.fareUnknownLegs}
          notes={fareNotes(response.legs)}
          taxi={response.week_cost.taxi}
          highCostReason={response.week_cost.high_cost.reason}
          active={costKey}
          onSelect={selectCost}
        />
        {withSupport && <OneTimeSupports supports={response.one_time_supports} />}
      </section>

      </details>

      <section className="actions" aria-label="印刷">
        <button type="button" className="button button--wide" onClick={() => window.print()}>
          <Icon name="print" size={26} /> 本人用に印刷する（A4 1枚）
        </button>
      </section>

      <p className="result__basis">
        時刻表と公示運賃にもとづく目安です（基準週 {monthDay(response.assumptions.base_week.start)}〜
        {monthDay(response.assumptions.base_week.end)}）。免許を返すかどうかを決めるものではありません。
      </p>
      <details className="more">
        <summary>使ったデータと計算の決めごと</summary>
        <DataNotes assumptions={response.assumptions} />
      </details>
      <PrintSheet title={`${label}：曜日ごとのバスと列車`} week={response.week} legs={legs} />

      <div className="bottom-bar">
        <a className="button button--quiet" href="#/">
          はじめへ
        </a>
        <a className="button button--primary button--grow" href={editHash({ request, label })}>
          <Icon name="edit" size={22} /> 予定を変える
        </a>
      </div>
    </div>
  );
}
