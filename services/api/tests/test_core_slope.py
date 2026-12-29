from __future__ import annotations

from datetime import timedelta

import pytest

from rehearsal.core.slope import (
    apply_slope,
    extra_walk_seconds,
    find_steep_sections,
    segments,
    uphill_rise_m,
)
from rehearsal_testkit import at, bus, bus_trip, flat, itinerary, settings, slope, walk, walk_trip

S = settings()


def test_segments_skip_points_that_do_not_move_forward() -> None:
    segs = segments([(0, 10), (10, 11), (10, 30), (5, 0), (20, 12)])
    assert [(s.start_m, s.end_m, s.rise_m) for s in segs] == [(0, 10, 1), (10, 20, 1)]
    assert segs[0].grade_percent == pytest.approx(10.0)


def test_uphill_counts_only_rises() -> None:
    profile = [(0.0, 10.0), (100.0, 20.0), (200.0, 5.0), (300.0, 8.0)]
    assert uphill_rise_m(profile) == pytest.approx(13.0)
    assert extra_walk_seconds(profile, 10) == 130
    assert extra_walk_seconds(None, 10) == 0
    assert extra_walk_seconds([], 10) == 0


def test_steep_sections_threshold_and_length() -> None:
    # 0-50m は 12%（急坂）、50-60m は 20% だが続きなので合わせる、60-100m は平ら
    profile = [(0.0, 0.0), (50.0, 6.0), (60.0, 8.0), (100.0, 8.0)]
    sections = find_steep_sections(
        "leg", profile, threshold_percent=10, min_length_m=20, counts_downhill=False
    )
    assert len(sections) == 1
    s = sections[0]
    assert (s.leg_id, s.start_m, s.end_m) == ("leg", 0.0, 60.0)
    assert s.grade_percent == pytest.approx(13.3, abs=0.1)
    assert s.max_grade_percent == pytest.approx(20.0)


def test_short_steep_bits_are_ignored_and_threshold_is_inclusive() -> None:
    short = [(0.0, 0.0), (10.0, 2.0), (100.0, 2.0)]
    assert (
        find_steep_sections(
            "l", short, threshold_percent=10, min_length_m=20, counts_downhill=False
        )
        == []
    )
    exact = [(0.0, 0.0), (100.0, 10.0)]  # ちょうど 10%
    assert (
        len(
            find_steep_sections(
                "l", exact, threshold_percent=10, min_length_m=20, counts_downhill=False
            )
        )
        == 1
    )


def test_downhill_is_counted_only_when_asked() -> None:
    down = [(0.0, 20.0), (100.0, 5.0)]
    assert (
        find_steep_sections("l", down, threshold_percent=10, min_length_m=20, counts_downhill=False)
        == []
    )
    found = find_steep_sections(
        "l", down, threshold_percent=10, min_length_m=20, counts_downhill=True
    )
    assert found[0].grade_percent == pytest.approx(-15.0)


def test_walk_before_the_bus_starts_earlier() -> None:
    it = bus_trip(at(9), walk_before=200, profile_before=slope(200, 6), profile_after=flat(50))
    result = apply_slope(it, S, avoid_steep=False)
    assert result.extra_seconds == 60
    assert result.itinerary.start_time == it.start_time - timedelta(seconds=60)
    assert result.itinerary.legs[0].end_time == it.legs[0].end_time  # バスの時刻は変わらない
    assert result.itinerary.end_time == it.end_time
    assert result.usable and not result.missing_elevation


def test_walk_after_the_bus_arrives_later() -> None:
    it = bus_trip(at(9), walk_after=200, profile_before=flat(100), profile_after=slope(200, 30))
    result = apply_slope(it, S, avoid_steep=False)
    assert result.itinerary.end_time == it.end_time + timedelta(seconds=300)
    assert result.itinerary.start_time == it.start_time
    # 15% の上り坂 → 急坂
    assert [s.leg_id for s in result.steep_sections] == ["w2"]
    assert result.usable


def test_avoid_steep_blocks_the_itinerary() -> None:
    it = bus_trip(at(9), walk_after=200, profile_before=flat(100), profile_after=slope(200, 30))
    assert apply_slope(it, S, avoid_steep=True).blocked_by_steep
    assert not apply_slope(it, S, avoid_steep=True).usable


def test_transfer_walk_that_misses_the_next_bus() -> None:
    b1 = bus(at(9), at(9, 20), leg_id="b1")
    transfer = walk(at(9, 20), at(9, 22), 120, slope(120, 13), "w")
    b2 = bus(at(9, 24), at(9, 40), leg_id="b2")
    result = apply_slope(itinerary(b1, transfer, b2), S, avoid_steep=False)
    assert result.connection_lost  # 130 秒延びて 9:24:10 に着く → 9:24 発に間に合わない
    assert not result.usable
    just = walk(at(9, 20), at(9, 22), 120, slope(120, 12), "w")  # ちょうど 9:24 に着く
    assert not apply_slope(itinerary(b1, just, b2), S, avoid_steep=False).connection_lost
    ok = apply_slope(
        itinerary(b1, walk(at(9, 20), at(9, 22), 120, flat(120), "w"), b2), S, avoid_steep=False
    )
    assert not ok.connection_lost


def test_walk_only_is_delayed_in_order() -> None:
    it = walk_trip(at(9), 300, slope(300, 3))
    result = apply_slope(it, S, avoid_steep=False)
    assert result.itinerary.start_time == at(9)
    assert result.itinerary.end_time == it.end_time + timedelta(seconds=30)


def test_missing_elevation_passes_without_correction() -> None:
    it = bus_trip(at(9))  # 標高なし
    result = apply_slope(it, S, avoid_steep=True)
    assert result.missing_elevation
    assert result.extra_seconds == 0
    assert result.itinerary == it
    assert result.usable


def test_slope_already_counted_by_the_engine_is_replaced_not_added() -> None:
    # 100m を平らなら100秒。エンジンが坂の分 35 秒を足した時間（135秒）を返してきた。上りは 10m
    raw = walk(at(9), at(9) + timedelta(seconds=135), 100, slope(100, 10)).model_copy(
        update={"engine_slope_seconds": 35.0}
    )
    result = apply_slope(itinerary(raw), S, avoid_steep=False)
    # 100秒 ＋ 上り10m × 10秒。135秒 ＋ 100秒 にはしない
    assert result.itinerary.end_time == at(9) + timedelta(seconds=200)
    assert result.extra_seconds == 100


def test_same_walk_is_reused_but_keeps_its_own_leg() -> None:
    profile = [(0.0, 0.0), (50.0, 6.0), (100.0, 6.0)]

    def found(leg_id: str, threshold: float) -> list[tuple[str, float]]:
        sections = find_steep_sections(
            leg_id, profile, threshold_percent=threshold, min_length_m=20, counts_downhill=False
        )
        return [(s.leg_id, s.end_m) for s in sections]

    assert found("a", 10) == [("a", 50.0)]
    assert found("b", 10) == [("b", 50.0)]
    assert found("b", 15) == []  # しきい値が違えば計算し直す


def test_copied_legs_share_the_names_of_their_fields() -> None:
    a, b = (walk(at(9), at(9, 2), leg_id=i).model_copy(update={"id": f"{i}2"}) for i in "ab")
    assert (a.id, b.id) == ("a2", "b2")
    assert a.__pydantic_fields_set__ is b.__pydantic_fields_set__
    assert "engine_slope_seconds" not in a.model_fields_set  # 入れていない項目は、入れていないまま
    ride = bus(at(9), at(9, 20)).model_copy()
    assert ride.model_fields_set != a.model_fields_set
