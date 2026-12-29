from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest

from rehearsal.core.base_week import MSG_NO_CALENDAR
from rehearsal.core.options import outcome_of
from rehearsal.core.rehearsal import (
    MSG_FARE_UNKNOWN,
    Planners,
    RehearsalContext,
    car_seconds,
    choose_primary,
    run_rehearsal,
)
from rehearsal.core.slope import MSG_NO_ELEVATION
from rehearsal.core.taxi import taxi_fare_yen
from rehearsal.domain import CarRoute, LegMode, NearbyPlace, Weekday
from rehearsal.domain.region import OnDemandService
from rehearsal.domain.rehearsal import (
    RehearsalRequest,
    RehearsalResult,
    ServiceCalendar,
    ServicePeriod,
    Status,
    TodoKind,
    TravelBy,
)
from rehearsal_testkit import (
    HOME_POINT,
    MONDAY,
    TZ,
    TownPlanners,
    bus_trip,
    rule,
    settings,
    taxi_fare,
    town_places,
)

HALF = rule("half", conditions={"min_age": 65, "needs_driving_history_certificate": True})
VOUCHER = rule("voucher", type="annual_voucher", value_unit="yen", value_min=6000, modes=["taxi"])


def request(*errands: dict[str, Any], **kw: Any) -> RehearsalRequest:
    return RehearsalRequest.model_validate(
        {
            "home": {"lat": HOME_POINT[0], "lon": HOME_POINT[1]},
            "errands": list(errands),
            "walk": kw.pop("walk", {"max_meters": 1000}),
            "age_group": kw.pop("age_group", "75_84"),
            "family_pickup_days": kw.pop("family", ["sat"]),
        }
    )


def context(**kw: Any) -> RehearsalContext:
    values: dict[str, Any] = {
        "places": town_places(),
        "support_rules": [HALF, VOUCHER],
        "support_table_empty": False,
        "taxi_fare": taxi_fare(),
        "home_municipality_code": "00001",
        "prefecture_wide_code": "00000",
        "holidays": frozenset(),
        "calendar": None,
        "tz": TZ,
    }
    values.update(kw)
    return RehearsalContext(**values)


def run(
    req: RehearsalRequest, town: TownPlanners | None = None, **kw: Any
) -> tuple[RehearsalResult, TownPlanners]:
    town = town or TownPlanners()
    result = run_rehearsal(
        req, settings(), context(**kw), Planners(transit=town.transit, car=town.car)
    )
    return result, town


DAILY_HOSPITAL = {"category": "hospital", "times_per_week": 7}
WEEKDAYS = ["mon", "tue", "wed", "thu", "fri"]
# 近い病院（平日だけバス）を自分で選んだ：土日はタクシーか家族の送迎
DAILY_H1 = {**DAILY_HOSPITAL, "place_id": "h1"}


def test_trips_are_asked_in_one_batch_without_closed_days() -> None:
    _, town = run(request(DAILY_HOSPITAL, {"category": "clinic", "times_per_week": 1}))
    assert len(town.transit_calls) == 1
    keys = town.transit_calls[0]
    assert "outbound|h1|2027-01-18" in keys and "return|h1|2027-01-18" in keys
    assert "outbound|c1|2027-01-23" not in keys  # 診療所は土日休み
    assert sum(k.startswith("outbound|c1") for k in keys) == 5


def test_days_with_the_same_timetable_are_asked_once() -> None:
    """時刻表（calendar.txt）が同じ日は1日分だけ問い合わせ、ほかの日は日付をずらして使う。"""
    year = ServicePeriod(
        start=MONDAY - timedelta(days=60), end=MONDAY + timedelta(days=60), weekdays=frozenset()
    )
    calendar = ServiceCalendar(
        periods=[
            year.model_copy(update={"weekdays": frozenset(range(5))}),
            year.model_copy(update={"weekdays": frozenset({5, 6})}),
        ]
    )
    req = request(DAILY_HOSPITAL, {"category": "clinic", "times_per_week": 1})
    plain, _ = run(req)
    shared, town = run(req, calendar=calendar)
    keys = town.transit_calls[0]
    assert sorted(k for k in keys if k.startswith("outbound|h1")) == [
        "outbound|h1|2027-01-18",  # 月〜金の代表
        "outbound|h1|2027-01-23",  # 土日の代表
    ]
    assert sum(k.startswith("outbound|c1") for k in keys) == 1  # 診療所は平日だけ
    same = {"assumptions", "base_week"}  # 運行日の情報を使ったかどうかだけが違う
    assert shared.model_dump(exclude=same) == plain.model_dump(exclude=same)


def test_no_car_road_gives_an_estimated_taxi_fare() -> None:
    """車の道がつながらない家でも結果を出し、タクシー代は直線距離からの概算と分かるようにする。"""
    req = request(DAILY_H1, family=[])
    normal, _ = run(req)
    result, _ = run(req, TownPlanners(no_car_road=True))
    taxi = [leg for leg in result.legs if leg.mode is LegMode.TAXI]
    assert taxi and all(leg.fare_estimated and leg.geometry == "" for leg in taxi)
    straight = result.errands[0].distance_m
    assert straight is not None
    fare = taxi_fare()
    for leg in taxi:
        assert leg.distance_m == pytest.approx(straight * fare.detour_ratio, abs=0.2)
        assert leg.fare_yen == taxi_fare_yen(straight * fare.detour_ratio, fare)
        assert leg.end_time > leg.start_time
    assert any("概算" in a and "1.5 倍" in a and fare.source in a for a in result.assumptions)
    # 用事の判定は、車の道に関係なく同じ
    assert [v.status for d in result.week for v in d.visits] == [
        v.status for d in normal.week for v in d.visits
    ]
    assert not any(leg.fare_estimated for leg in normal.legs)
    assert not any("概算の区間" in a for a in normal.assumptions)


def test_week_assignment_family_and_taxi() -> None:
    result, town = run(request(DAILY_H1))
    assert [d.date for d in result.week] == [MONDAY + timedelta(days=i) for i in range(7)]
    (errand,) = result.errands
    assert errand.place_id == "h1"
    assert errand.candidate_place_ids == ["h1"]
    assert errand.times_per_week == 7
    assert [d.status for d in errand.days] == [Status.GREEN] * 5 + [Status.RED] * 2
    sat, sun = result.week[5], result.week[6]
    assert sat.family_pickup and not sun.family_pickup
    assert (sat.visits[0].outbound_by, sat.visits[0].return_by) == (
        TravelBy.FAMILY,
        TravelBy.FAMILY,
    )
    assert (sun.visits[0].outbound_by, sun.visits[0].return_by) == (TravelBy.TAXI, TravelBy.TAXI)
    # タクシーの道のりは、必要なものだけを1回で問い合わせる
    assert town.car_calls == [["outbound|h1", "return|h1"]]
    taxi_ids = sun.visits[0].taxi_leg_ids
    legs = {leg.id: leg for leg in result.legs}
    assert [legs[i].mode for i in taxi_ids] == [LegMode.TAXI, LegMode.TAXI]
    assert legs[taxi_ids[0]].fare_yen == 1300  # 500 + 100 × ⌈2000/250⌉
    assert legs[taxi_ids[0]].end_time == sun.visits[0].errand_start
    assert legs[taxi_ids[1]].start_time == sun.visits[0].errand_end
    # 予定に出てくる区間は、すべて legs にある
    referenced = {
        i
        for d in result.week
        for v in d.visits
        for i in [
            *(v.outbound.leg_ids if v.outbound else []),
            *(v.return_trip.leg_ids if v.return_trip else []),
            *v.taxi_leg_ids,
        ]
    }
    assert referenced == set(legs)


def test_family_days_use_the_family_car_even_when_the_bus_runs() -> None:
    """平日はバスで行けるが、家族が送れる月・水は家族の車。お金はかからず、行けた回に数える。"""
    monday, wednesday = Weekday.MON, Weekday.WED
    bus, _ = run(request(DAILY_H1, family=[]))
    result, town = run(request(DAILY_H1, family=["mon", "wed"]))
    by_day = {d.weekday: d.visits[0] for d in result.week}
    for weekday, v in by_day.items():
        by_family = weekday in (monday, wednesday)
        assert (v.status is Status.FAMILY) == by_family
        assert (v.outbound_by is TravelBy.FAMILY) == (v.return_by is TravelBy.FAMILY) == by_family
        if by_family:
            assert (v.outbound, v.return_trip, v.taxi_leg_ids, v.reasons) == (None, None, [], [])
    # 判定（公共交通で行けるか）は変わらない
    assert result.errands[0].days == bus.errands[0].days
    # バス 200円 × 往復 × 2日分だけ安い
    saved = bus.week_cost.without_support.total_yen - result.week_cost.without_support.total_yen
    assert saved == 800
    assert result.family_burden.family_one_ways == 4
    assert outcome_of(result).reachable == 5
    assert town.car_calls == [["outbound|h1", "return|h1"]]


def test_errands_without_a_day_go_to_the_family_day_first() -> None:
    once = {**DAILY_H1, "times_per_week": 1}
    result, _ = run(request(once, family=["thu"]))
    (visit,) = [v for d in result.week for v in d.visits]
    assert result.errands[0].assigned_days == [MONDAY + timedelta(days=3)]
    assert visit.status is Status.FAMILY


def test_two_errands_on_a_family_day_do_not_overlap() -> None:
    monday = {**DAILY_H1, "times_per_week": 1, "weekdays": ["mon"]}
    result, _ = run(request(monday, monday, family=["mon"]))
    first, second = result.week[0].visits
    assert first.status is second.status is Status.FAMILY
    assert first.errand_end < second.errand_start


def result_leg_is_bus(result: RehearsalResult, leg_id: str) -> bool:
    return next(leg for leg in result.legs if leg.id == leg_id).mode is LegMode.BUS


def test_cost_burden_and_todo() -> None:
    result, _ = run(request(DAILY_H1))
    cost = result.week_cost
    # バス 200円 × 往復 × 平日5日、タクシー 1300円 × 往復 × 日曜（1週間の分をそのまま足す）
    assert cost.without_support.total_yen == 2000 + 2600
    # バスは半額、タクシーは年 6,000 円の利用券の1週間分（115 円）を引く
    assert cost.with_support.total_yen == 2000 - 1000 + 2600 - 115
    assert cost.applied_support_ids == ["half", "voucher"]
    # 支援なし − 支援ごとの割引 ＝ 支援あり（円単位で合う）
    saved = sum(i.amount_yen for i in cost.support_items)
    assert cost.without_support.total_yen - saved == cost.with_support.total_yen
    half = next(i for i in cost.support_items if i.support_id == "half")
    assert half.amount_yen == 1000
    assert half.leg_ids and all(result_leg_is_bus(result, i) for i in half.leg_ids)
    burden = result.family_burden
    assert burden.family_one_ways == 2
    assert burden.taxi_one_ways == 2
    kinds = [t.kind for t in result.todo]
    assert kinds[0] is TodoKind.GET_CERTIFICATE
    assert kinds.count(TodoKind.APPLY_SUPPORT) == 2


def test_the_reachable_place_is_chosen_over_the_nearest() -> None:
    """おまかせ：近い病院は土日に行けないので、毎日バスで行ける遠い病院にする。"""
    result, town = run(request(DAILY_HOSPITAL, family=[]))
    (errand,) = result.errands
    assert errand.place_id == "h2"
    assert errand.candidate_place_ids == ["h1", "h2"]
    assert all(v.status is Status.GREEN for d in result.week for v in d.visits)
    assert town.car_calls == []
    assert any("いちばん近い" in a and "選んだ" in a for a in result.assumptions)
    # 行ける日だけで足りるなら、近いほう
    result, _ = run(request({**DAILY_HOSPITAL, "times_per_week": 1}, family=[]))
    assert result.errands[0].place_id == "h1"
    assert not any("いちばん近い" in a for a in result.assumptions)
    # 曜日を決めた用事は、その曜日で比べる
    for weekday, place_id in (("mon", "h1"), ("sat", "h2")):
        on_day = {**DAILY_HOSPITAL, "times_per_week": 1, "weekdays": [weekday]}
        result, _ = run(request(on_day, family=[]))
        assert result.errands[0].place_id == place_id
    # 家族が送れる曜日なら、バスが無くても近いほう
    result, _ = run(request(on_day, family=["sat"]))
    assert result.errands[0].place_id == "h1"


def _status_by_day(text: str) -> dict[date, Status]:
    """G・Y・R を月曜から順に。「-」は休みの日。"""
    kinds = {"G": Status.GREEN, "Y": Status.YELLOW, "R": Status.RED}
    return {MONDAY + timedelta(days=i): kinds[c] for i, c in enumerate(text) if c != "-"}


@pytest.mark.parametrize(
    ("near", "far", "times", "fixed", "expected"),
    [
        ("RRRRRRR", "RRRRRRR", 2, None, "h1"),  # どちらも行けないなら近いほう
        ("RRRRRRR", "YYYYYYY", 2, None, "h2"),  # 片道だけでも行ける所
        ("YYYYYYY", "GGRRRRR", 2, None, "h2"),  # 予定の回数だけ良い日を数える
        ("YYYYYYY", "GRRRRRR", 2, None, "h1"),  # 行けない回があるより、片道だけのほうがよい
        ("-GGGGGG", "YRRRRRR", 1, [0], "h2"),  # 決めた曜日が休みの所は「行けない」と同じ
        ("-------", "-------", 1, None, "h1"),
    ],
)
def test_choose_primary(
    near: str, far: str, times: int, fixed: list[int] | None, expected: str
) -> None:
    places = {p.id: p for p in town_places()}
    chosen = choose_primary(
        [NearbyPlace(place=places[k], distance_m=d) for k, d in (("h1", 100), ("h2", 300))],
        {"h1": _status_by_day(near), "h2": _status_by_day(far)},
        times=times,
        fixed=None if fixed is None else [MONDAY + timedelta(days=i) for i in fixed],
    )
    assert chosen is not None and chosen.place.id == expected
    assert choose_primary([], {}, times=times) is None


def test_alternative_when_a_full_day_pushes_a_visit_to_a_red_day() -> None:
    """予定が混んで赤の日に入った用事には、毎日行ける別の所を提案する。"""
    result, _ = run(
        request(
            {"category": "hospital", "times_per_week": 5},
            {"category": "supermarket", "times_per_week": 5, "weekdays": WEEKDAYS},
            {"category": "city_office", "times_per_week": 5, "weekdays": WEEKDAYS},
        )
    )
    assert result.errands[0].place_id == "h1"
    alt = next(t for t in result.todo if t.kind is TodoKind.ALTERNATIVE_PLACE)
    assert (alt.errand_id, alt.place_id) == ("e1", "h2")


def test_fixed_place_gets_no_alternative() -> None:
    result, _ = run(request({**DAILY_HOSPITAL, "place_id": "h1"}))
    assert result.errands[0].candidate_place_ids == ["h1"]
    assert all(t.kind is not TodoKind.ALTERNATIVE_PLACE for t in result.todo)


def test_no_alternative_when_nothing_red_is_assigned() -> None:
    result, _ = run(request({"category": "hospital", "times_per_week": 1}, family=[]))
    assert result.errands[0].assigned_days[0].weekday() < 5  # 緑の平日に入る
    assert all(t.kind is not TodoKind.ALTERNATIVE_PLACE for t in result.todo)
    assert result.family_burden.one_ways == 0


def test_missing_place_and_assumptions() -> None:
    result, _ = run(
        request(
            {"category": "pharmacy", "times_per_week": 1},
            {"category": "city_office", "times_per_week": 1},
            family=[],
        )
    )
    pharmacy, office = result.errands
    assert pharmacy.place_id is None and pharmacy.days == []
    assert pharmacy.unassigned == pharmacy.times_per_week == 1
    assert office.place_id == "u1"
    text = "\n".join(result.assumptions)
    assert "用事1：行き先が見つからない" in text
    assert "e1：1週間に入れられなかった回数 1" in text
    assert "営業時間が分からない行き先は 09:00〜17:00" in text
    assert MSG_NO_CALENDAR in result.assumptions
    assert MSG_NO_ELEVATION in result.assumptions  # バスの経路に標高が無い
    assert result.assumptions[0] == "基準週：2027-01-18〜2027-01-24"


def test_daily_limit_leaves_visits_unassigned() -> None:
    result, _ = run(
        request(
            DAILY_HOSPITAL,
            {"category": "supermarket", "times_per_week": 7},
            {"category": "city_office", "times_per_week": 7},
        )
    )
    assert all(len(d.visits) <= 2 for d in result.week)
    assert sum(e.unassigned for e in result.errands) == 7


def test_support_rules_that_do_not_count() -> None:
    special = rule("special", type="special_fare", value_unit="yen", value_min=100)
    maybe = rule("maybe", conditions={"min_age": 80})  # 75〜84歳の区分では分からない
    too_old = rule("too-old", conditions={"min_age": 90})
    result, _ = run(
        request({"category": "hospital", "times_per_week": 1}),
        support_rules=[special, maybe, too_old],
        support_table_empty=False,
    )
    assert any("special" in a for a in result.assumptions)
    assert result.week_cost.applied_support_ids == []
    check = [t for t in result.todo if t.kind is TodoKind.CHECK_SUPPORT]
    assert [t.support_id for t in check] == ["maybe"]
    assert all(t.support_id != "too-old" for t in result.todo)


def test_car_seconds_fallback() -> None:
    assert car_seconds(CarRoute(distance_m=1000, duration_s=200, geometry=""), 30) == 200
    assert car_seconds(CarRoute(distance_m=1000, geometry=""), 30) == 120


def test_unknown_fare_route_shows_fare_unknown() -> None:
    """運賃の無い路線（運賃 None）を使うと、0 円にせず「運賃不明」と分かる（API の形まで）。"""
    from rehearsal.api.convert import to_week, to_week_cost

    result, _ = run(request(DAILY_H1), TownPlanners(h1_fare=None))
    assert MSG_FARE_UNKNOWN in result.assumptions
    cost = result.week_cost
    assert cost.fare_unknown_leg_ids
    assert all(result_leg_is_bus(result, i) for i in cost.fare_unknown_leg_ids)
    # 運賃不明のバスは額にも内訳にも入らない（タクシーの分だけ）
    transit = next(i for i in cost.without_support.items if i.category.value == "transit")
    assert transit.amount_yen == 0 and transit.leg_ids == []
    bus_visits = [v for d in result.week for v in d.visits if v.outbound_by is TravelBy.TRANSIT]
    assert bus_visits and all(v.outbound and v.outbound.fare_unknown for v in bus_visits)

    out = to_week_cost(result, [], 7000)
    assert out.fare_unknown and out.fare_unknown_leg_ids == cost.fare_unknown_leg_ids
    trips = [v.outbound for d in to_week(result) for v in d.visits if v.outbound.by == "transit"]
    assert trips and all(t.fare_unknown for t in trips)

    known, _ = run(request(DAILY_H1))
    assert MSG_FARE_UNKNOWN not in known.assumptions
    assert not to_week_cost(known, [], 7000).fare_unknown


def test_errand_with_chosen_weekdays_and_time() -> None:
    """自分で決めた曜日と時刻の予定が、そのとおりに1週間に入り。"""
    result, _ = run(
        request(
            {
                "category": "hospital",
                "weekdays": ["thu", "mon"],
                "stay_minutes": 60,
                "window": {"start": "10:00", "end": "11:00"},
            },
            family=[],
        )
    )
    errand = result.errands[0]
    assert errand.times_per_week == 2
    visits = [(d.weekday, v) for d in result.week for v in d.visits]
    assert [w for w, _ in visits] == ["mon", "thu"]
    assert {(v.errand_start.hour, v.errand_end.hour) for _, v in visits} == {(10, 11)}
    # ほかの曜日の判定も返す（「この曜日なら行ける」を画面で出すため）
    assert len(errand.days) == 7


def test_chosen_weekday_when_the_place_is_closed() -> None:
    # 行き先が開く前の時刻
    early = {"start": "05:00", "end": "05:30"}
    result, _ = run(
        request(
            {
                "category": "hospital",
                "times_per_week": 1,
                "weekdays": ["sun"],
                "stay_minutes": 30,
                "window": early,
            }
        )
    )
    errand = result.errands[0]
    assert errand.assigned_days == []
    assert errand.unassigned == 1
    assert not errand.days[6].available
    assert [r.value for r in errand.days[6].reasons] == ["PLACE_CLOSED"]


def test_two_errands_on_one_day_do_not_overlap() -> None:
    """同じ日に2つ行くときは、1つ目から帰ってから2つ目に出る。"""
    bus = {"category": "hospital", "place_id": "h1", "weekdays": ["mon"], "stay_minutes": 30}
    on_foot = {"category": "supermarket", "place_id": "s1", "weekdays": ["mon"], "stay_minutes": 30}
    result, _ = run(request(bus, on_foot))
    first, second = result.week[0].visits
    assert [v.status for v in (first, second)] == [Status.GREEN] * 2
    assert first.return_trip is not None and second.outbound is not None
    assert first.return_trip.end_time <= second.outbound.start_time


def test_overlap_stays_when_there_is_no_other_time() -> None:
    """重ならない行き方が無ければ、元のまま（画面が注意を出す）。"""
    errand = {"category": "hospital", "place_id": "h1", "weekdays": ["mon"], "stay_minutes": 420}
    alone, _ = run(request(errand))
    both, _ = run(request(errand, errand))
    only = alone.week[0].visits[0]
    assert [v.errand_start for v in both.week[0].visits] == [only.errand_start] * 2


def test_easier_trips_are_asked_only_for_days_that_need_them() -> None:
    """行けない日だけ、あまり歩かない経路も探して、見つかれば判定し直す。"""
    town = TownPlanners()
    asked: list[str] = []

    def less_walking(queries: Any) -> dict[str, Any]:
        asked.extend(q.key for q in queries)
        # 土日には、ふつうの探し方で出てこないバスがある
        return {
            q.key: [bus_trip(q.earliest + timedelta(hours=2 if "outbound" in q.key else 5))]
            for q in queries
        }

    planners = Planners(transit=town.transit, car=town.car, less_walking=less_walking)
    result = run_rehearsal(request(DAILY_H1, family=[]), settings(), context(), planners)
    assert [d.status for d in result.errands[0].days] == [Status.GREEN] * 7
    weekend = {str(MONDAY + timedelta(days=5)), str(MONDAY + timedelta(days=6))}
    assert weekend <= {k.split("|")[2] for k in asked}
    # 平日は待ちが長くなければ聞かない
    asked.clear()
    patient = settings(less_walking_search_wait_minutes=10_000)
    run_rehearsal(request(DAILY_H1, family=[]), patient, context(), planners)
    assert {k.split("|")[2] for k in asked} == weekend


def test_on_demand_is_shown_only_when_an_errand_cannot_be_reached() -> None:
    """公共交通だけで全部行ける人には、予約の乗り物の案内を出さない。"""
    service = OnDemandService(
        municipality_code="00001",
        name="架空の乗合タクシー",
        areas="奥集落",
        how_to_use="前もって予約する",
        contact="架空町役場",
        source_url="https://example.com/",
        as_of=MONDAY,
    )

    def shown(errand: dict[str, Any]) -> bool:
        result, _ = run(request(errand), on_demand=[service])
        return TodoKind.CHECK_ON_DEMAND in {t.kind for t in result.todo}

    assert not shown({**DAILY_H1, "times_per_week": 5, "weekdays": WEEKDAYS})
    assert shown(DAILY_H1)  # 土日はバスが無い
