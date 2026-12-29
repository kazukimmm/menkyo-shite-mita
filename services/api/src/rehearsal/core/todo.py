"""「やること」：使える支援と申請方法、代わりの行き先の提案。"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from rehearsal.core.support import (
    HALF_FARE_PERCENT,
    Eligibility,
    EligibilityResult,
    HomeArea,
    procedure_count,
    relevance,
)
from rehearsal.domain import PlaceCategory, SupportRule, SupportType
from rehearsal.domain.region import OnDemandService
from rehearsal.domain.rehearsal import TodoItem, TodoKind
from rehearsal.domain.support import ValueUnit

CATEGORY_LABELS: dict[PlaceCategory, str] = {
    PlaceCategory.HOSPITAL: "病院",
    PlaceCategory.CLINIC: "診療所",
    PlaceCategory.SUPERMARKET: "買い物",
    PlaceCategory.CITY_OFFICE: "役場",
    PlaceCategory.PHARMACY: "薬局",
    PlaceCategory.COMMUNITY_CENTER: "市民センター・公民館",
    PlaceCategory.SENIOR_CENTER: "老人福祉センター",
    PlaceCategory.OTHER: "用事",
}
WEEKDAY_LABELS = "月火水木金土日"


def support_label(rule: SupportRule) -> str:
    v = rule.value_min
    match rule.type:
        case SupportType.HALF_FARE:
            return "運賃の半額"
        case SupportType.PERCENT_OFF if v is not None:
            return f"運賃の{v:g}%引き"
        case SupportType.FULL_EXEMPTION:
            return "運賃の無料化"
        case SupportType.PASS_DISCOUNT:
            return "定期券・フリーパスの割引"
        case SupportType.SPECIAL_FARE if v is not None and rule.value_unit is ValueUnit.PERCENT:
            return f"特別な運賃・切符（約{v:g}%引き）"
        case SupportType.SPECIAL_FARE if v is not None:
            return f"1回{v:,.0f}円の特別運賃"
        case SupportType.ANNUAL_VOUCHER if v is not None:
            return f"年{v:,.0f}円分の利用券"
        case SupportType.ONE_TIME_VOUCHER if v is not None and rule.value_unit is ValueUnit.YEN:
            return f"利用券（1回だけ・{v:,.0f}円分）"
        case SupportType.ONE_TIME_VOUCHER:
            return "利用券（1回）"
        case SupportType.TICKET:
            return "回数券"
        case SupportType.FEE_SUBSIDY:
            return "手数料の補助"
        case _:
            return "支援"


def apply_title(rule: SupportRule) -> str:
    """「やること」の見出し。定期券の割引は、買える割引として書く（費用には入れていない）。"""
    v = rule.value_min
    if rule.type is SupportType.PASS_DISCOUNT and v and rule.value_unit is ValueUnit.PERCENT:
        cheaper = "半額" if v == HALF_FARE_PERCENT else f"{v:g}%引き"
        return f"{rule.provider}の定期券が{cheaper}で買える"
    return f"{rule.provider}の{support_label(rule)}を申請する"


@dataclass(frozen=True)
class Alternative:
    """赤の日がある用事について、緑の日が多い別の行き先。"""

    errand_id: str
    category: PlaceCategory
    current_place_name: str
    place_id: str
    place_name: str
    green_days: list[date]


def build_todo(
    eligibility: Sequence[tuple[SupportRule, EligibilityResult]],
    savings_yen: Mapping[str, int],
    alternatives: Sequence[Alternative],
    *,
    home: HomeArea,
    used_agency_ids: Collection[str],
    on_demand: Sequence[OnDemandService] = (),
) -> list[TodoItem]:
    """この人に関わる支援だけを、費用が下がる順 → 手続きが少ない順に並べる。

    画面は先頭の数件だけを出し、残りは折りたたむ。
    """
    # 行けない用事がある人には、まずこれ（計算に入っていないだけで、行けるかもしれない）
    todo = [
        TodoItem(
            kind=TodoKind.CHECK_ON_DEMAND,
            title=f"{s.name}が使えるか確かめる",
            detail=f"走っている地域：{s.areas}。{s.how_to_use}。問い合わせ：{s.contact}",
            reason="この計算には入っていない乗り物で、行ける用事があるかもしれないため",
            source_url=s.source_url,
        )
        for s in on_demand
    ]
    usable = [
        (rule, result, reason)
        for rule, result in eligibility
        if result.status is not Eligibility.INELIGIBLE
        and (reason := relevance(rule, home, used_agency_ids)) is not None
    ]
    usable.sort(key=lambda x: (-savings_yen.get(x[0].support_id, 0), procedure_count(x[0], x[1])))
    if any(r.conditions.needs_driving_history_certificate for r, _, _ in usable):
        todo.append(
            TodoItem(
                kind=TodoKind.GET_CERTIFICATE,
                title="運転経歴証明書を受け取る",
                detail="下の支援の申請や利用のときに見せる。免許を返すときに一緒に申請できる",
                reason="下の支援を使うのに要るため",
            )
        )
    for rule, result, reason in usable:
        if result.status is Eligibility.ELIGIBLE:
            kind, title = TodoKind.APPLY_SUPPORT, apply_title(rule)
            details = [rule.how_to_apply] if rule.how_to_apply else []
            saving = savings_yen.get(rule.support_id, 0)
            if saving > 0:
                details.append(f"この1週間の使い方で、約{saving:,}円安くなる")
        else:
            kind = TodoKind.CHECK_SUPPORT
            title = f"{rule.provider}の{support_label(rule)}が使えるか確かめる"
            details = result.reasons
        todo.append(
            TodoItem(
                kind=kind,
                title=title,
                detail="。".join(details),
                reason=reason,
                needs_review=rule.needs_review,
                support_id=rule.support_id,
                source_url=rule.source_url,
            )
        )
    for alt in alternatives:
        days = "・".join(WEEKDAY_LABELS[d.weekday()] for d in alt.green_days)
        todo.append(
            TodoItem(
                kind=TodoKind.ALTERNATIVE_PLACE,
                title=f"{CATEGORY_LABELS[alt.category]}は「{alt.place_name}」なら公共交通で行ける",
                detail=(
                    f"いまの「{alt.current_place_name}」は公共交通で行けない日がある。"
                    f"「{alt.place_name}」は {days} が緑"
                ),
                reason="いまの行き先に、公共交通で行けない日があるため",
                errand_id=alt.errand_id,
                place_id=alt.place_id,
            )
        )
    return todo
