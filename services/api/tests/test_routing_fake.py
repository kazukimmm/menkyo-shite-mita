"""偽物の経路エンジン：保存したシナリオを返し、無い組み合わせは徒歩だけの経路を返す。"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from rehearsal.adapters.factory import build_adapters
from rehearsal.adapters.routing import FakeRoutingEngine, RoutingScenario
from rehearsal.core.geo import haversine_m
from rehearsal.domain import LegMode, Location, TimeMode, WalkOptions
from rehearsal.domain.routing import is_weekday
from rehearsal.settings import Settings

MakeSettings = Callable[..., Settings]
NO_LIMIT = WalkOptions(max_distance_m=100_000)


@pytest.fixture
def engine(make_settings: MakeSettings) -> FakeRoutingEngine:
    routing = build_adapters(make_settings()).routing
    assert isinstance(routing, FakeRoutingEngine)
    return routing


@pytest.fixture
def tz(make_settings: MakeSettings) -> ZoneInfo:
    return ZoneInfo(make_settings().load_region().timezone)


def _loc(point: object) -> Location:
    return Location(lat=point.lat, lon=point.lon, label=point.label)  # type: ignore[attr-defined]


def _with_transit(engine: FakeRoutingEngine) -> list[RoutingScenario]:
    return [s for s in engine.scenarios if s.transit_itineraries]


def test_fixture_scenarios_cover_homes_and_places_both_ways(engine: FakeRoutingEngine) -> None:
    scenarios = engine.scenarios
    assert scenarios and all(s.is_sample for s in scenarios)
    assert {s.day_type for s in scenarios} == {"weekday", "weekend"}
    pairs = {(s.origin.id, s.destination.id) for s in scenarios}
    # 平日と土日の両方がある
    for day_type in ("weekday", "weekend"):
        assert {
            (s.origin.id, s.destination.id) for s in scenarios if s.day_type == day_type
        } == pairs
    # 行き（家→行き先）があれば、帰り（行き先→家）もある
    assert all((b, a) in pairs for a, b in pairs)
    assert _with_transit(engine), "公共交通の経路が入ったシナリオがありません"
    status = engine.describe()
    assert status.count == len(scenarios) and status.is_sample


def test_depart_returns_scenario_itineraries_in_order(
    engine: FakeRoutingEngine, tz: ZoneInfo
) -> None:
    for s in _with_transit(engine):
        when = datetime.combine(s.reference_date, time(5, 0), tzinfo=tz)
        result = engine.plan_transit(
            _loc(s.origin), _loc(s.destination), TimeMode.DEPART, when, NO_LIMIT
        )
        assert result, f"{s.origin.id}→{s.destination.id}"
        assert all(it.start_time >= when for it in result)
        assert [it.start_time for it in result] == sorted(it.start_time for it in result)
        assert any(it.has_transit for it in result)


def test_same_question_gives_same_answer(engine: FakeRoutingEngine, tz: ZoneInfo) -> None:
    s = _with_transit(engine)[0]
    when = datetime.combine(s.reference_date, time(9, 0), tzinfo=tz)
    args = (_loc(s.origin), _loc(s.destination), TimeMode.DEPART, when, NO_LIMIT)
    assert engine.plan_transit(*args) == engine.plan_transit(*args)


def test_other_weekday_is_shifted_to_that_date(engine: FakeRoutingEngine, tz: ZoneInfo) -> None:
    s = _with_transit(engine)[0]
    day = s.reference_date + timedelta(days=7)
    assert is_weekday(datetime.combine(day, time(0), tzinfo=tz))
    when = datetime.combine(day, time(5, 0), tzinfo=tz)
    result = engine.plan_transit(
        _loc(s.origin), _loc(s.destination), TimeMode.DEPART, when, NO_LIMIT
    )
    transit = [it for it in result if it.has_transit]
    first = min(s.transit_itineraries, key=lambda it: it.start_time)
    assert transit[0].start_time == first.start_time + timedelta(days=7)
    assert transit[0].legs[1].trip_id == first.legs[1].trip_id


def test_arrive_returns_itineraries_ending_by_the_time(
    engine: FakeRoutingEngine, tz: ZoneInfo
) -> None:
    s = _with_transit(engine)[0]
    when = datetime.combine(s.reference_date, time(12, 0), tzinfo=tz)
    result = engine.plan_transit(
        _loc(s.origin), _loc(s.destination), TimeMode.ARRIVE, when, NO_LIMIT
    )
    assert result and all(it.end_time <= when for it in result)
    walk_only = [it for it in result if not it.has_transit]
    assert all(it.end_time == when for it in walk_only)


def test_max_walk_distance_drops_long_walks(engine: FakeRoutingEngine, tz: ZoneInfo) -> None:
    s = max(
        (s for s in engine.scenarios if s.walk_only is not None),
        key=lambda s: s.walk_only.walk_distance_m if s.walk_only else 0,
    )
    assert s.walk_only is not None
    limit = WalkOptions(max_distance_m=s.walk_only.walk_distance_m - 1)
    when = datetime.combine(s.reference_date, time(9, 0), tzinfo=tz)
    result = engine.plan_transit(_loc(s.origin), _loc(s.destination), TimeMode.DEPART, when, limit)
    assert all(it.walk_distance_m <= limit.max_distance_m for it in result)
    assert all(it.has_transit for it in result)


def test_weekend_without_scenario_falls_back_to_walking(
    engine: FakeRoutingEngine, tz: ZoneInfo
) -> None:
    weekday_only = FakeRoutingEngine(
        [s for s in engine.scenarios if s.day_type == "weekday"], timezone=tz.key
    )
    s = weekday_only.scenarios[0]
    saturday = s.reference_date + timedelta(days=(5 - s.reference_date.weekday()) % 7)
    when = datetime.combine(saturday, time(9, 0), tzinfo=tz)
    origin, destination = _loc(s.origin), _loc(s.destination)
    result = weekday_only.plan_transit(origin, destination, TimeMode.DEPART, when, NO_LIMIT)
    assert len(result) == 1 and [leg.mode for leg in result[0].legs] == [LegMode.WALK]


def test_weekend_scenario_is_used_on_saturday(engine: FakeRoutingEngine, tz: ZoneInfo) -> None:
    weekend = [s for s in _with_transit(engine) if s.day_type == "weekend"]
    assert weekend, "土日に公共交通の経路が入ったシナリオがありません"
    s = weekend[0]
    when = datetime.combine(s.reference_date + timedelta(days=7), time(5, 0), tzinfo=tz)
    result = engine.plan_transit(
        _loc(s.origin), _loc(s.destination), TimeMode.DEPART, when, NO_LIMIT
    )
    assert any(it.has_transit for it in result)
    assert all(it.start_time.date() == when.date() for it in result if it.has_transit)


def test_search_departures_matches_plan_transit_and_knows_empty_windows(
    engine: FakeRoutingEngine, tz: ZoneInfo
) -> None:
    s = _with_transit(engine)[0]
    origin, destination = _loc(s.origin), _loc(s.destination)
    first = min(it.start_time for it in s.transit_itineraries)
    when = datetime.combine(s.reference_date, time(0, 0), tzinfo=tz)
    found = engine.search_departures(origin, destination, when, timedelta(days=1), NO_LIMIT)
    assert found.itineraries == engine.plan_transit(
        origin, destination, TimeMode.DEPART, when, NO_LIMIT
    )
    assert not found.none_in_window
    # 最初の便より前に終わる時間帯には便が無い
    before = engine.search_departures(
        origin, destination, when, first - when - timedelta(minutes=1), NO_LIMIT
    )
    assert before.none_in_window
    # 歩く距離で外れても、便があることは分かる
    tight = engine.search_departures(
        origin, destination, when, timedelta(days=1), WalkOptions(max_distance_m=0.01)
    )
    assert not any(it.has_transit for it in tight.itineraries)
    assert not tight.none_in_window


def test_unknown_pair_falls_back_to_straight_line_walk(tz: ZoneInfo) -> None:
    engine = FakeRoutingEngine([], timezone=tz.key)
    origin = Location(lat=35.0, lon=135.0)
    destination = Location(lat=35.009, lon=135.0)
    walk = WalkOptions(speed_mps=0.8)
    when = datetime(2027, 1, 13, 10, 0, tzinfo=tz)
    [it] = engine.plan_transit(origin, destination, TimeMode.DEPART, when, walk)
    distance = haversine_m(35.0, 135.0, 35.009, 135.0)
    assert it.legs[0].distance_m == pytest.approx(distance, abs=0.1)
    assert (it.end_time - when).total_seconds() == pytest.approx(distance / 0.8, abs=1)
    assert engine.describe().count == 0


def test_naive_datetime_is_rejected(engine: FakeRoutingEngine) -> None:
    s = engine.scenarios[0]
    with pytest.raises(ValueError):
        engine.plan_transit(
            _loc(s.origin), _loc(s.destination), TimeMode.DEPART, datetime(2027, 1, 13, 9), NO_LIMIT
        )


def test_fake_car_route(engine: FakeRoutingEngine) -> None:
    s = engine.scenarios[0]
    route = engine.plan_car(_loc(s.origin), _loc(s.destination))
    straight = haversine_m(s.origin.lat, s.origin.lon, s.destination.lat, s.destination.lon)
    assert route.distance_m >= straight
    assert route.duration_s and route.duration_s > 0


def test_real_mode_fake_has_no_scenarios(make_settings: MakeSettings) -> None:
    routing = build_adapters(make_settings(data_mode="real")).routing
    assert isinstance(routing, FakeRoutingEngine)
    assert routing.scenarios == []
