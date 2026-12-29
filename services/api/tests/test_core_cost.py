from __future__ import annotations

from rehearsal.core.cost import week_cost
from rehearsal.domain import Leg
from rehearsal.domain.rehearsal import CostCategory, WeekCost
from rehearsal_testkit import at, bus, rule, taxi, walk

HALF = rule("half")
TAXI_VOUCHER = rule(
    "voucher",
    type="annual_voucher",
    value_unit="yen",
    value_min=36500,
    value_max=36500,
    modes=["taxi"],
)


def cost(legs: list[Leg], rules: list = []) -> WeekCost:  # type: ignore[type-arg]  # noqa: B006
    return week_cost(legs, rules, round_unit_yen=10)


def items(breakdown: object) -> dict[CostCategory, tuple[int, list[str]]]:
    return {i.category: (i.amount_yen, i.leg_ids) for i in breakdown.items}  # type: ignore[attr-defined]


def test_the_week_is_just_added_up_with_leg_ids() -> None:
    b = bus(at(9), at(9, 20), fare=200, leg_id="b1")
    t = taxi("t1", fare=1400)
    w = walk(at(9), at(9, 1), leg_id="w1")
    result = cost([b, b.model_copy(update={"id": "b2"}), t, w])
    plain = items(result.without_support)
    # 乗った分をそのまま足す（月に直さない）
    assert plain[CostCategory.TRANSIT] == (400, ["b1", "b2"])
    assert plain[CostCategory.TAXI] == (1400, ["t1"])
    assert result.without_support.total_yen == 1800
    assert result.with_support == result.without_support  # 支援なし
    assert result.applied_support_ids == []


def test_per_leg_discount_and_savings() -> None:
    b = bus(at(9), at(9, 20), fare=200, leg_id="b1")
    result = cost([b], [HALF])
    assert result.without_support.total_yen == 200
    assert result.with_support.total_yen == 100
    assert result.savings_yen == {"half": 100}
    assert result.applied_support_ids == ["half"]


def test_voucher_never_goes_below_zero() -> None:
    """年36,500円の利用券（1週間で700円分）で、タクシー代が300円なら0円で止める。"""
    t = taxi("t1", fare=300)
    result = cost([t], [TAXI_VOUCHER])
    assert result.without_support.total_yen == 300
    assert result.with_support.total_yen == 0
    assert [v.amount_yen for v in result.with_support.vouchers] == [300]
    assert result.savings_yen == {"voucher": 300}


def test_voucher_only_reduces_its_category() -> None:
    b = bus(at(9), at(9, 20), fare=700, leg_id="b1")
    result = cost([b], [TAXI_VOUCHER])  # バスだけ使う週には効かない
    assert result.with_support.total_yen == 700
    assert result.with_support.vouchers == []
    assert result.applied_support_ids == []


def test_voucher_pays_only_for_covered_legs() -> None:
    """利用券は、使える地域のタクシー・対象の事業者のバスの分だけから引く。"""
    far = taxi("far", 2000, start="00009", end="00009")
    near = taxi("near", 300)
    result = cost([far, near], [TAXI_VOUCHER, TAXI_VOUCHER.model_copy(update={"support_id": "v2"})])
    # 1枚目が near の 300 円を払いきるので、2枚目は使う所が無い
    assert [(v.support_id, v.amount_yen) for v in result.with_support.vouchers] == [
        ("voucher", 300)
    ]
    assert result.with_support.total_yen == 2000
    assert result.support_items[0].leg_ids == ["near"]


def test_one_time_and_pass_supports_never_change_the_week() -> None:
    legs = [bus(at(9), at(9, 20), fare=200), taxi("t1")]
    modes = ["bus", "taxi"]
    rules = [
        rule("once", type="one_time_voucher", value_unit="yen", value_min=7500, modes=modes),
        rule("ticket", type="ticket", value_unit="yen", value_min=5000, modes=modes),
        rule("pass", type="pass_discount", modes=modes),
    ]
    result = cost(legs, rules)
    assert result.with_support == result.without_support
    assert result.applied_support_ids == []


def test_voucher_smaller_than_the_week() -> None:
    t = taxi("t1", fare=2000)
    result = cost([t], [TAXI_VOUCHER])
    assert result.with_support.total_yen == 1300


def test_zero_fare_is_free() -> None:
    result = cost([bus(at(9), at(9, 20), fare=0, leg_id="b0")])
    assert result.without_support.total_yen == 0
    assert all(i.leg_ids == [] for i in result.without_support.items)
    assert result.fare_unknown_leg_ids == []


def test_unknown_fare_is_not_counted_as_zero_but_listed() -> None:
    """運賃不明の区間は 0 円にせず、どの額にも入れずに「運賃不明」として並べる。"""
    unknown = bus(at(9), at(9, 20), fare=None, leg_id="b-unknown")
    known = bus(at(11), at(11, 20), fare=200, leg_id="b-known")
    result = cost([unknown, unknown, known])
    assert result.fare_unknown_leg_ids == ["b-unknown"]
    # 分かる区間だけの額。不明の区間の ID は内訳に入れない
    assert items(result.without_support)[CostCategory.TRANSIT] == (200, ["b-known"])
