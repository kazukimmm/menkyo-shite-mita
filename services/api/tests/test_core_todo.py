from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from rehearsal.core.support import Eligibility, EligibilityResult, HomeArea, relevance
from rehearsal.core.todo import Alternative, build_todo, support_label
from rehearsal.domain import PlaceCategory, SupportRule
from rehearsal.domain.region import OnDemandService
from rehearsal.domain.rehearsal import TodoItem, TodoKind
from rehearsal_testkit import MONDAY, rule

OK = EligibilityResult(Eligibility.ELIGIBLE)
HOME = HomeArea(
    municipality_code="00001",
    municipality_name="テスト町",
    prefecture_wide_code="00000",
    prefecture_name="テスト県",
)


def todo_of(
    eligibility: list[tuple[SupportRule, EligibilityResult]],
    savings: dict[str, int] | None = None,
    alternatives: list[Alternative] | None = None,
    used: set[str] | None = None,
) -> list[TodoItem]:
    return build_todo(
        eligibility, savings or {}, alternatives or [], home=HOME, used_agency_ids=used or set()
    )


def test_only_supports_of_the_home_or_the_used_agencies() -> None:
    wide: dict[str, Any] = {"municipality_code": "00000", "agency_ids": []}
    far = {**wide, "applies_in_municipalities": ["00009"]}
    fee = {"type": "fee_subsidy", "modes": ["other"], "applies_in_municipalities": []}
    cases = {
        "町の支援": (rule(agency_ids=[]), "テスト町にお住まいのため"),
        "県の一覧で、この町で使える": (
            rule(**{**wide, "applies_in_municipalities": ["00001"]}),
            "テスト町にお住まいのため",
        ),
        "県全体の手数料の補助": (rule(**{**wide, **fee}), "テスト県にお住まいのため"),
        "使う事業者": (
            rule(**{**far, "agency_ids": ["ag-1"], "provider": "架空バス"}),
            "架空バスを使う経路のため",
        ),
        "遠くの町だけ": (rule(**far), None),
        "使わない事業者": (rule(**{**far, "agency_ids": ["ag-9"]}), None),
        "使える場所が分からないタクシー": (
            rule(**{**wide, "modes": ["taxi"], "applies_in_municipalities": []}),
            None,
        ),
    }
    for name, (r, reason) in cases.items():
        assert relevance(r, HOME, {"ag-1"}) == reason, name
        assert [t.reason for t in todo_of([(r, OK)], used={"ag-1"})] == (
            [reason] if reason else []
        ), name


def test_order_is_saving_then_fewer_procedures() -> None:
    cert = {"needs_driving_history_certificate": True}
    rules = [
        rule("apply", how_to_apply="窓口で申請", conditions=cert),
        rule("show", how_to_apply="乗車時に提示", conditions=cert),
        rule("small", how_to_apply="窓口で申請", conditions=cert),
        rule("big", how_to_apply="窓口で申請", conditions=cert),
    ]
    todo = todo_of([(r, OK) for r in rules], {"small": 100, "big": 900})
    assert [t.support_id for t in todo] == [None, "big", "small", "show", "apply"]


def test_certificate_first_then_support_with_savings() -> None:
    half = rule(
        "half",
        how_to_apply="役場の窓口で申請",
        conditions={"needs_driving_history_certificate": True},
    )
    todo = todo_of([(half, OK)], {"half": 1200})
    assert [t.kind for t in todo] == [TodoKind.GET_CERTIFICATE, TodoKind.APPLY_SUPPORT]
    assert todo[1].title == "テスト町の運賃の半額を申請する"
    assert todo[1].detail == "役場の窓口で申請。この1週間の使い方で、約1,200円安くなる"
    assert todo[1].support_id == "half"
    assert todo[1].source_url == "https://example.com/"


def test_unknown_eligibility_asks_to_check_and_ineligible_is_skipped() -> None:
    unknown = EligibilityResult(Eligibility.UNKNOWN, ["70歳以上が対象（年齢を確かめる）"])
    no = EligibilityResult(Eligibility.INELIGIBLE, ["住んでいる市町村の支援ではない"])
    review = rule("review", needs_review=True, review_note="値が古い")
    todo = todo_of([(rule("a"), unknown), (rule("b"), no), (review, OK)], {"a": 10})
    assert [t.kind for t in todo] == [TodoKind.CHECK_SUPPORT, TodoKind.APPLY_SUPPORT]
    assert todo[0].detail == "70歳以上が対象（年齢を確かめる）"
    assert [t.needs_review for t in todo] == [False, True]
    assert todo[1].detail == ""


def test_pass_discount_is_written_as_a_cheaper_pass() -> None:
    half = rule("p1", type="pass_discount", provider="架空鉄道")
    third = rule("p2", type="pass_discount", provider="架空鉄道", value_min=30)
    todo = todo_of([(half, OK), (third, OK)])
    assert [t.title for t in todo] == [
        "架空鉄道の定期券が半額で買える",
        "架空鉄道の定期券が30%引きで買える",
    ]


def test_alternative_place() -> None:
    alt = Alternative(
        errand_id="e2",
        category=PlaceCategory.SUPERMARKET,
        current_place_name="遠い店",
        place_id="s2",
        place_name="近い店",
        green_days=[MONDAY, MONDAY + timedelta(days=2)],
    )
    (item,) = todo_of([], alternatives=[alt])
    assert item.kind is TodoKind.ALTERNATIVE_PLACE
    assert item.title == "買い物は「近い店」なら公共交通で行ける"
    assert "月・水 が緑" in item.detail
    assert (item.errand_id, item.place_id) == ("e2", "s2")


@pytest.mark.parametrize(
    ("overrides", "label"),
    [
        ({"type": "percent_off", "value_min": 10}, "運賃の10%引き"),
        (
            {"type": "full_exemption", "value_unit": "none", "value_min": None, "value_max": None},
            "運賃の無料化",
        ),
        ({"type": "pass_discount"}, "定期券・フリーパスの割引"),
        (
            {"type": "special_fare", "value_unit": "yen", "value_min": 100, "value_max": 100},
            "1回100円の特別運賃",
        ),
        (
            {"type": "annual_voucher", "value_unit": "yen", "value_min": 6000, "value_max": 6000},
            "年6,000円分の利用券",
        ),
        ({"type": "special_fare", "value_min": 50}, "特別な運賃・切符（約50%引き）"),
        ({"type": "one_time_voucher"}, "利用券（1回）"),
        (
            {"type": "one_time_voucher", "value_unit": "yen", "value_min": 7500},
            "利用券（1回だけ・7,500円分）",
        ),
        ({"type": "ticket"}, "回数券"),
        ({"type": "fee_subsidy"}, "手数料の補助"),
        ({"type": "unknown", "value_unit": "none", "value_min": None, "value_max": None}, "支援"),
    ],
)
def test_support_labels(overrides: dict[str, Any], label: str) -> None:
    assert support_label(rule(**overrides)) == label


def test_on_demand_comes_first_and_says_how_to_use_it() -> None:
    service = OnDemandService(
        municipality_code="00001",
        name="架空の乗合タクシー",
        areas="奥集落",
        how_to_use="前もって電話で予約する",
        contact="架空町役場",
        source_url="https://example.com/",
        as_of=date(2026, 11, 30),
    )
    todo = build_todo(
        [(rule(agency_ids=[]), OK)],
        {},
        [],
        home=HOME,
        used_agency_ids=set(),
        on_demand=[service],
    )
    assert todo[0].kind is TodoKind.CHECK_ON_DEMAND
    assert todo[0].title == "架空の乗合タクシーが使えるか確かめる"
    for part in ("奥集落", "前もって電話で予約する", "架空町役場"):
        assert part in todo[0].detail
    assert len(todo) > 1
