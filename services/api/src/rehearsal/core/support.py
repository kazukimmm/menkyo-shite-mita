"""返納支援ルールの絞り込み・条件の判定・割引の適用（純粋な関数）。

- 市町村のルールに、県全域のルール（prefecture_wide_code）を合わせて返す
- needs_review=true（内容を確認中）のルールは「やること」に出すだけで、金額の計算に使わない
- type が unknown と fee_subsidy のルールは費用の計算に使わない
- 条件（年齢・居住）を判定する。運転経歴証明書が要る条件は「返納のときに受け取る」として満たす
- 使える場所を判定する（docs/open-questions.md #50）
  - バス・電車：対象の事業者（agency_ids）が一致する区間だけ。空なら効かせない
  - タクシー：乗る場所か降りる場所が使える市町村（applies_in_municipalities）にある区間だけ。
    空なら効かせない
- 割引：percent_off・half_fare・full_exemption（無料）・special_fare（割引率のもの）は区間ごと、
  annual_voucher は対象の区間の1週間の額から、1週間分に割った額（年額×7÷365）を引く
- 1週間の移動費に入れない：one_time_voucher・ticket（1回だけの補助として別に出す）、
  pass_discount（定期券の値段のデータが無い）
"""

from __future__ import annotations

import math
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

from rehearsal.domain import Leg, LegMode
from rehearsal.domain.rehearsal import CostCategory, OneTimeSupport, SupportUse
from rehearsal.domain.support import (
    TRANSIT_SUPPORT_MODES,
    SupportRule,
    SupportType,
    TransportMode,
    ValueUnit,
)

MSG_EMPTY_TABLE = "支援ルール0件（未入力）"
MSG_NONE_FOR_MUNICIPALITY = "この市町村の支援ルールは0件"
MSG_NEEDS_REVIEW = "内容を確認中のため、金額の計算に使っていない支援"
MSG_NOT_FOR_COST = "費用の計算に使わない支援あり（unknown・fee_subsidy）"


def rules_for_municipality(
    rules: Iterable[SupportRule], municipality_code: str, prefecture_wide_code: str
) -> list[SupportRule]:
    """市町村のルールと県全域のルール（市町村の分が先）。"""
    own = [r for r in rules if r.municipality_code == municipality_code]
    wide = [
        r
        for r in rules
        if r.municipality_code == prefecture_wide_code and municipality_code != prefecture_wide_code
    ]
    return own + wide


@dataclass(frozen=True)
class SupportSummary:
    rules: list[SupportRule]
    cost_rules: list[SupportRule]  # 費用の計算に使うもの
    needs_review: bool
    assumptions: list[str] = field(default_factory=list)


def summarize_support_rules(rules: list[SupportRule], *, table_is_empty: bool) -> SupportSummary:
    """結果の前提（assumptions）に出す文と、費用の計算に使うルールを決める。"""
    assumptions: list[str] = []
    if table_is_empty:
        assumptions.append(MSG_EMPTY_TABLE)
    elif not rules:
        assumptions.append(MSG_NONE_FOR_MUNICIPALITY)

    review = [r.support_id for r in rules if r.needs_review]
    if review:
        assumptions.append(f"{MSG_NEEDS_REVIEW}：{', '.join(review)}")

    excluded = [r.support_id for r in rules if not r.usable_for_cost]
    if excluded:
        assumptions.append(f"{MSG_NOT_FOR_COST}：{', '.join(excluded)}")

    return SupportSummary(
        rules=rules,
        cost_rules=[r for r in rules if r.usable_for_cost and not r.needs_review],
        needs_review=bool(review),
        assumptions=assumptions,
    )


# --- 条件の判定 ---


class Eligibility(StrEnum):
    ELIGIBLE = "eligible"
    INELIGIBLE = "ineligible"
    UNKNOWN = "unknown"  # 条件が合うか分からない（確かめる）


@dataclass(frozen=True)
class EligibilityResult:
    status: Eligibility
    reasons: list[str] = field(default_factory=list)


def check_eligibility(
    rule: SupportRule,
    *,
    age_range: tuple[int, int | None],
    home_municipality_code: str | None,
    prefecture_wide_code: str,
) -> EligibilityResult:
    """年齢（区分の下限と上限）と居住の条件を判定する。"""
    ineligible: list[str] = []
    unknown: list[str] = []
    cond = rule.conditions
    if cond.min_age is not None:
        low, high = age_range
        if high is not None and high < cond.min_age:
            ineligible.append(f"{cond.min_age}歳以上が対象")
        elif low < cond.min_age:
            unknown.append(f"{cond.min_age}歳以上が対象（年齢を確かめる）")
    if cond.residence_required:
        if home_municipality_code is None:
            unknown.append("住んでいる市町村が分からない")
        elif rule.municipality_code not in (home_municipality_code, prefecture_wide_code):
            ineligible.append("住んでいる市町村の支援ではない")
        elif (
            # 県の一覧にあっても、住んでいる市町村が限られている支援（警察署の管内など）
            rule.municipality_code == prefecture_wide_code
            and rule.applies_in_municipalities
            and not {home_municipality_code, prefecture_wide_code}
            & set(rule.applies_in_municipalities)
        ):
            ineligible.append("対象の市町村に住んでいない")
    if ineligible:
        return EligibilityResult(Eligibility.INELIGIBLE, ineligible + unknown)
    if unknown:
        return EligibilityResult(Eligibility.UNKNOWN, unknown)
    return EligibilityResult(Eligibility.ELIGIBLE)


# --- 割引 ---

LEG_TRANSPORT: dict[LegMode, TransportMode] = {
    LegMode.BUS: TransportMode.BUS,
    LegMode.RAIL: TransportMode.TRAIN,
    LegMode.TRAM: TransportMode.TRAM,
    LegMode.FERRY: TransportMode.FERRY,
    LegMode.TAXI: TransportMode.TAXI,
}
PER_LEG_TYPES = frozenset({SupportType.PERCENT_OFF, SupportType.SPECIAL_FARE})
ONE_TIME_TYPES = frozenset({SupportType.ONE_TIME_VOUCHER, SupportType.TICKET})
HALF_FARE_PERCENT = 50.0
FULL_PERCENT = 100.0
DAYS_PER_YEAR = 365
DAYS_IN_WEEK = 7


def leg_category(leg: Leg) -> CostCategory:
    return CostCategory.TAXI if leg.mode is LegMode.TAXI else CostCategory.TRANSIT


def fare_pieces(leg: Leg) -> list[Leg]:
    """割引を考える単位に分けた区間。会社をまたぐ列車は会社ごと、ほかはそのまま。

    仮: 特急料金には割引を使わない（事業者の無い区間として分ける。docs/open-questions.md #87）
    """
    if not leg.fare_parts:
        return [leg]
    out = []
    for part in leg.fare_parts:
        out.append(
            leg.model_copy(
                update={"agency_id": part.agency_id, "fare_yen": part.fare_yen, "fare_parts": []}
            )
        )
        if part.express_fee_yen:
            out.append(
                leg.model_copy(
                    update={"agency_id": None, "fare_yen": part.express_fee_yen, "fare_parts": []}
                )
            )
    return out


def rule_covers_leg(rule: SupportRule, leg: Leg) -> bool:
    """その区間で使える支援か。乗り物が合い、
    バス・電車は対象の事業者、タクシーは使える市町村で乗るか降りるもの。空なら使えない。"""
    mode = LEG_TRANSPORT.get(leg.mode)
    if mode is None or mode not in rule.modes:
        return False
    if leg.mode is LegMode.TAXI:
        ends = {leg.from_municipality_code, leg.to_municipality_code}
        return any(code in ends for code in rule.applies_in_municipalities)
    return leg.agency_id is not None and leg.agency_id in rule.agency_ids


def discount_percent(rule: SupportRule) -> float | None:
    """区間ごとの割引率（%）。区間ごとの割引でなければ None。
    値に幅があるときは小さい方（仮：控えめに見積もる）。"""
    if rule.type is SupportType.HALF_FARE:
        return HALF_FARE_PERCENT
    if rule.type is SupportType.FULL_EXEMPTION:
        return FULL_PERCENT  # 無料（値の欄は見ない）
    if (
        rule.type in PER_LEG_TYPES
        and rule.value_unit is ValueUnit.PERCENT
        and rule.value_min is not None
    ):
        return min(max(rule.value_min, 0.0), FULL_PERCENT)
    return None


def discounted_fare(fare: int, percent: float, round_unit: int) -> int:
    """割引後の運賃。round_unit 円単位で切り上げ、元の運賃を超えない（仮）。"""
    raw = fare * (FULL_PERCENT - percent) / FULL_PERCENT
    return max(0, min(fare, math.ceil(raw / round_unit - 1e-9) * round_unit))


def best_leg_fare(
    leg: Leg, fare: int, rules: Iterable[SupportRule], round_unit: int
) -> tuple[int, str | None]:
    """いちばん安くなる区間ごとの割引を1つだけ使う（重ねない。仮）。"""
    best, used = fare, None
    for rule in rules:
        percent = discount_percent(rule)
        if percent is None or not rule_covers_leg(rule, leg):
            continue
        value = discounted_fare(fare, percent, round_unit)
        if value < best:
            best, used = value, rule.support_id
    return best, used


def weekly_voucher_yen(rule: SupportRule) -> float | None:
    """年間の利用券の1週間分の額（年額×7÷365）。利用券でなければ None。

    仮：1年でまんべんなく使うとみなす（docs/open-questions.md #24）。
    """
    if (
        rule.type is SupportType.ANNUAL_VOUCHER
        and rule.value_unit is ValueUnit.YEN
        and rule.value_min is not None
    ):
        return max(rule.value_min, 0.0) * DAYS_IN_WEEK / DAYS_PER_YEAR
    return None


MSG_UNSCOPED = (
    "対象の事業者（GTFS の agency_id）か使える地域が決まっていないので、費用に入れていない支援"
)


def missing_scope(rule: SupportRule) -> list[str]:
    """使える場所が決まっていない乗り物と、その理由。"""
    out = []
    if TRANSIT_SUPPORT_MODES & set(rule.modes) and not rule.agency_ids:
        out.append("対象の事業者が決まっていない")
    if TransportMode.TAXI in rule.modes and not rule.applies_in_municipalities:
        out.append("使える地域が決まっていない")
    return out


def not_in_week_cost_reason(rule: SupportRule) -> str | None:
    """種類のせいで1週間の移動費に入れない理由。入れる種類なら None。"""
    match rule.type:
        case SupportType.FEE_SUBSIDY:
            return "手数料の補助で、運賃には効かない"
        case SupportType.UNKNOWN:
            return "支援の内容が分からない"
        case SupportType.ONE_TIME_VOUCHER | SupportType.TICKET:
            return "1回だけの券やチケットなので、1週間の費用には入れない"
        case SupportType.PASS_DISCOUNT:
            return "定期券の割引で、定期券の値段のデータが無い"
        case _ if rule.needs_review:
            return "内容を確認中"
        case _:
            return None if applies_to_cost(rule) else "割引率か金額が分からない"


def support_uses(
    eligibility: Sequence[tuple[SupportRule, EligibilityResult]],
    legs: Sequence[Leg],
    used_ids: Collection[str],
) -> list[SupportUse]:
    """支援ごとに、1週間の移動費に使ったか・使わなかった理由。legs は費用に数えた区間。"""
    out = []
    for rule, result in eligibility:
        reason = _unused_reason(rule, result, legs)
        used = rule.support_id in used_ids
        out.append(SupportUse(support_id=rule.support_id, used=used, reason="" if used else reason))
    return out


def _unused_reason(rule: SupportRule, result: EligibilityResult, legs: Sequence[Leg]) -> str:
    if result.status is Eligibility.INELIGIBLE:
        return "条件に合わない：" + "・".join(result.reasons)
    if result.status is Eligibility.UNKNOWN:
        return "条件に合うか確かめる：" + "・".join(result.reasons)
    by_type = not_in_week_cost_reason(rule)
    if by_type:
        return by_type
    if any(rule_covers_leg(rule, leg) for leg in legs):
        return "使える区間はあるが、ほかの支援のほうが安いか、安くならない"
    missing = missing_scope(rule)
    if missing:
        return "・".join(missing)
    if any(LEG_TRANSPORT.get(leg.mode) in rule.modes for leg in legs):
        return "この1週間に、対象の事業者や地域の区間が無い"
    return "この1週間に、対象の乗り物を使わない"


def one_time_supports(
    eligibility: Sequence[tuple[SupportRule, EligibilityResult]], home_municipality_code: str | None
) -> list[OneTimeSupport]:
    """1回だけもらえる補助。住んでいる市町村で使えると分かり、金額（円）が分かるものだけ。

    金額に幅があるときは小さい方（仮：控えめに見積もる）。
    """
    out = []
    for rule, result in eligibility:
        here = home_municipality_code is not None and (
            rule.municipality_code == home_municipality_code
            or home_municipality_code in rule.applies_in_municipalities
        )
        if (
            result.status is Eligibility.ELIGIBLE
            and not rule.needs_review
            and rule.type in ONE_TIME_TYPES
            and here
            and rule.value_unit is ValueUnit.YEN
            and rule.value_min is not None
            and rule.value_min >= 1
        ):
            out.append(OneTimeSupport(support_id=rule.support_id, amount_yen=int(rule.value_min)))
    return out


def applies_to_cost(rule: SupportRule) -> bool:
    """費用の計算で使うか（内容を確かめた、区間ごとの割引か年間の利用券）。"""
    return (
        rule.usable_for_cost
        and not rule.needs_review
        and (discount_percent(rule) is not None or weekly_voucher_yen(rule) is not None)
    )


# --- 「返す前にやること」に出す支援 ---


@dataclass(frozen=True)
class HomeArea:
    """住んでいる場所（「なぜこれが出たか」の文にも使う）。"""

    municipality_code: str | None
    municipality_name: str
    prefecture_wide_code: str
    prefecture_name: str


def _prefecture_wide(rule: SupportRule, home: HomeArea) -> bool:
    """県全体の支援か。

    県の一覧（prefecture_wide_code の行）には、ほかの町のタクシー会社やバス会社だけの割引も
    載っている。
    場所や事業者を選ばない支援（手数料の補助など）と、使える地域に県全域と書かれた支援だけを
    県全体とみなす。仮: docs/open-questions.md #68
    """
    if rule.municipality_code != home.prefecture_wide_code:
        return False
    if home.prefecture_wide_code in rule.applies_in_municipalities:
        return True
    return not rule.applies_in_municipalities and set(rule.modes) <= {TransportMode.OTHER}


def relevance(rule: SupportRule, home: HomeArea, used_agency_ids: Collection[str]) -> str | None:
    """この人に関わる支援なら、その理由（画面に出す1行）。関わらなければ None。

    (a) 住んでいる市町村の支援（県の一覧のうち、その市町村で使えるものと県全体のものを含む）
    (b) 結果の経路で実際に使う事業者の支援
    """
    code = home.municipality_code
    if code is not None and (
        rule.municipality_code == code or code in rule.applies_in_municipalities
    ):
        return f"{home.municipality_name}にお住まいのため"
    if _prefecture_wide(rule, home):
        return f"{home.prefecture_name}にお住まいのため"
    if set(rule.agency_ids) & set(used_agency_ids):
        return f"{rule.provider}を使う経路のため"
    return None


# 見せるだけで使える支援（申請の手続きが要らない）
SHOW_ONLY = "提示"
PROCEDURE_WORDS = ("申請", "手続", "登録", "窓口", "受け取", "提出")


def procedure_count(rule: SupportRule, result: EligibilityResult) -> int:
    """使うまでの手続きの数の目安（やることを並べるため）。仮: docs/open-questions.md #68"""
    how = rule.how_to_apply
    show_only = SHOW_ONLY in how and not any(w in how for w in PROCEDURE_WORDS)
    return (
        int(bool(rule.conditions.needs_driving_history_certificate))
        + int(not show_only)
        + int(result.status is Eligibility.UNKNOWN)
        + int(rule.needs_review)
    )
