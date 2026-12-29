// 画面に出す言葉の対応表（理由コード → 文章、状態 → 文字と記号、種類・曜日の名前）。
// 色だけに頼らないよう、状態は必ず「行ける／タクシー／行けない」の文字と記号で出す。

import type { components } from "./api/schema.gen";

type S = components["schemas"];
export type Status = S["Status"];
export type ReasonCode = S["ReasonCode"];
export type PlaceCategory = S["PlaceCategory"];
export type Weekday = S["Weekday"];
export type TravelBy = S["TravelBy"];

/** 理由コード → 本人と家族に向けた文章 */
export const REASON_TEXT: Record<ReasonCode, string> = {
  NO_RETURN_TRIP: "帰りのバスや列車が、帰ってきたい時刻までにありません",
  TOO_STEEP: "途中に急な坂があり、避けると歩いて行けません",
  TOO_FAR_WALK: "バス停や駅まで（またはそこから）歩く距離が長すぎます",
  NO_SERVICE_THAT_DAY: "この曜日はバスや列車が走っていません",
  NO_OUTBOUND_TRIP: "行きのバスや列車が、用事の時間に合いません",
  PLACE_CLOSED: "この日は行き先がお休みです",
};

export function reasonsText(reasons: ReasonCode[]): string {
  return reasons.map((r) => REASON_TEXT[r]).join("。");
}

export interface StatusLabel {
  /** 短い文字（色と一緒に必ず出す） */
  text: string;
  /** 記号 */
  mark: string;
  /** 少し長い説明 */
  detail: string;
  color: string;
  background: string;
}

// 白地・淡い地に対して WCAG AA（4.5:1 以上）になる色
export const STATUS_LABEL: Record<Status, StatusLabel> = {
  GREEN: {
    text: "行ける",
    mark: "○",
    detail: "行きも帰りもバスや列車と歩きで行ける",
    color: "#14632b",
    background: "#e3f4e8",
  },
  YELLOW: {
    text: "タクシー",
    mark: "△",
    detail: "片道だけバスや列車で行ける（もう片道はタクシー）",
    color: "#7a4d00",
    background: "#fdf0cf",
  },
  FAMILY: {
    text: "家族の車",
    mark: "○",
    detail: "家族が送れる日なので、行きも帰りも家族の車",
    color: "#1f4e79",
    background: "#e2edf8",
  },
  RED: {
    text: "行けない",
    mark: "×",
    detail: "行きも帰りもバスや列車では行けない（タクシー）",
    color: "#a3121a",
    background: "#fbe3e4",
  },
};

export const TRAVEL_BY_TEXT: Record<TravelBy, string> = {
  transit: "バスや列車と歩き",
  family: "家族の車",
  taxi: "タクシー",
};

export const CATEGORY_TEXT: Record<PlaceCategory, string> = {
  hospital: "病院",
  clinic: "診療所",
  supermarket: "買い物",
  city_office: "役場",
  pharmacy: "薬局",
  community_center: "市民センター・公民館",
  senior_center: "老人福祉センター",
  other: "その他の用事",
};

/** 土日は休みの所が多い行き先。営業時間のデータが無い所は開いているとみなして計算するので、確かめるように書く */
export function mayBeClosed(category: PlaceCategory, weekday: Weekday): boolean {
  return (weekday === "sat" || weekday === "sun") && category !== "supermarket" && category !== "other";
}
export const MSG_MAY_BE_CLOSED = "土日は休みの所が多いので、開いているか確かめてください。";

export const WEEKDAY_TEXT: Record<Weekday, string> = {
  mon: "月",
  tue: "火",
  wed: "水",
  thu: "木",
  fri: "金",
  sat: "土",
  sun: "日",
};

export const WEEKDAYS: Weekday[] = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
