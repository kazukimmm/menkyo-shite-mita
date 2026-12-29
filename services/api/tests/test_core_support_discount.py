from __future__ import annotations

from typing import Any

import pytest

from rehearsal.core.support import (
    Eligibility,
    EligibilityResult,
    applies_to_cost,
    best_leg_fare,
    check_eligibility,
    discount_percent,
    discounted_fare,
    leg_category,
    missing_scope,
    one_time_supports,
    rule_covers_leg,
    support_uses,
    weekly_voucher_yen,
)
from rehearsal.domain import SupportRule
from rehearsal.domain.rehearsal import AGE_RANGES, AgeGroup, CostCategory
from rehearsal_testkit import at, bus, rule, taxi

HOME = "00001"
WIDE = "00000"


def eligibility(
    r: object, group: AgeGroup = AgeGroup.AGE_75_84, home: str | None = HOME
) -> Eligibility:
    return check_eligibility(
        r,  # type: ignore[arg-type]
        age_range=AGE_RANGES[group],
        home_municipality_code=home,
        prefecture_wide_code=WIDE,
    ).status


def test_age_condition() -> None:
    r = rule(conditions={"min_age": 65})
    assert eligibility(r, AgeGroup.AGE_65_74) is Eligibility.ELIGIBLE
    assert eligibility(r, AgeGroup.UNDER_65) is Eligibility.INELIGIBLE
    seventy = rule(conditions={"min_age": 70})
    assert eligibility(seventy, AgeGroup.AGE_65_74) is Eligibility.UNKNOWN  # 65〜74歳の区分
    assert eligibility(seventy, AgeGroup.AGE_85_PLUS) is Eligibility.ELIGIBLE


def test_residence_condition() -> None:
    r = rule(conditions={"residence_required": True})
    assert eligibility(r) is Eligibility.ELIGIBLE
    assert eligibility(rule(municipality_code=WIDE, conditions={"residence_required": True})) is (
        Eligibility.ELIGIBLE
    )
    other = rule(municipality_code="00002", conditions={"residence_required": True})
    assert eligibility(other) is Eligibility.INELIGIBLE
    assert eligibility(r, home=None) is Eligibility.UNKNOWN
    result = check_eligibility(
        rule(conditions={"residence_required": True, "min_age": 65}),
        age_range=AGE_RANGES[AgeGroup.UNDER_65],
        home_municipality_code=None,
        prefecture_wide_code=WIDE,
    )
    assert result.status is Eligibility.INELIGIBLE
    assert len(result.reasons) == 2


def test_prefecture_list_rule_limited_to_some_towns() -> None:
    """県の一覧にある支援でも、住める市町村が書いてあれば、そこに住む人だけ。"""

    def limited(*codes: str) -> SupportRule:
        return rule(
            municipality_code=WIDE,
            conditions={"residence_required": True},
            applies_in_municipalities=list(codes),
        )

    home = rule().municipality_code
    assert eligibility(limited(home, "00002")) is Eligibility.ELIGIBLE
    assert eligibility(limited("00002")) is Eligibility.INELIGIBLE
    assert eligibility(limited(WIDE)) is Eligibility.ELIGIBLE


def test_rule_covers_leg_by_mode_and_agency() -> None:
    leg = bus(at(9), at(9, 20), agency="ag-1")
    assert not rule_covers_leg(rule(agency_ids=[]), leg)  # 事業者が空なら効かせない
    assert rule_covers_leg(rule(agency_ids=["ag-1"]), leg)
    assert not rule_covers_leg(rule(agency_ids=["ag-2"]), leg)
    assert not rule_covers_leg(rule(modes=["taxi"]), leg)
    assert rule_covers_leg(rule(modes=["taxi"]), taxi())
    assert leg_category(leg) is CostCategory.TRANSIT
    assert leg_category(taxi()) is CostCategory.TAXI


def test_discount_percent_by_type() -> None:
    assert (
        discount_percent(rule(type="half_fare", value_unit="none", value_min=None, value_max=None))
        == 50
    )
    assert discount_percent(rule(type="percent_off", value_min=10, value_max=30)) == 10  # 小さい方
    # 定期券の割引は、定期券の値段が分からないので使わない
    assert discount_percent(rule(type="pass_discount", value_min=20)) is None
    # 特別な運賃・切符は、割引率が分かるものだけ
    assert discount_percent(rule(type="special_fare", value_min=50)) == 50
    assert discount_percent(rule(type="special_fare", value_unit="yen", value_min=100)) is None
    assert discount_percent(rule(type="annual_voucher", value_unit="yen", value_min=6000)) is None
    assert discount_percent(rule(type="percent_off", value_min=150, value_max=150)) == 100


@pytest.mark.parametrize(
    ("fare", "percent", "yen"),
    [(200, 50, 100), (750, 10, 680), (230, 50, 120), (655, 0, 655), (300, 100, 0)],
)
def test_discounted_fare_rounds_up_but_never_exceeds_the_fare(
    fare: int, percent: float, yen: int
) -> None:
    assert discounted_fare(fare, percent, 10) == yen


def test_best_leg_fare_uses_one_discount_only() -> None:
    leg = bus(at(9), at(9, 20))
    rules = [rule("half"), rule("ten", type="percent_off", value_min=10, value_max=10)]
    assert best_leg_fare(leg, 200, rules, 10) == (100, "half")
    assert best_leg_fare(leg, 200, [rule("taxi", modes=["taxi"])], 10) == (200, None)


def test_vouchers() -> None:
    voucher = rule(
        "v", type="annual_voucher", value_unit="yen", value_min=6000, value_max=6000, modes=["taxi"]
    )
    assert weekly_voucher_yen(voucher) == 6000 * 7 / 365
    assert weekly_voucher_yen(rule()) is None
    assert applies_to_cost(voucher)
    assert applies_to_cost(rule())
    # 内容を確認中の支援は、金額の計算に使わない
    assert not applies_to_cost(rule(needs_review=True))
    assert not applies_to_cost(rule(type="special_fare", value_unit="yen", value_min=100))
    assert not applies_to_cost(
        rule(type="unknown", value_unit="none", value_min=None, value_max=None)
    )


def test_taxi_rule_only_where_it_applies() -> None:
    """タクシーは、乗る場所か降りる場所が使える地域にある区間だけ。"""
    here = rule(modes=["taxi"], agency_ids=[], applies_in_municipalities=["00001"])
    assert rule_covers_leg(here, taxi(start="00001", end="00002"))
    assert rule_covers_leg(here, taxi(start="00002", end="00001"))
    assert not rule_covers_leg(here, taxi(start="00002", end="00003"))
    assert not rule_covers_leg(here, taxi(start=None, end=None))
    nowhere = here.model_copy(update={"applies_in_municipalities": []})
    assert not rule_covers_leg(nowhere, taxi())
    assert missing_scope(nowhere) == ["使える地域が決まっていない"]
    assert missing_scope(here) == []


def test_one_time_supports_need_a_known_place_and_amount() -> None:
    def amounts(home: str | None = HOME, **overrides: Any) -> list[int]:
        base: dict[str, Any] = {"type": "one_time_voucher", "value_unit": "yen", "value_min": 7500}
        r = rule(**{**base, **overrides})
        ok = [(r, EligibilityResult(Eligibility.ELIGIBLE))]
        return [s.amount_yen for s in one_time_supports(ok, home)]

    assert amounts() == [7500]
    assert amounts(municipality_code=WIDE) == [7500]
    # 使える地域が決まっていない・別の町・金額が分からない・毎年の券は出さない
    assert amounts(municipality_code=WIDE, applies_in_municipalities=[]) == []
    assert amounts(municipality_code="00002", applies_in_municipalities=["00002"]) == []
    assert amounts(home=None) == []
    assert amounts(needs_review=True) == []
    assert amounts(type="ticket", value_unit="none", value_min=None) == []
    assert amounts(type="annual_voucher") == []


def test_support_uses_tell_why_a_rule_was_not_used() -> None:
    ok = EligibilityResult(Eligibility.ELIGIBLE)
    legs = [bus(at(9), at(9, 20)), taxi(start="00001", end="00001")]
    cases = {
        "half": (rule("half"), ok),
        "other-bus": (rule("other-bus", agency_ids=["ag-9"]), ok),
        "no-agency": (rule("no-agency", agency_ids=[]), ok),
        "ten": (rule("ten", type="percent_off", value_min=10), ok),
        "tram": (rule("tram", modes=["tram"]), ok),
        "pass": (rule("pass", type="pass_discount"), ok),
        "once": (rule("once", type="one_time_voucher"), ok),
        "review": (rule("review", needs_review=True), ok),
        "far": (rule("far"), EligibilityResult(Eligibility.INELIGIBLE, ["よその町"])),
    }
    uses = {u.support_id: u for u in support_uses(list(cases.values()), legs, ["half"])}
    assert uses["half"].used and uses["half"].reason == ""
    assert not any(u.used for k, u in uses.items() if k != "half")
    for key, word in {
        "other-bus": "区間が無い",
        "no-agency": "事業者が決まっていない",
        "ten": "ほかの支援のほうが安い",
        "tram": "乗り物を使わない",
        "pass": "定期券",
        "once": "1回だけ",
        "review": "確認中",
        "far": "よその町",
    }.items():
        assert word in uses[key].reason, key


def test_full_exemption_makes_covered_legs_free() -> None:
    """全額免除（無料）は、対象の区間の運賃を 0 円にする。値の欄が空でもよい。"""
    free = rule("free", type="full_exemption", value_unit="none", value_min=None, value_max=None)
    assert discount_percent(free) == 100
    assert applies_to_cost(free)
    assert best_leg_fare(bus(at(9), at(10)), 300, [free], 10) == (0, "free")
