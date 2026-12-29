"""経路まわりの純粋な計算（偽物の経路エンジンと OTP の変換が使う）。"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta

from rehearsal.core.geo import haversine_m
from rehearsal.core.polyline import encode_polyline
from rehearsal.domain import (
    ElevationPoint,
    Itinerary,
    Leg,
    LegMode,
    Location,
    TimeMode,
    WalkOptions,
)

DEFAULT_ORIGIN_NAME = "出発地"
DEFAULT_DESTINATION_NAME = "目的地"
WALK_ONLY_LEG_ID = "walk-only"


def walk_only_itinerary(
    origin: Location,
    destination: Location,
    time_mode: TimeMode,
    when: datetime,
    walk_options: WalkOptions,
) -> Itinerary:
    """直線距離と歩く速さから「徒歩だけの経路」を作る（道のりではなく直線）。"""
    distance = haversine_m(origin.lat, origin.lon, destination.lat, destination.lon)
    duration = timedelta(seconds=round(distance / walk_options.speed_mps))
    start = when if time_mode is TimeMode.DEPART else when - duration
    end = start + duration
    leg = Leg(
        id=WALK_ONLY_LEG_ID,
        mode=LegMode.WALK,
        from_name=origin.label or DEFAULT_ORIGIN_NAME,
        to_name=destination.label or DEFAULT_DESTINATION_NAME,
        start_time=start,
        end_time=end,
        distance_m=round(distance, 1),
        geometry=encode_polyline([(origin.lat, origin.lon), (destination.lat, destination.lon)]),
    )
    return Itinerary(start_time=start, end_time=end, legs=[leg])


def shift_itinerary(itinerary: Itinerary, delta: timedelta) -> Itinerary:
    """経路の時刻をまとめてずらす（区間の長さは変えない）。"""
    legs = [
        leg.model_copy(
            update={"start_time": leg.start_time + delta, "end_time": leg.end_time + delta}
        )
        for leg in itinerary.legs
    ]
    return Itinerary(
        start_time=itinerary.start_time + delta, end_time=itinerary.end_time + delta, legs=legs
    )


def move_to(itinerary: Itinerary, time_mode: TimeMode, when: datetime) -> Itinerary:
    """出発（DEPART）か到着（ARRIVE）が when になるようにずらす（徒歩だけの経路用）。"""
    anchor = itinerary.start_time if time_mode is TimeMode.DEPART else itinerary.end_time
    return shift_itinerary(itinerary, when - anchor)


def within_walk_limit(itineraries: Iterable[Itinerary], max_distance_m: float) -> list[Itinerary]:
    """歩く合計が上限以下の経路だけを残す。"""
    return [it for it in itineraries if it.walk_distance_m <= max_distance_m + 1e-6]


def select_by_time(
    itineraries: Iterable[Itinerary], time_mode: TimeMode, when: datetime, limit: int
) -> list[Itinerary]:
    """when に合う経路を limit 本まで、出発の早い順で返す。

    DEPART：when 以降に出発するもののうち早いもの。ARRIVE：when までに着くもののうち遅いもの。
    """
    ordered = sorted(itineraries, key=lambda it: (it.start_time, it.end_time))
    if time_mode is TimeMode.DEPART:
        return [it for it in ordered if it.start_time >= when][:limit]
    fitting = [it for it in ordered if it.end_time <= when]
    latest = sorted(fitting, key=lambda it: (it.end_time, it.start_time))[-limit:] if limit else []
    return sorted(latest, key=lambda it: (it.start_time, it.end_time))


def join_step_profiles(
    steps: Sequence[tuple[float, Sequence[ElevationPoint]]],
) -> list[ElevationPoint] | None:
    """曲がり角ごと（step）の標高を、区間の始まりからの距離につなぐ。

    steps は (その step の長さ m, [(step の始まりからの距離 m, 標高 m)]) の並び。
    標高が1点も無ければ None。
    """
    profile: list[ElevationPoint] = []
    offset = 0.0
    for step_distance, points in steps:
        for distance, elevation in points:
            # 標高は 1cm まで残す。点は約 10m おきなので、10cm に丸めると勾配が 1% ずれ、
            # 急な坂の判定が変わってしまう
            point = (round(offset + distance, 1), round(elevation, 2))
            # 前の step の終わりと同じ地点（や戻る点）は重ねない
            if profile and point[0] <= profile[-1][0]:
                continue
            profile.append(point)
        offset += step_distance
    return profile or None


def merge_itineraries(*groups: Iterable[Itinerary]) -> list[Itinerary]:
    """経路をまとめる。同じ便に同じ歩き方で乗るものは1つにする（歩く道が違えば両方残す）。"""
    merged: dict[tuple[object, ...], Itinerary] = {}
    for it in (it for group in groups for it in group):
        rides = ((leg.trip_id, leg.from_name) for leg in it.legs if leg.is_transit)
        key = (it.start_time, it.end_time, round(it.walk_distance_m), *rides)
        merged.setdefault(key, it)
    return sorted(merged.values(), key=lambda it: (it.start_time, it.end_time))
