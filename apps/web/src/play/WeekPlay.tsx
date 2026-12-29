// 「免許を返した1週間」を体験する画面。1日ずつ進み、バスで行けないときは、どうするかを自分で選ぶ。
// 時刻・運賃・歩く距離は、すべて計算の結果。結果に無い出来事は起こさない。

import { useEffect, useMemo, useRef, useState } from "react";

import type { RehearsalRequest } from "../api/client";
import { Icon } from "../art/Icon";
import { Scene, type SceneKind } from "../art/Scene";
import { clockText, hhmm, meters, minuteOfDay, minutes, monthDay, yen } from "../format";
import { CATEGORY_TEXT, mayBeClosed, MSG_MAY_BE_CLOSED, reasonsText, WEEKDAY_TEXT, WEEKDAYS } from "../reasons";
import type { Leg, Response, TraceStep } from "../result/model";
import { buildStages, stepsFor, tallyOf, type Choice, type Stage, type Tally, type TransitDay, type VisitStage } from "./story";

/** 自動で次の場面へ進むまでの時間 */
export const STEP_MS = 2600;
const NOON = 12 * 60;

const reducedMotion = () => typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function sceneOf(step: TraceStep, legs: Map<string, Leg>): { kind: SceneKind; sign: string } {
  if (step.kind !== "ride") return { kind: step.kind, sign: "" };
  const leg = step.legId ? legs.get(step.legId) : undefined;
  const rail = leg?.mode === "RAIL" || leg?.mode === "TRAM";
  return { kind: rail ? "train" : "bus", sign: leg?.route_name ?? "" };
}

const GAP_TEXT = {
  both: "行きも帰りも、バスや列車と歩きでは行けません",
  outbound: "帰りは自分で帰れますが、行きの手段がありません",
  return: "行きは自分で行けますが、帰りの手段がありません",
} as const;

function DayStrip({ stages, at }: { stages: Stage[]; at: number }) {
  const daysOf = (s: Stage) => (s.kind === "rest" ? s.weekdays : [s.kind === "visit" ? s.day.weekday : s.weekday]);
  const now = stages[at] ? daysOf(stages[at]) : [];
  const passed = new Set(stages.slice(0, at).flatMap(daysOf));
  return (
    <ol className="strip" aria-label="いま何曜日か">
      {WEEKDAYS.map((d) => (
        <li key={d} className={now.includes(d) ? "strip__now" : passed.has(d) ? "strip__done" : ""} aria-current={now.includes(d) ? "date" : undefined}>
          {WEEKDAY_TEXT[d]}
        </li>
      ))}
    </ol>
  );
}

function Meter({ tally }: { tally: Tally }) {
  return (
    <dl className="meter" aria-label="ここまで">
      <div>
        <dt>
          <Icon name="yen" size={22} /> お金
        </dt>
        <dd>{yen(tally.yen)}{tally.fareUnknown && "＋"}</dd>
      </div>
      <div>
        <dt>
          <Icon name="walk" size={22} /> 歩き
        </dt>
        <dd>{meters(tally.walkMeters)}</dd>
      </div>
      <div>
        <dt>
          <Icon name="wait" size={22} /> 待ち
        </dt>
        <dd>{minutes(tally.waitMinutes)}</dd>
      </div>
    </dl>
  );
}

/** 「水曜に変える」「バスの時刻に合わせる」 */
const moveTitle = (stage: VisitStage, to: TransitDay) =>
  to.weekday === stage.day.weekday ? "この日の、バスの時刻に合わせる" : `${WEEKDAY_TEXT[to.weekday]}曜に変える`;

function Decide({ stage, onChoose }: { stage: VisitStage; onChoose: (c: Choice) => void }) {
  const why = reasonsText(stage.visit.reasons);
  return (
    <div className="decide">
      <p className="decide__title">{stage.gap && GAP_TEXT[stage.gap]}</p>
      {why && <p className="decide__why">{why}。</p>}
      <p id="decide-q">{stage.move ? "どうしますか？" : "ほかの日も行けません。どうしますか？"}</p>
      <div className="options" role="group" aria-labelledby="decide-q">
      {stage.move && (
        <button type="button" className="option option--move" onClick={() => onChoose("move")}>
          <Icon name="calendar" size={44} />
          <span>
            <strong>{moveTitle(stage, stage.move)}</strong>
            <span>
              {hhmm(stage.move.leaves_home_at)}に出て {hhmm(stage.move.back_home_at)}に帰れます
            </span>
          </span>
        </button>
      )}
      {stage.taxiYen !== null && (
        <button type="button" className="option" onClick={() => onChoose("taxi")}>
          <Icon name="taxi" size={44} />
          <span>
            <strong>タクシーを呼ぶ</strong>
            <span>
              {yen(stage.taxiYen)}
              {stage.taxiEstimated && "（概算）"}
            </span>
          </span>
        </button>
      )}
      <button type="button" className="option" onClick={() => onChoose("family")}>
        <Icon name="family" size={44} />
        <span>
          <strong>家族に頼む</strong>
          <span>送れるか聞く</span>
        </span>
      </button>
      <button type="button" className="option" onClick={() => onChoose("skip")}>
        <Icon name="skip" size={44} />
        <span>
          <strong>今日はやめる</strong>
          <span>家にいる</span>
        </span>
      </button>
      </div>
    </div>
  );
}

function Outcome({ stage, choice }: { stage: VisitStage; choice: Choice | null }) {
  const place = CATEGORY_TEXT[stage.visit.category];
  if (choice === "skip") {
    return (
      <div className="outcome outcome--skip">
        <p className="outcome__title">{place}には行けなかった</p>
        <p>家で過ごしました。</p>
      </div>
    );
  }
  const byFamily = choice === "family" || stage.visit.status === "FAMILY";
  const t = tallyOf([stage], choice ? { [stage.key]: choice } : {});
  const facts = [
    `かかったお金 ${yen(t.yen)}${t.fareUnknown ? "（ほかに運賃不明の区間あり）" : ""}`,
    `歩いた ${meters(t.walkMeters)}`,
    `待った ${minutes(t.waitMinutes)}`,
  ];
  return (
    <div className={`outcome${byFamily || choice === "taxi" ? " outcome--helped" : ""}`}>
      <p className="outcome__title">{choice === "move" ? "時刻表に合わせて、ひとりで行ける！" : choice === "taxi" ? "タクシーで行けた" : byFamily ? "家族の車で行けた" : "ひとりで行けた！"}</p>
      {choice === "move" && stage.move && (
        <p>
          {WEEKDAY_TEXT[stage.move.weekday]}曜の{hhmm(stage.move.leaves_home_at)}に家を出て、{stage.move.place_name}へ。{hhmm(stage.move.back_home_at)}に帰ります。
        </p>
      )}
      <ul>
        {facts.map((f) => (
          <li key={f}>{f}</li>
        ))}
      </ul>
    </div>
  );
}

export function WeekPlay({
  request,
  response,
  legs,
  onFinish,
  onQuit,
}: {
  request: RehearsalRequest;
  response: Response;
  legs: Map<string, Leg>;
  onFinish: (tally: Tally) => void;
  /** 途中でやめて、結果だけを見る */
  onQuit: () => void;
}) {
  const stages = useMemo(() => buildStages(request, response, legs), [request, response, legs]);
  const [at, setAt] = useState(0);
  const [stepAt, setStepAt] = useState(0);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [auto, setAuto] = useState(() => !reducedMotion());
  const heading = useRef<HTMLHeadingElement>(null);

  const stage = stages[at];
  const choice = stage?.kind === "visit" ? (choices[stage.key] ?? null) : null;
  const deciding = stage?.kind === "visit" && stage.gap !== null && choice === null;
  const steps = useMemo(() => (stage?.kind === "visit" && !deciding ? stepsFor(stage, choice, legs) : []), [stage, deciding, choice, legs]);
  const step = steps[stepAt];
  const playing = stage?.kind === "visit" && !deciding && step !== undefined;
  const lastStage = at >= stages.length - 1;
  const following = stages[at + 1];
  const sameDay = stage?.kind === "visit" && following?.kind === "visit" && following.day.date === stage.day.date;

  // 場面が変わったら、いつも上から見せる（読み上げは見出しから）
  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo({ top: 0 });
  }, [at, choice]);
  useEffect(() => {
    if (!auto || !playing) return;
    const timer = window.setTimeout(() => setStepAt((n) => n + 1), STEP_MS);
    return () => window.clearTimeout(timer);
  }, [auto, playing, stepAt]);

  // 通り過ぎた場面と、いま終わった場面までの合計
  const done = stages.slice(0, playing || deciding ? at : at + 1);
  const tally = tallyOf(done, choices);

  const nextStage = () => {
    if (lastStage) return onFinish(tallyOf(stages, choices));
    setAt(at + 1);
    setStepAt(0);
  };
  if (!stage) return null;

  const minute = step ? step.start : stage.kind === "visit" ? minuteOfDay(stage.visit.errand_start) : NOON;
  const title =
    stage.kind === "rest"
      ? `${stage.weekdays.map((d) => WEEKDAY_TEXT[d]).join("・")}曜日`
      : stage.kind === "closed"
        ? `${WEEKDAY_TEXT[stage.weekday]}曜日：${CATEGORY_TEXT[stage.category]}`
        : `${WEEKDAY_TEXT[stage.day.weekday]}曜日：${CATEGORY_TEXT[stage.visit.category]}`;
  const scene = step ? sceneOf(step, legs) : { kind: (deciding ? "worry" : "home") as SceneKind, sign: "" };
  const category = stage.kind === "visit" ? stage.visit.category : "other";

  return (
    <div className={`play${deciding ? " play--deciding" : ""}`}>
      <DayStrip stages={stages} at={at} />
      <Meter tally={tally} />
      <h2 className="play__title" ref={heading} tabIndex={-1}>
        {title}
        {stage.kind === "visit" && <small>{monthDay(stage.day.date)}{stage.visit.status === "FAMILY" ? "" : "の時刻表"}・{stage.visit.place_name}</small>}
      </h2>
      <div className="play__stage">
        <Scene kind={scene.kind} sign={scene.sign} minute={minute} category={category} label={step?.message ?? title} />
        {/* 家族の車の時間は計算していないので、時刻は出さない */}
        {step && step.kind !== "family" && <span className="play__clock">{clockText(Math.floor(step.start))}</span>}
      </div>

      <div className="play__talk" aria-live="polite">
        {playing && <p className="play__message">{step.message}</p>}
        {stage.kind === "rest" && <p className="play__message">予定のない日。家でゆっくり過ごします。</p>}
        {stage.kind === "closed" && (
          <p className="play__message">
            {stage.placeName ?? CATEGORY_TEXT[stage.category]}は、この曜日・時刻には開いていません。予定を変えると行けることがあります。
          </p>
        )}
        {stage.kind === "visit" && !playing && !deciding && (
          <>
            <Outcome stage={stage} choice={choice} />
            {choice !== "skip" && mayBeClosed(stage.visit.category, stage.day.weekday) && <p className="hint">{MSG_MAY_BE_CLOSED}</p>}
          </>
        )}
      </div>
      {deciding && (
        <Decide
          stage={stage}
          onChoose={(c) => {
            setChoices({ ...choices, [stage.key]: c });
            setStepAt(0);
          }}
        />
      )}
      {playing && (
        <div className="play__dots" aria-hidden="true">
          {steps.map((s, i) => (
            <span key={`${s.start}-${s.kind}-${i}`} className={i <= stepAt ? "is-on" : ""} />
          ))}
        </div>
      )}
      {playing && (
        <button type="button" className="link-button play__auto" aria-pressed={auto} onClick={() => setAuto(!auto)}>
          {auto ? "止める" : "自動で進める"}
        </button>
      )}

      <div className="bottom-bar">
        <button type="button" className="button button--quiet" onClick={onQuit}>
          結果だけ見る
        </button>
        {!deciding && (
          <button type="button" className="button button--primary button--grow" onClick={() => (playing ? setStepAt(stepAt + 1) : nextStage())}>
            {playing ? "つぎへ" : lastStage ? "結果を見る" : sameDay ? "つぎの用事へ" : "つぎの日へ"}
          </button>
        )}
      </div>
    </div>
  );
}
