"""「車なしの1週間」のテストで使う部品（区間・経路・行き先・設定・支援ルールを短く作る）。

地域固有の値は使わない（時刻は UTC、緯度経度は架空の値）。
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from rehearsal.core.open_hours import parse_open_windows
from rehearsal.domain import (
    ElevationPoint,
    Itinerary,
    Leg,
    LegMode,
    Place,
    PlaceCategory,
    SupportRule,
    TaxiFare,
)
from rehearsal.domain.rehearsal import RehearsalSettings

TZ = UTC
MONDAY = date(2027, 1, 18)  # 月曜日（どの地域の祝日でもかまわない。祝日は引数で渡す）

# テストが頼る設定は、config/rehearsal.yaml を変えても揺れないようにここで決める
TEST_SETTINGS: dict[str, Any] = {
    "walk_speed_mps": 1.0,
    "uphill_seconds_per_meter": 10,
    "steep_grade_percent": 10,
    "steep_min_length_m": 20,
    "steep_counts_downhill": False,
    "return_limit": "18:00",
    "day_start": "06:00",
    "max_early_arrival_minutes": 60,
    "less_walking_search_wait_minutes": 60,
    "walk_limit_slack_m": 5,
    "max_errands_per_day": 2,
    "base_week_start": MONDAY,
    "base_week_search_weeks": 4,
    "candidates_per_category": 3,
    "candidate_max_distance_m": 10000,
    "timetable_margin_km": 5,
    "default_open_window": {"start": "09:00", "end": "17:00"},
    "query_interval_minutes": 60,
    "query_max_walk_m": 100000,
    "taxi_speed_kmh": 30,
    "fare_round_unit_yen": 10,
    "high_cost_yen": 30000,
    "option_walk_meters": [300, 500, 800, 1000, 1500],
    "option_windows": [
        {"start": "06:00", "end": "12:00"},
        {"start": "12:00", "end": "18:00"},
    ],
}


def settings(**overrides: Any) -> RehearsalSettings:
    return RehearsalSettings.model_validate({**TEST_SETTINGS, **overrides})


def at(hour: int, minute: int = 0, day: date = MONDAY) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=TZ) + timedelta(hours=hour, minutes=minute)


def walk(
    start: datetime,
    end: datetime,
    distance_m: float = 100.0,
    profile: list[ElevationPoint] | None = None,
    leg_id: str = "w",
) -> Leg:
    return Leg(
        id=leg_id,
        mode=LegMode.WALK,
        from_name="a",
        to_name="b",
        start_time=start,
        end_time=end,
        distance_m=distance_m,
        geometry="",
        elevation_profile=profile,
    )


def bus(
    start: datetime,
    end: datetime,
    fare: int | None = 200,
    agency: str = "ag-1",
    leg_id: str = "b",
    distance_m: float = 2000.0,
) -> Leg:
    return Leg(
        id=leg_id,
        mode=LegMode.BUS,
        from_name="stop-a",
        to_name="stop-b",
        start_time=start,
        end_time=end,
        distance_m=distance_m,
        geometry="",
        route_id="r1",
        agency_id=agency,
        trip_id=f"t-{start:%H%M}",
        fare_yen=fare,
    )


def taxi(
    leg_id: str = "t", fare: int = 1000, start: str | None = "00001", end: str | None = "00001"
) -> Leg:
    return Leg(
        id=leg_id,
        mode=LegMode.TAXI,
        from_name="a",
        to_name="b",
        start_time=at(9),
        end_time=at(9, 10),
        distance_m=3000.0,
        geometry="",
        fare_yen=fare,
        from_municipality_code=start,
        to_municipality_code=end,
    )


def itinerary(*legs: Leg) -> Itinerary:
    return Itinerary(start_time=legs[0].start_time, end_time=legs[-1].end_time, legs=list(legs))


def bus_trip(
    depart: datetime,
    minutes: int = 20,
    *,
    walk_before: float = 100.0,
    walk_after: float = 50.0,
    fare: int | None = 200,
    profile_before: list[ElevationPoint] | None = None,
    profile_after: list[ElevationPoint] | None = None,
) -> Itinerary:
    """歩く → バス → 歩く（歩く時間は 1m/秒）。"""
    w1 = walk(
        depart,
        depart + timedelta(seconds=walk_before),
        walk_before,
        profile_before,
        "w1",
    )
    board = depart + timedelta(seconds=walk_before) + timedelta(minutes=2)
    b = bus(board, board + timedelta(minutes=minutes), fare=fare)
    w2 = walk(
        b.end_time, b.end_time + timedelta(seconds=walk_after), walk_after, profile_after, "w2"
    )
    return itinerary(w1, b, w2)


def walk_trip(
    depart: datetime, distance_m: float, profile: list[ElevationPoint] | None = None
) -> Itinerary:
    return itinerary(walk(depart, depart + timedelta(seconds=distance_m), distance_m, profile))


def flat(distance_m: float, height: float = 10.0) -> list[ElevationPoint]:
    return [(0.0, height), (distance_m, height)]


def slope(distance_m: float, rise_m: float, base: float = 10.0) -> list[ElevationPoint]:
    """一様な坂（上りが正）。"""
    return [(0.0, base), (distance_m, base + rise_m)]


def place(
    place_id: str = "p1",
    category: PlaceCategory = PlaceCategory.HOSPITAL,
    *,
    lat: float = 10.0,
    lon: float = 20.0,
    stay: int = 60,
    windows: str | None = "daily 09:00-17:00",
    name: str | None = None,
) -> Place:
    return Place(
        id=place_id,
        category=category,
        name=name or f"行き先{place_id}",
        lat=lat,
        lon=lon,
        municipality_code="00001",
        default_stay_minutes=stay,
        open_windows=parse_open_windows(windows),
        source="test",
        is_sample=True,
    )


def rule(support_id: str = "r1", **overrides: Any) -> SupportRule:
    data: dict[str, Any] = {
        "municipality_code": "00001",
        "support_id": support_id,
        "provider": "テスト町",
        "modes": ["bus"],
        "agency_ids": ["ag-1"],
        "applies_in_municipalities": ["00001"],
        "type": "half_fare",
        "value_unit": "percent",
        "value_min": 50,
        "value_max": 50,
        "needs_review": False,
        "source_url": "https://example.com/",
        "is_sample": True,
    }
    if "value_min" in overrides and "value_max" not in overrides:
        overrides = {**overrides, "value_max": overrides["value_min"]}
    data.update(overrides)
    return SupportRule.model_validate(data)


def taxi_fare() -> TaxiFare:
    return TaxiFare(
        initial_distance_m=1000,
        initial_fare_yen=500,
        step_distance_m=250,
        step_fare_yen=100,
        source="test",
        as_of=date(2026, 1, 1),
        detour_ratio=1.5,
    )


# --- 架空の小さな町（組み立て役のテスト用） ---

HOME_POINT = (10.0, 20.0)


def town_places() -> list[Place]:
    """h1：近い病院（平日だけバス）、h2：遠い病院（毎日バス）、s1：歩いて行ける店、
    c1：平日だけ開く診療所（毎日バス）、u1：営業時間が分からない役場（毎日バス）。"""
    return [
        place("h1", PlaceCategory.HOSPITAL, lat=10.001),
        place("h2", PlaceCategory.HOSPITAL, lat=10.003),
        place("s1", PlaceCategory.SUPERMARKET, lat=10.002, stay=30),
        place("c1", PlaceCategory.CLINIC, lat=10.002, windows="mon-fri 09:00-12:00"),
        place("u1", PlaceCategory.CITY_OFFICE, lat=10.004, windows=None),
    ]


class TownPlanners:
    """問い合わせ（TripQuery・CarQuery）に、決まった経路を返す。呼ばれた回数を数える。"""

    def __init__(self, h1_fare: int | None = 200, *, no_car_road: bool = False) -> None:
        self.transit_calls: list[list[str]] = []
        self.car_calls: list[list[str]] = []
        # 病院 h1 へのバスの運賃（None で「運賃不明」の路線にする）
        self.h1_fare = h1_fare
        # 車の道がつながらない家にする
        self.no_car_road = no_car_road

    def transit(self, queries: Any) -> dict[str, list[Itinerary]]:
        self.transit_calls.append([q.key for q in queries])
        result: dict[str, list[Itinerary]] = {}
        for q in queries:
            direction, place_id, day_text = q.key.split("|")
            day = date.fromisoformat(day_text)
            weekday = day.weekday() < 5
            trips: list[Itinerary] = []
            far_walk = walk_trip(at(6, day=day), 2000)
            if place_id == "s1":
                trips = [walk_trip(at(6, day=day), 300, flat(300))]
            elif place_id == "h1":
                if weekday:
                    hour = 8 if direction == "outbound" else 10
                    depart = at(hour, 30 if hour == 10 else 0, day=day)
                    trips = [bus_trip(depart, fare=self.h1_fare)]
                trips.append(far_walk)
            else:
                hour = 8 if direction == "outbound" else 12
                trips = [bus_trip(at(hour, day=day), fare=300), far_walk]
            result[q.key] = trips
        return result

    def car(self, queries: Any) -> dict[str, Any]:
        from rehearsal.domain import CarRoute

        self.car_calls.append([q.key for q in queries])
        if self.no_car_road:
            return {q.key: None for q in queries}
        return {q.key: CarRoute(distance_m=3000, duration_s=600, geometry="") for q in queries}
