"""鉄道の運賃：駅と駅の表から引く・会社ごとに分ける・割引・見つからないとき。

小さい表の数字は公式の運賃表の値（元の表は GitHub に入れない。data/manual/README.md）。
手元に元の表があれば、中身もここで確かめる。
"""

from __future__ import annotations

import csv
import io
from datetime import datetime
from pathlib import Path

import pytest

from rehearsal.adapters.common import DataFileError
from rehearsal.adapters.rail_fares import CsvRailFares, NoRailFares, parse_rail_fares
from rehearsal.adapters.storage import LocalStorage
from rehearsal.api.convert import region_summary
from rehearsal.core.cost import week_cost
from rehearsal.core.rail_fares import (
    RailFareTable,
    apply_rail_fares,
    fare_parts,
    unknown_rail_legs,
)
from rehearsal.core.support import applies_to_cost
from rehearsal.domain import Itinerary, Leg, LegMode, RailFareSource, SupportRule
from rehearsal.regions import load_region
from rehearsal.settings import Settings
from rehearsal_testkit import at, bus, rule, walk

SOURCE = RailFareSource(
    path="fares.csv",
    operators={"北社": "north", "南社": "south"},
    junctions=["窪川", "若井"],
    limited_express_routes=["express"],
)
HEADER = (
    "from_station,to_station,operator,fare_adult_yen,limited_express_fee_unreserved_yen,"
    "fare_basis,km_band,needs_review,note,source_url\n"
)
ROWS = [
    ("高知", "窪川", "北社", 1640, 1200, 0),
    ("高知", "須崎", "北社", 950, 760, 0),
    ("須崎", "窪川", "北社", 760, 760, 0),
    ("影野", "窪川", "北社", 280, "", 0),
    ("影野", "高知", "北社", 1490, "", 0),
    ("窪川", "中村", "南社", 1110, 420, 0),
    ("窪川", "若井", "南社", 210, "", 0),
    ("若井", "土佐大正", "北社", 430, "", 0),
    ("窪川", "土佐大正", "南社＋北社", 640, "", 0),
    ("土佐大正", "十川", "北社", 330, "", 1),
]


def table(rows: list[tuple[object, ...]] = ROWS) -> RailFareTable:  # type: ignore[assignment]
    text = "\ufeff" + HEADER
    for a, b, operator, fare, express, review in rows:
        for x, y in ((a, b), (b, a)):
            text += f"{x},{y},{operator},{fare},{express},,,{review},,\n"
    return parse_rail_fares(text, SOURCE)


def train(
    start: str,
    end: str,
    *,
    times: tuple[datetime, datetime] | None = None,
    route: str = "local",
    agency: str = "north",
    leg_id: str = "r1",
) -> Leg:
    first, last = times or (at(9), at(10))
    return bus(first, last, leg_id=leg_id).model_copy(
        update={
            "mode": LegMode.RAIL,
            "from_name": start,
            "to_name": end,
            "route_id": route,
            "agency_id": agency,
            "fare_yen": None,
        }
    )


def trip(*legs: Leg) -> Itinerary:
    return Itinerary(start_time=legs[0].start_time, end_time=legs[-1].end_time, legs=list(legs))


def fares(*legs: Leg) -> list[int | None]:
    return [leg.fare_yen for leg in apply_rail_fares(trip(*legs), table()).legs]


def test_through_train_adds_the_fares_of_both_companies() -> None:
    """高知→中村 ＝ 高知→窪川 1,640円 ＋ 窪川→中村 1,110円 ＝ 2,750円（公式表と一致）。"""
    assert fares(train("高知", "中村")) == [2750]
    assert fares(train("中村", "高知")) == [2750]
    parts = fare_parts(table(), "高知", "中村")
    assert parts is not None
    assert [(p.agency_id, p.fare_yen) for p in parts] == [("north", 1640), ("south", 1110)]


def test_limited_express_adds_the_unreserved_fee() -> None:
    """窪川→中村 1,110円 ＋ 自由席特急料金 420円。"""
    assert fares(train("窪川", "中村", agency="south")) == [1110]
    assert fares(train("窪川", "中村", agency="south", route="express")) == [1530]
    # 会社をまたぐ特急は、特急料金も会社ごとに足す
    assert fares(train("高知", "中村", route="express")) == [2750 + 1200 + 420]


def test_row_of_two_companies_is_split_at_the_junction() -> None:
    parts = fare_parts(table(), "窪川", "土佐大正")
    assert parts is not None
    assert [(p.agency_id, p.from_name, p.to_name, p.fare_yen) for p in parts] == [
        ("south", "窪川", "若井", 210),
        ("north", "若井", "土佐大正", 430),
    ]


def test_unknown_pair_is_not_an_error() -> None:
    legs = apply_rail_fares(trip(train("高知", "無い駅")), table()).legs
    assert legs[0].fare_yen is None and legs[0].fare_parts == []
    assert unknown_rail_legs(legs) == 1
    # 特急が止まらない（料金が空欄の）区間に特急で乗ることになったら、分からないことにする
    assert fares(train("影野", "窪川", route="express")) == [None]


def test_needs_review_is_kept() -> None:
    leg = apply_rail_fares(trip(train("土佐大正", "十川")), table()).legs[0]
    assert leg.fare_yen == 330 and leg.fare_parts[0].needs_review


def test_change_of_trains_uses_one_fare_per_company() -> None:
    """普通から特急に乗り換えても、運賃は通し（1枚の切符）。特急料金は乗った分だけ。"""
    local = train("高知", "須崎", times=(at(9), at(10)), leg_id="a")
    inside = walk(at(10), at(10, 1), leg_id="w")
    express = train("須崎", "窪川", times=(at(10, 5), at(11)), route="express", leg_id="b")
    legs = apply_rail_fares(trip(local, inside, express), table()).legs
    assert [leg.fare_yen for leg in legs] == [1640, inside.fare_yen, 760]
    assert [leg.fare_with_previous for leg in legs] == [False, False, True]
    # 続けて会社の境目を越えても同じ
    onward = train("須崎", "中村", times=(at(10, 5), at(12)), leg_id="b")
    assert fares(local, onward) == [1640, 1110]


def test_turning_back_or_taking_a_bus_between_is_not_one_ticket() -> None:
    back = train("影野", "窪川", times=(at(9), at(9, 30)), leg_id="a")
    express = train("窪川", "高知", times=(at(10), at(11)), route="express", leg_id="b")
    assert fares(back, express) == [280, 1640 + 1200]
    first = train("高知", "須崎", times=(at(9), at(10)), leg_id="a")
    ride = bus(at(10), at(10, 30), fare=200, leg_id="x")
    second = train("須崎", "窪川", times=(at(11), at(12)), leg_id="b")
    assert fares(first, ride, second) == [950, 200, 760]


def test_other_legs_are_not_changed() -> None:
    ride = bus(at(9), at(10), fare=300)
    other = train("高知", "窪川", agency="other")
    assert apply_rail_fares(trip(ride), table()).legs == [ride]
    assert apply_rail_fares(trip(other), table()).legs == [other]


def cost(leg: Leg, *rules: SupportRule) -> tuple[int, int]:
    priced = apply_rail_fares(trip(leg), table()).legs[0]
    result = week_cost([priced], rules, round_unit_yen=10)
    return result.without_support.total_yen, result.with_support.total_yen


def test_half_fare_applies_only_to_that_company() -> None:
    """南社だけ半額（端数は切り上げ）。北社の運賃と特急料金は変わらない。"""
    half = rule("south-half", modes=["train"], agency_ids=["south"])
    assert cost(train("窪川", "中村", agency="south"), half) == (1110, 560)
    # 北社の列車が南社へ乗り入れても、南社の区間だけが半額
    assert cost(train("高知", "中村"), half) == (2750, 1640 + 560)
    assert cost(train("高知", "中村", route="express"), half) == (4370, 1640 + 560 + 1620)
    assert cost(train("高知", "窪川"), half) == (1640, 1640)


def test_pass_discount_is_not_applied_to_single_rides() -> None:
    pass_half = rule("south-pass", modes=["train"], agency_ids=["south"], type="pass_discount")
    assert not applies_to_cost(pass_half)


def test_voucher_covers_only_that_company() -> None:
    voucher = rule(
        "v",
        type="annual_voucher",
        value_unit="yen",
        value_min=24000,
        value_max=24000,
        modes=["train"],
        agency_ids=["south"],
    )
    assert cost(train("高知", "中村"), voucher) == (
        2750,
        2290,
    )  # 24,000円×7÷365＝460円を南社の分から


@pytest.mark.parametrize(
    ("bad", "message"),
    [
        ("from_station,to_station\nA,B\n", "列がありません"),
        (HEADER + "高知,窪川,知らない社,1,,,,0,,\n", "2行目"),
        (HEADER + "高知,窪川,北社,x,,,,0,,\n", "2行目"),
        (HEADER + "高知,窪川,北社,1,,,,0,,\n" * 2, "3行目"),
    ],
)
def test_mistakes_in_the_table_say_where(bad: str, message: str) -> None:
    with pytest.raises(DataFileError, match=message):
        parse_rail_fares(bad, SOURCE)


def test_repository_without_the_file(tmp_path: Path) -> None:
    storage = LocalStorage(tmp_path)
    repo = CsvRailFares(storage, "clean/rail_fares.csv", SOURCE)
    assert repo.table() is None and repo.describe().count is None
    storage.write_bytes("clean/rail_fares.csv", (HEADER + "高知,窪川,北社,1640,,,,0,,\n").encode())
    assert repo.describe().count == 1
    assert NoRailFares().table() is None and NoRailFares().describe().count is None


# --- 手元にだけある元の表（GitHub には入っていない） ---

SETTINGS = Settings(_env_file=None)
REGION = load_region(SETTINGS.regions_dir, "kochi")


def _manual(name: str) -> str:
    assert REGION.rail_fares is not None
    path = (SETTINGS.repo_root / REGION.rail_fares.path).with_name(name)
    if not path.is_file():
        pytest.skip("手で作った鉄道のデータが手元に無い")
    return path.read_text(encoding="utf-8-sig")


def test_real_table() -> None:
    assert REGION.rail_fares is not None
    real = parse_rail_fares(_manual(Path(REGION.rail_fares.path).name), REGION.rail_fares)
    parts = fare_parts(real, "高知", "中村")
    assert parts is not None and [p.fare_yen for p in parts] == [1640, 1110]
    express = fare_parts(real, "窪川", "中村", express=True)
    assert express is not None and (express[0].fare_yen, express[0].express_fee_yen) == (1110, 420)
    # どの駅からどの駅へも、同じ表の中なら（境目を越えても）運賃が決まる
    stations = {a for a, _ in real.fares}
    assert all(fare_parts(real, a, b) for a in stations for b in stations if a != b)


def test_sources_on_the_about_page_match_the_list() -> None:
    assert REGION.handmade_rail is not None
    rows = list(csv.DictReader(io.StringIO(_manual("出典一覧.csv"))))
    shown = [
        (s.operator, s.title, s.revised, s.url, s.used_for) for s in REGION.handmade_rail.sources
    ]
    assert shown == [tuple(r.values()) for r in rows]


def test_region_summary_explains_the_handmade_timetable() -> None:
    summary = region_summary(REGION).handmade_rail
    assert summary is not None and summary.sources
    assert "オープンデータとして公開されていない" in summary.text
    assert summary.station_attribution == "国土数値情報（鉄道データ）（国土交通省）を加工して作成"
