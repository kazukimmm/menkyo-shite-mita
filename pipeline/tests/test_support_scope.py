"""返納支援の使える範囲：候補の作り方と、人が作った一覧（data/manual/support_rules.csv）の効き方。"""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from rehearsal.adapters.support_rules import row_to_rule
from rehearsal.core.cost import week_cost
from rehearsal.domain import Leg, LegMode, SupportRule, TransportMode
from rehearsal_pipeline.support_scope import (
    Agency,
    match_agencies,
    match_area,
    read_agencies,
    review_items,
)

NAMES = {"上町": "00001", "北上町": "00002", "下市": "00003"}
MANUAL = Path(__file__).resolve().parents[2] / "data" / "manual" / "support_rules.csv"


@pytest.mark.parametrize(
    ("label", "codes", "decided"),
    [
        ("上町", ("00001",), True),
        ("北上町", ("00002",), True),  # 名前の中の「上町」を拾わない
        ("上町・下市", ("00001", "00003"), True),
        ("下市（山側）", ("00003",), True),
        ("上町または下市（要確認）", ("00001", "00003"), False),
        ("上町ほか", ("00001",), False),
        ("警察署の管内", (), False),
        ("", (), False),
    ],
)
def test_match_area(label: str, codes: tuple[str, ...], decided: bool) -> None:
    found = match_area(label, NAMES)
    assert (found.codes, found.decided) == (codes, decided)


def _rule(**overrides: Any) -> SupportRule:
    data: dict[str, Any] = {
        "municipality_code": "00000",
        "support_id": "r",
        "provider": "上町交通（株）",
        "modes": ["bus"],
        "type": "half_fare",
        "value_unit": "percent",
        "value_min": 50,
        "needs_review": True,
        "source_url": "https://example.test/",
        "is_sample": True,
    }
    return SupportRule.model_validate({**data, **overrides})


BUS = frozenset({TransportMode.BUS})
AGENCIES = [
    Agency("a1", "株式会社上町交通", BUS, frozenset({"00001"})),
    Agency("a2", "上町交通", frozenset({TransportMode.TRAM}), frozenset({"00001"})),
    Agency("a3", "下市バス", BUS, frozenset({"00001", "00003"})),
]


def test_match_agencies_by_name_and_mode() -> None:
    def ids(rule: SupportRule) -> list[str]:
        return [c.agency.agency_id for c in match_agencies(rule, AGENCIES)]

    assert ids(_rule()) == ["a1"]  # 名前が同じでも、乗り物が違えば候補にしない
    assert ids(_rule(modes=["taxi"])) == []
    assert ids(_rule(provider="上町", service_names=["下市バスの市内線"])) == ["a3"]
    town = _rule(provider="上町", municipality_code="00001", service_names=["路線バス"])
    assert ids(town) == ["a1", "a3"]


def test_read_agencies() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("agency.txt", "agency_id,agency_name\na1,A\na9,使わない\n")
        z.writestr("routes.txt", "route_id,agency_id,route_type\nr1,a1,3\n")
        z.writestr("stops.txt", "stop_id,stop_lat,stop_lon\ns1,10,20\n")
    (agency,) = read_agencies(buf.getvalue(), lambda lat, lon: "00001")
    assert agency == Agency("a1", "A", BUS, frozenset({"00001"}))


def test_review_items_keep_only_what_affects_the_demo_area() -> None:
    rules = [
        _rule(support_id="here", modes=["taxi"], area_label="上町"),
        _rule(support_id="resident", municipality_code="00001"),
        _rule(support_id="agency", agency_ids=["a1"], area_label="下市"),
        _rule(support_id="unknown-operator", provider="バス会社（要確認）", area_label="下市"),
        _rule(support_id="others", modes=["taxi"], area_label="下市ほか"),
        _rule(support_id="far", modes=["taxi"], area_label="下市"),
        _rule(support_id="far-uncertain", modes=["taxi"], area_label="下市（要確認）"),
        _rule(support_id="far-resident", municipality_code="00003"),
        _rule(support_id="done", modes=["taxi"], area_label="上町", needs_review=False),
    ]
    items = review_items(
        rules,
        demo_codes=["00001"],
        prefecture_wide_code="00000",
        names=NAMES,
        demo_agency_ids={"a1"},
    )
    assert [i.rule.support_id for i in items] == [
        "here",
        "resident",
        "agency",
        "unknown-operator",
        "others",
    ]


# --- 人が作った一覧そのものの検査（この一覧の中の支援・市町村のコードを使う） ---


def _manual() -> dict[str, SupportRule]:
    rows = csv.DictReader(io.StringIO(MANUAL.read_text(encoding="utf-8-sig")))
    return {r.support_id: r for r in map(row_to_rule, rows)}


def _leg(mode: LegMode, **extra: Any) -> Leg:
    start = datetime(2027, 1, 18, tzinfo=UTC)
    return Leg(
        id="x",
        mode=mode,
        from_name="a",
        to_name="b",
        start_time=start,
        end_time=start + timedelta(minutes=10),
        distance_m=1000,
        geometry="",
        fare_yen=1000,
        **extra,
    )


def _yen(leg: Leg, *rules: SupportRule) -> int:
    cost = week_cost([leg], rules, round_unit_yen=10)
    return cost.with_support.total_yen


def test_taxi_discounts_work_only_in_their_own_town() -> None:
    rules = _manual()
    city, far = rules["kochi-hire-coop-10"], rules["sukumo-taxi-10"]
    (city_code,), (far_code,) = city.applies_in_municipalities, far.applies_in_municipalities
    in_city = _leg(LegMode.TAXI, from_municipality_code=city_code, to_municipality_code=city_code)
    in_far = _leg(LegMode.TAXI, from_municipality_code=far_code, to_municipality_code=far_code)
    assert _yen(in_city, far) == 1000  # 宿毛市の1割引は、高知市で乗るタクシーに効かない
    assert _yen(in_city, city) == 900  # 高知市の1割引は効く
    assert _yen(in_far, far) == 900


def test_bus_half_fare_works_only_on_its_own_operator() -> None:
    rules = _manual()
    naco, other = rules["nankoku-naco-half"], rules["shimanto-kotsu-half"]
    (naco_id,), (other_id,) = naco.agency_ids, other.agency_ids
    assert _yen(_leg(LegMode.BUS, agency_id=naco_id), naco) == 500
    assert _yen(_leg(LegMode.BUS, agency_id=other_id), naco) == 1000
    # 事業者が決まっていない「ある町のバスの半額」は、どのバスにも効かない
    town = rules["tano-tanokuru-half"]
    assert town.agency_ids == []
    assert _yen(_leg(LegMode.BUS, agency_id=naco_id), town) == 1000


def test_uncertain_areas_stay_empty() -> None:
    for rule in _manual().values():
        if "要確認" in rule.area_label or "ほか" in rule.area_label:
            assert rule.applies_in_municipalities == [], rule.support_id
