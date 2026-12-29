"""経路まわりの純粋な計算（ポリライン・徒歩だけの経路・時刻の絞り込み・標高のつなぎ方）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from rehearsal.core.geo import haversine_m
from rehearsal.core.polyline import decode_polyline, encode_polyline
from rehearsal.core.routing import (
    join_step_profiles,
    move_to,
    select_by_time,
    shift_itinerary,
    walk_only_itinerary,
    within_walk_limit,
)
from rehearsal.domain import Itinerary, Leg, LegMode, Location, TimeMode, WalkOptions

T0 = datetime(2027, 1, 13, 8, 0, tzinfo=UTC)
A = Location(lat=10.0, lon=20.0)
B = Location(lat=10.003, lon=20.004)


def _itinerary(start_min: int, minutes: int, walk_m: float = 100.0) -> Itinerary:
    start = T0 + timedelta(minutes=start_min)
    end = start + timedelta(minutes=minutes)
    legs = [
        Leg(
            id="w",
            mode=LegMode.WALK,
            from_name="a",
            to_name="b",
            start_time=start,
            end_time=start,
            distance_m=walk_m,
            geometry="",
        ),
        Leg(
            id="b",
            mode=LegMode.BUS,
            from_name="b",
            to_name="c",
            start_time=start,
            end_time=end,
            distance_m=500,
            geometry="",
            fare_yen=200,
        ),
    ]
    return Itinerary(start_time=start, end_time=end, legs=legs)


def test_polyline_matches_google_example() -> None:
    points = [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)]
    encoded = encode_polyline(points)
    assert encoded == "_p~iF~ps|U_ulLnnqC_mqNvxq`@"
    assert decode_polyline(encoded) == points


def test_polyline_rejects_truncated_text() -> None:
    with pytest.raises(ValueError):
        decode_polyline("_p~iF~ps|U_")


def test_walk_only_uses_straight_distance_and_speed() -> None:
    walk = WalkOptions(speed_mps=1.0)
    it = walk_only_itinerary(A, B, TimeMode.DEPART, T0, walk)
    distance = haversine_m(A.lat, A.lon, B.lat, B.lon)
    assert it.start_time == T0
    assert (it.end_time - it.start_time).total_seconds() == pytest.approx(distance, abs=1)
    assert it.legs[0].mode is LegMode.WALK
    assert decode_polyline(it.legs[0].geometry) == [(A.lat, A.lon), (B.lat, B.lon)]

    arrive = walk_only_itinerary(A, B, TimeMode.ARRIVE, T0, walk)
    assert arrive.end_time == T0
    assert arrive.start_time == T0 - (it.end_time - it.start_time)


def test_shift_and_move_keep_durations() -> None:
    it = _itinerary(0, 30)
    shifted = shift_itinerary(it, timedelta(days=2))
    assert shifted.start_time == it.start_time + timedelta(days=2)
    assert [leg.duration_s for leg in shifted.legs] == [leg.duration_s for leg in it.legs]
    moved = move_to(it, TimeMode.ARRIVE, T0 + timedelta(hours=3))
    assert moved.end_time == T0 + timedelta(hours=3)


def test_select_by_time_depart_and_arrive() -> None:
    its = [_itinerary(m, 20) for m in (90, 0, 30, 60)]
    depart = select_by_time(its, TimeMode.DEPART, T0 + timedelta(minutes=10), limit=2)
    assert [it.start_time for it in depart] == [
        T0 + timedelta(minutes=30),
        T0 + timedelta(minutes=60),
    ]
    arrive = select_by_time(its, TimeMode.ARRIVE, T0 + timedelta(minutes=85), limit=2)
    # 08:30-08:50 と 09:00-09:20 だけが 09:25 までに着く。遅いほうから2本、出発順に並べる
    assert [it.end_time for it in arrive] == [
        T0 + timedelta(minutes=50),
        T0 + timedelta(minutes=80),
    ]


def test_within_walk_limit() -> None:
    near, far = _itinerary(0, 10, walk_m=300), _itinerary(0, 10, walk_m=1500)
    assert within_walk_limit([near, far], 1000) == [near]


def test_join_step_profiles_offsets_by_step_distance() -> None:
    steps = [(100.0, [(0.0, 10.0), (100.0, 12.0)]), (50.0, [(0.0, 12.0), (50.0, 20.0)])]
    assert join_step_profiles(steps) == [(0.0, 10.0), (100.0, 12.0), (150.0, 20.0)]
    assert join_step_profiles([(10.0, [])]) is None


def test_leg_rejects_elevation_on_bus_and_naive_times() -> None:
    with pytest.raises(ValidationError):
        Leg(
            id="x",
            mode=LegMode.BUS,
            from_name="a",
            to_name="b",
            start_time=T0,
            end_time=T0,
            distance_m=1,
            geometry="",
            elevation_profile=[(0.0, 1.0)],
        )
    with pytest.raises(ValidationError):
        Leg(
            id="x",
            mode=LegMode.WALK,
            from_name="a",
            to_name="b",
            start_time=datetime(2027, 1, 13, 8, 0),
            end_time=datetime(2027, 1, 13, 8, 5),
            distance_m=1,
            geometry="",
        )
