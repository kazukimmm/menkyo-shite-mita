from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta

from rehearsal.domain import (
    CarRoute,
    DatasetStatus,
    DepartureSearch,
    Itinerary,
    Location,
    TimeMode,
    WalkOptions,
)
from rehearsal.domain.rehearsal import CarQuery, TripQuery
from rehearsal.planning import EnginePlanners, collect_departures
from rehearsal_testkit import at, bus_trip, walk_trip

A = Location(lat=1.0, lon=2.0)
B = Location(lat=1.1, lon=2.1)
WALK = WalkOptions()


class StubEngine:
    """決まった時刻表から、when 以降の便を2本と、徒歩だけの経路を返す。

    search_departures は時間帯の中の便だけを返す。hidden は「便はあるが歩く距離の上限で外れる」便
    （返さないが、時間帯に便があるとは答える）。
    """

    name = "stub"

    def __init__(self, departures: list[datetime], hidden: list[datetime] | None = None) -> None:
        self.departures = departures
        self.hidden = hidden or []
        self.asked: list[datetime] = []
        self.windows: list[timedelta] = []
        self.threads: set[int] = set()
        self.lock = threading.Lock()
        self.active = 0
        self.max_active = 0
        self.delay_s = 0.0

    def plan_transit(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk: WalkOptions,
    ) -> list[Itinerary]:
        with self.lock:
            self.asked.append(when)
            self.threads.add(threading.get_ident())
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        time.sleep(self.delay_s)
        with self.lock:
            self.active -= 1
        later = [bus_trip(d) for d in self.departures if d >= when][:2]
        return [*later, walk_trip(when, 2000)]

    def search_departures(
        self,
        origin: Location,
        destination: Location,
        earliest: datetime,
        search_window: timedelta,
        walk_options: WalkOptions,
    ) -> DepartureSearch:
        self.windows.append(search_window)
        end = earliest + search_window
        found = self.plan_transit(origin, destination, TimeMode.DEPART, earliest, walk_options)
        return DepartureSearch(
            itineraries=[it for it in found if not it.has_transit or it.start_time <= end],
            none_in_window=not any(earliest <= d <= end for d in [*self.departures, *self.hidden]),
        )

    def plan_car(self, origin: Location, destination: Location) -> CarRoute:
        return CarRoute(distance_m=1234, duration_s=300, geometry="")

    def check(self) -> None:
        return None

    implemented = True

    def describe(self) -> DatasetStatus:
        return DatasetStatus(name="stub", count=None)


def test_collects_every_departure_in_the_range() -> None:
    engine = StubEngine([at(7), at(9), at(9, 30), at(19)])
    transit, walk_only = collect_departures(
        engine,
        A,
        B,
        earliest=at(6),
        latest=at(18),
        walk=WALK,
        empty_step=timedelta(minutes=30),
    )
    assert [it.start_time for it in transit] == [at(7), at(9), at(9, 30)]  # 19時は範囲の外
    assert walk_only is not None and walk_only.start_time == at(6)
    # 9時30分の次は、便の無い時間帯を3時間ずつ飛ばして終わる
    assert engine.asked == [at(6), at(7, 1), at(9, 1), at(9, 31), at(12, 31), at(15, 31)]
    assert engine.windows[0] == timedelta(hours=3)  # 長い時間帯は max_window まで
    assert engine.windows[-1] == at(18) - at(15, 31) + timedelta(minutes=1)  # 18時ちょうども入る


def test_complete_windows_are_not_asked_again() -> None:
    """時間帯の便を全部受け取れたら、その時間帯の先から探す（便ごとに聞き直さない）。"""

    class CompleteEngine(StubEngine):
        def search_departures(
            self,
            origin: Location,
            destination: Location,
            earliest: datetime,
            search_window: timedelta,
            walk_options: WalkOptions,
        ) -> DepartureSearch:
            self.asked.append(earliest)
            end = earliest + search_window
            trips = [bus_trip(d) for d in self.departures if earliest <= d <= end]
            return DepartureSearch(
                itineraries=[*trips, walk_trip(earliest, 2000)],
                none_in_window=not trips,
                complete=True,
            )

    engine = CompleteEngine([at(7), at(7, 10), at(8), at(9), at(17), at(19)])
    transit, walk_only = collect_departures(engine, A, B, earliest=at(6), latest=at(18), walk=WALK)
    assert [it.start_time for it in transit] == [at(7), at(7, 10), at(8), at(9), at(17)]
    assert walk_only is not None
    assert engine.asked == [at(6), at(9), at(12), at(15), at(18)]


def test_no_departures_at_all() -> None:
    engine = StubEngine([])
    transit, walk_only = collect_departures(
        engine,
        A,
        B,
        earliest=at(6),
        latest=at(8),
        walk=WALK,
        empty_step=timedelta(hours=1),
    )
    assert transit == []
    assert walk_only is not None
    # 時間帯（6時〜8時1分）に便が無いと分かるので、1回で終わる
    assert engine.asked == [at(6)]


def test_skips_windows_without_departures() -> None:
    engine = StubEngine([at(7), at(16)])
    transit, _ = collect_departures(
        engine, A, B, earliest=at(6), latest=at(18), walk=WALK, max_window=timedelta(hours=2)
    )
    assert [it.start_time for it in transit] == [at(7), at(16)]
    assert engine.asked == [at(6), at(7, 1), at(9, 1), at(11, 1), at(13, 1), at(15, 1), at(16, 1)]


def test_steps_by_empty_step_when_only_walk_limit_hides_departures() -> None:
    # 便はあるのに歩く距離で外れるときは、時間帯を飛ばさず empty_step ずつ進む
    engine = StubEngine([], hidden=[at(7)])
    transit, _ = collect_departures(
        engine, A, B, earliest=at(6), latest=at(8), walk=WALK, empty_step=timedelta(hours=1)
    )
    assert transit == []
    assert engine.asked == [at(6), at(7), at(8)]


def queries(n: int) -> list[TripQuery]:
    return [
        TripQuery(key=f"q{i}", origin=A, destination=B, earliest=at(6), latest=at(10), walk=WALK)
        for i in range(n)
    ]


def test_engine_planners_answer_every_key_in_parallel() -> None:
    engine = StubEngine([at(7), at(8)])
    engine.delay_s = 0.02  # 同時に動いていることが分かるように少し待つ
    planners = EnginePlanners(engine, max_workers=4).planners()
    result = planners.transit(queries(8))
    assert sorted(result) == [f"q{i}" for i in range(8)]
    assert [it.has_transit for it in result["q0"]] == [True, True, False]  # 徒歩だけを最後に
    assert engine.max_active > 1
    cars = planners.car([CarQuery(key="c", origin=A, destination=B)])
    car = cars["c"]
    assert car is not None and car.distance_m == 1234


def test_single_query_runs_without_threads() -> None:
    engine = StubEngine([at(7)])
    result = EnginePlanners(engine, max_workers=1).transit(queries(2))
    assert len(result) == 2
    assert engine.threads == {threading.get_ident()}


def test_busy_stations_are_asked_in_shorter_windows() -> None:
    """1回で返せる本数を超えたら、1分ずつではなく、時間帯を半分にして探し直す。"""

    class BusyEngine(StubEngine):
        limit = 20

        def search_departures(
            self,
            origin: Location,
            destination: Location,
            earliest: datetime,
            search_window: timedelta,
            walk_options: WalkOptions,
        ) -> DepartureSearch:
            self.asked.append(earliest)
            end = earliest + search_window
            trips = [bus_trip(d) for d in self.departures if earliest <= d <= end]
            return DepartureSearch(
                itineraries=trips[: self.limit],
                none_in_window=not trips,
                complete=len(trips) < self.limit,
                cut_off=len(trips) >= self.limit,
            )

    every_3_minutes = [at(6) + timedelta(minutes=3 * i) for i in range(240)]
    engine = BusyEngine(every_3_minutes)
    transit, _ = collect_departures(engine, A, B, earliest=at(6), latest=at(18), walk=WALK)
    assert [it.start_time for it in transit] == [d for d in every_3_minutes if d <= at(18)]
    assert len(engine.asked) < 25


def test_too_many_departures_even_in_the_shortest_window_still_ends() -> None:
    class FullEngine(StubEngine):
        def search_departures(
            self,
            origin: Location,
            destination: Location,
            earliest: datetime,
            search_window: timedelta,
            walk_options: WalkOptions,
        ) -> DepartureSearch:
            self.asked.append(earliest)
            return DepartureSearch(
                itineraries=[bus_trip(earliest)], none_in_window=False, cut_off=True
            )

    engine = FullEngine([])
    transit, _ = collect_departures(engine, A, B, earliest=at(6), latest=at(6, 30), walk=WALK)
    assert len(transit) == 31  # 6時〜6時30分を、1分ずつ最後まで
