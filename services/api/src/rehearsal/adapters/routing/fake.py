"""偽物の経路エンジン：保存したシナリオ（data/fixtures/routing）を返す。

- 出発地・目的地がシナリオの地点の近く（既定 30m 以内）で、日の種類（平日・土日）が合えば、
  そのシナリオの経路を問い合わせの日付にずらし、時刻で絞って返す
- 合うシナリオが無ければ、直線距離と歩く速さから作った「徒歩だけの経路」を1本返す
- 乱数も現在時刻も使わないので、同じ問い合わせには毎回同じ結果を返す
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from rehearsal.adapters.common import SamplePolicy
from rehearsal.adapters.routing.scenarios import DayType, RoutingScenario, load_scenarios
from rehearsal.core.geo import haversine_m
from rehearsal.core.polyline import encode_polyline
from rehearsal.core.routing import (
    move_to,
    select_by_time,
    shift_itinerary,
    walk_only_itinerary,
    within_walk_limit,
)
from rehearsal.domain import (
    CarRoute,
    DatasetStatus,
    DepartureSearch,
    Itinerary,
    Location,
    TimeMode,
    WalkOptions,
)
from rehearsal.domain.routing import is_weekday
from rehearsal.ports import Storage

# 仮: シナリオの地点と同じ場所とみなす距離
MATCH_RADIUS_M = 30.0
# 仮: 1回に返す経路の数（OTP の first と同じ）
DEFAULT_LIMIT = 3
# 仮: 偽物の車の道のり＝直線距離×この係数、速さは時速 30km
CAR_DETOUR_FACTOR = 1.3
CAR_SPEED_MPS = 30_000 / 3600


def require_aware(when: datetime) -> None:
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError("時刻はタイムゾーン付きで渡してください")


class FakeRoutingEngine:
    implemented = True

    name = "fake"

    def __init__(
        self,
        scenarios: list[RoutingScenario],
        *,
        timezone: str,
        match_radius_m: float = MATCH_RADIUS_M,
        limit: int = DEFAULT_LIMIT,
    ) -> None:
        self._scenarios = scenarios
        self._tz = ZoneInfo(timezone)
        self._radius = match_radius_m
        self._limit = limit

    @classmethod
    def from_storage(
        cls, storage: Storage, prefix: str, *, timezone: str, policy: SamplePolicy
    ) -> FakeRoutingEngine:
        return cls(load_scenarios(storage, prefix, policy=policy), timezone=timezone)

    @property
    def scenarios(self) -> list[RoutingScenario]:
        return list(self._scenarios)

    def describe(self) -> DatasetStatus:
        count = len(self._scenarios)
        note = None if count else "シナリオなし（どの組み合わせも徒歩だけの経路を返す）"
        return DatasetStatus(
            name="経路シナリオ",
            count=count,
            note=note,
            is_sample=all(s.is_sample for s in self._scenarios) and count > 0,
        )

    def check(self) -> None:
        return None

    def find_scenario(
        self, origin: Location, destination: Location, day_type: DayType
    ) -> RoutingScenario | None:
        """地点が近く、日の種類が合うシナリオのうち、ずれの合計が最も小さいもの。"""
        best: tuple[float, RoutingScenario] | None = None
        for s in self._scenarios:
            if s.day_type != day_type:
                continue
            d_from = haversine_m(origin.lat, origin.lon, s.origin.lat, s.origin.lon)
            d_to = haversine_m(
                destination.lat, destination.lon, s.destination.lat, s.destination.lon
            )
            if d_from > self._radius or d_to > self._radius:
                continue
            if best is None or d_from + d_to < best[0]:
                best = (d_from + d_to, s)
        return best[1] if best else None

    def _scenario_on(
        self, origin: Location, destination: Location, when: datetime
    ) -> tuple[RoutingScenario | None, list[Itinerary]]:
        """合うシナリオと、その公共交通の経路を when の日付にずらしたもの（歩く距離で絞らない）。"""
        require_aware(when)
        local = when.astimezone(self._tz)
        day_type: DayType = "weekday" if is_weekday(local) else "weekend"
        scenario = self.find_scenario(origin, destination, day_type)
        if scenario is None:
            return None, []
        days = timedelta(days=(local.date() - scenario.reference_date).days)
        return scenario, [shift_itinerary(it, days) for it in scenario.transit_itineraries]

    def plan_transit(
        self,
        origin: Location,
        destination: Location,
        time_mode: TimeMode,
        when: datetime,
        walk_options: WalkOptions,
    ) -> list[Itinerary]:
        scenario, candidates = self._scenario_on(origin, destination, when)
        if scenario is None:
            return [walk_only_itinerary(origin, destination, time_mode, when, walk_options)]
        if scenario.walk_only is not None:
            candidates.append(move_to(scenario.walk_only, time_mode, when))
        allowed = within_walk_limit(candidates, walk_options.max_distance_m)
        return select_by_time(allowed, time_mode, when, self._limit)

    def search_departures(
        self,
        origin: Location,
        destination: Location,
        earliest: datetime,
        search_window: timedelta,
        walk_options: WalkOptions,
    ) -> DepartureSearch:
        """plan_transit と同じ経路（時間帯の後の経路も混じる）。便が無いかはシナリオで見る。"""
        itineraries = self.plan_transit(
            origin, destination, TimeMode.DEPART, earliest, walk_options
        )
        _, transit = self._scenario_on(origin, destination, earliest)
        end = earliest + search_window
        return DepartureSearch(
            itineraries=itineraries,
            none_in_window=not any(earliest <= it.start_time <= end for it in transit),
        )

    def plan_car(self, origin: Location, destination: Location) -> CarRoute:
        straight = haversine_m(origin.lat, origin.lon, destination.lat, destination.lon)
        distance = straight * CAR_DETOUR_FACTOR
        return CarRoute(
            distance_m=round(distance, 1),
            duration_s=round(distance / CAR_SPEED_MPS),
            geometry=encode_polyline(
                [(origin.lat, origin.lon), (destination.lat, destination.lon)]
            ),
        )
