"""1週間に払う費用。支援なし・支援ありの両方と、内訳を出す。

- 予定に入れた1週間の運賃を、そのまま足す。月には直さない
  （毎週同じ用事があるとは限らないので、何倍かしても実際の月の額にならない）
- 内訳は「バス・電車（transit）」と「タクシー（taxi）」。
  各項目に、その金額を生んだ区間の ID を付ける
- 支援あり：区間ごとの割引を使ってから、年間の利用券（1週間分に割った額）を、その券が使える区間の
  額から引く（タクシー → バス・電車の順）。0円未満にしない
- 運賃が分からない区間は 0 円とせず、どの額にも入れない。fare_unknown_leg_ids に並べる
  （結果に「運賃不明」と出す。分かる区間だけの額なので、実際の費用はこれより高い）
"""

from __future__ import annotations

from collections.abc import Sequence

from rehearsal.core.support import (
    best_leg_fare,
    fare_pieces,
    leg_category,
    rule_covers_leg,
    weekly_voucher_yen,
)
from rehearsal.domain import Leg, LegMode, SupportRule
from rehearsal.domain.rehearsal import (
    CostBreakdown,
    CostCategory,
    CostItem,
    SupportSaving,
    VoucherUse,
    WeekCost,
)

CATEGORIES: tuple[CostCategory, ...] = (CostCategory.TRANSIT, CostCategory.TAXI)
# 利用券を使う順（仮：タクシーを先に）
VOUCHER_ORDER: tuple[CostCategory, ...] = (CostCategory.TAXI, CostCategory.TRANSIT)
# 区間の ID と、その中の何番目の会社の分か
type PieceKey = tuple[str, int]


def _breakdown(
    amounts: dict[CostCategory, int],
    leg_ids: dict[CostCategory, list[str]],
    vouchers: list[VoucherUse],
) -> CostBreakdown:
    items = [
        CostItem(category=c, amount_yen=max(0, amounts[c]), leg_ids=leg_ids[c]) for c in CATEGORIES
    ]
    total = sum(i.amount_yen for i in items) - sum(v.amount_yen for v in vouchers)
    return CostBreakdown(total_yen=max(0, total), items=items, vouchers=vouchers)


def week_cost(
    legs: Sequence[Leg],
    rules: Sequence[SupportRule],
    *,
    round_unit_yen: int,
) -> WeekCost:
    """legs は1週間の予定で乗る区間すべて。rules は使える（条件に合う）支援だけを渡す。

    種類ごとの支援なしの額 → 支援ごとの割引額 → 利用券の順に差し引く。
    そのため「支援なしの合計 − 支援ごとの割引の合計 ＝ 支援ありの合計」が円単位で合う。
    """
    base = dict.fromkeys(CATEGORIES, 0)
    leg_ids: dict[CostCategory, list[str]] = {c: [] for c in CATEGORIES}
    per_leg: dict[tuple[str, CostCategory], int] = {}
    per_leg_ids: dict[tuple[str, CostCategory], list[str]] = {}
    unknown: list[str] = []
    # 区間（会社をまたぐ列車は会社ごと）の、割引後の額（利用券で払える残り）
    pieces: dict[PieceKey, Leg] = {}
    payable: dict[PieceKey, float] = {}

    for leg in legs:
        if leg.mode is LegMode.WALK:
            continue
        if leg.fare_yen is None:
            if leg.id not in unknown:
                unknown.append(leg.id)
            continue
        category = leg_category(leg)
        for number, piece in enumerate(fare_pieces(leg)):
            fare = max(0, piece.fare_yen or 0)
            if fare == 0:
                continue
            cheaper, rule_id = best_leg_fare(piece, fare, rules, round_unit_yen)
            base[category] += fare
            at = (leg.id, number)
            pieces[at] = piece
            payable[at] = payable.get(at, 0.0) + cheaper
            if leg.id not in leg_ids[category]:
                leg_ids[category].append(leg.id)
            if rule_id is not None and cheaper < fare:
                key = (rule_id, category)
                per_leg[key] = per_leg.get(key, 0) + (fare - cheaper)
                ids = per_leg_ids.setdefault(key, [])
                if leg.id not in ids:
                    ids.append(leg.id)

    remaining = dict(base)
    support_items: list[SupportSaving] = []
    # 区間ごとの割引（支援の並び順に、その種類の額を超えないように）
    for rule in rules:
        for category in CATEGORIES:
            key = (rule.support_id, category)
            amount = min(per_leg.get(key, 0), remaining[category])
            if amount <= 0:
                continue
            remaining[category] -= amount
            support_items.append(
                SupportSaving(
                    support_id=rule.support_id,
                    category=category,
                    amount_yen=amount,
                    leg_ids=per_leg_ids[key],
                )
            )
    discounted = dict(remaining)

    # 年間の利用券：使える区間の、割引後の額から引く（その額を超えない。円未満は切り捨て）
    vouchers: list[VoucherUse] = []
    for rule in rules:
        left = weekly_voucher_yen(rule)
        if left is None:
            continue
        for category in VOUCHER_ORDER:
            covered = [
                at
                for at, piece in pieces.items()
                if leg_category(piece) is category and rule_covers_leg(rule, piece)
            ]
            limit = round(sum(payable[i] for i in covered))
            used = int(min(left, remaining[category], limit))
            if used <= 0:
                continue
            paid = float(used)
            for at in covered:
                part = min(paid, payable[at])
                payable[at] -= part
                paid -= part
            vouchers.append(
                VoucherUse(support_id=rule.support_id, category=category, amount_yen=used)
            )
            support_items.append(
                SupportSaving(
                    support_id=rule.support_id,
                    category=category,
                    amount_yen=used,
                    leg_ids=list(dict.fromkeys(leg_id for leg_id, _ in covered)),
                )
            )
            remaining[category] -= used
            left -= used

    savings: dict[str, int] = {}
    for item in support_items:
        savings[item.support_id] = savings.get(item.support_id, 0) + item.amount_yen
    return WeekCost(
        without_support=_breakdown(base, leg_ids, []),
        with_support=_breakdown(discounted, leg_ids, vouchers),
        applied_support_ids=[r.support_id for r in rules if r.support_id in savings],
        savings_yen=savings,
        support_items=support_items,
        fare_unknown_leg_ids=unknown,
    )
