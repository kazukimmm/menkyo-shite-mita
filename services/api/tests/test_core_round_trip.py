from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from rehearsal.core.round_trip import (
    DayOutcome,
    Memo,
    assess_day,
    assess_day_around,
    errand_windows,
    weekday_of,
)
from rehearsal.domain import Itinerary, PlaceCategory, TimeWindow, Weekday
from rehearsal.domain.rehearsal import (
    Errand,
    ReasonCode,
    Status,
    WalkPreference,
)
from rehearsal_testkit import (
    MONDAY,
    TZ,
    at,
    bus,
    bus_trip,
    flat,
    itinerary,
    place,
    settings,
    slope,
    walk,
    walk_trip,
)

S = settings()
ERRAND = Errand(category=PlaceCategory.HOSPITAL, times_per_week=1)
PLACE = place(windows="daily 09:00-17:00", stay=60)
WALK = WalkPreference(max_meters=1000)
SUNDAY = MONDAY + timedelta(days=6)


def assess(
    outbound: list[Itinerary],
    returns: list[Itinerary],
    *,
    day: date = MONDAY,
    walk_pref: WalkPreference = WALK,
    **kw: Any,
) -> DayOutcome:
    return assess_day(
        errand=kw.pop("errand", ERRAND),
        place=kw.pop("place_", PLACE),
        day=day,
        outbound=outbound,
        returns=returns,
        walk=walk_pref,
        settings=kw.pop("settings_", S),
        tz=TZ,
        id_prefix="e1-p1-x",
        **kw,
    )


def test_weekday_of() -> None:
    assert weekday_of(MONDAY) is Weekday.MON
    assert weekday_of(SUNDAY) is Weekday.SUN


def test_errand_windows() -> None:
    p = place(windows="mon-fri 08:30-12:00,13:30-17:00", stay=60)
    assert errand_windows(ERRAND, p, MONDAY, S) == [(510, 720), (810, 1020)]
    assert errand_windows(ERRAND, p, SUNDAY, S) == []
    # 用事の時間帯と重ねる。滞在時間より短いものは除く
    afternoon = ERRAND.model_copy(update={"window": TimeWindow(start="11:30", end="18:00")})
    assert errand_windows(afternoon, p, MONDAY, S) == [(810, 1020)]
    long_stay = ERRAND.model_copy(update={"stay_minutes": 300})
    assert errand_windows(long_stay, p, MONDAY, S) == []
    # 営業時間が分からない行き先は既定の時間帯
    assert errand_windows(ERRAND, place(windows=None), SUNDAY, S) == [(540, 1020)]


def test_green_round_trip() -> None:
    result = assess([bus_trip(at(8))], [bus_trip(at(10, 30))])
    a = result.assessment
    assert (a.status, a.reasons, a.available) == (Status.GREEN, [], True)
    assert (a.errand_start, a.errand_end) == (at(9), at(10))
    assert result.outbound is not None and result.return_trip is not None
    # 8:24:30 に着いて 9:00 まで待つ（35.5分）＋ 乗る前の待ち 2分
    assert result.outbound.wait_minutes == 37.5
    assert result.outbound.fare_yen == 200
    assert result.outbound.leg_ids == ["e1-p1-x-out-0", "e1-p1-x-out-1", "e1-p1-x-out-2"]
    assert [leg.id for leg in result.legs] == result.outbound.leg_ids + result.return_trip.leg_ids


def test_representative_by_total_time_then_wait_then_fare() -> None:
    slow, fast = bus_trip(at(8), 20), bus_trip(at(8, 10), 10)
    assert assess([slow, fast], [bus_trip(at(11))]).outbound.start_time == fast.start_time  # type: ignore[union-attr]
    early, late = bus_trip(at(7, 30)), bus_trip(at(8))  # 所要時間は同じ → 待ちが短い方
    assert assess([early, late], [bus_trip(at(11))]).outbound.start_time == late.start_time  # type: ignore[union-attr]
    dear, cheap = bus_trip(at(8), fare=300), bus_trip(at(8), fare=200)  # 時間も待ちも同じ → 安い方
    assert assess([dear, cheap], [bus_trip(at(11))]).outbound.fare_yen == 200  # type: ignore[union-attr]


def test_waiting_for_hours_is_not_better_than_a_slightly_slower_trip() -> None:
    # 用事は 9:00〜10:00。10:10 発は 25 分、15:00 発は 20 分。乗る時間だけなら遅い便だが、5時間待つ
    soon, hours_later = bus_trip(at(10, 10), 25), bus_trip(at(15), 20)
    chosen = assess([bus_trip(at(8, 20))], [soon, hours_later]).return_trip
    assert chosen is not None and chosen.start_time == soon.start_time
    # 行きも同じ：早く着いて待つ便より、少し長く乗っても待たない便
    early, just = bus_trip(at(7, 40), 20), bus_trip(at(8, 20), 25)
    out = assess([early, just], [soon]).outbound
    assert out is not None and out.start_time == just.start_time


def test_last_return_arriving_exactly_at_the_limit_is_green() -> None:
    # 歩く60秒＋乗る前2分＋バス16分＋歩く60秒＝20分
    exact = bus_trip(at(17, 40), 16, walk_before=60, walk_after=60)
    assert exact.end_time == at(18)
    assert assess([bus_trip(at(8))], [exact]).assessment.status is Status.GREEN

    late = bus_trip(at(17, 41), 16, walk_before=60, walk_after=60)
    a = assess([bus_trip(at(8))], [late]).assessment
    assert a.status is Status.YELLOW
    assert a.reasons == [ReasonCode.NO_RETURN_TRIP]


def test_outbound_arriving_too_early_is_not_used() -> None:
    result = assess([bus_trip(at(6))], [bus_trip(at(10, 30))])  # 6:24 着、9:00 開く（60分より前）
    a = result.assessment
    assert a.status is Status.YELLOW
    assert a.reasons == [ReasonCode.NO_OUTBOUND_TRIP]
    assert result.outbound is None and result.return_trip is not None
    # 帰りの便に合わせて、用事をできるだけ遅くする
    assert (a.errand_start, a.errand_end) == (at(9, 30), at(10, 30))


def test_no_transit_and_too_far_to_walk_is_red() -> None:
    far = [walk_trip(at(6), 2000)]
    a = assess(far, far).assessment
    assert a.status is Status.RED
    assert a.reasons == [ReasonCode.NO_SERVICE_THAT_DAY, ReasonCode.TOO_FAR_WALK]
    assert (a.errand_start, a.errand_end) == (at(9), at(10))
    # どの曜日にもバスが無い場所なら「その日は運行なし」とは言わない
    b = assess(far, far, served_in_week=(False, False)).assessment
    assert b.reasons == [ReasonCode.TOO_FAR_WALK]


def test_avoid_steep_makes_the_uphill_return_unusable() -> None:
    uphill = bus_trip(
        at(11), walk_after=300, profile_before=flat(100), profile_after=slope(300, 45)
    )
    steep_walk = WalkPreference(max_meters=1000, avoid_steep=True)
    result = assess([bus_trip(at(8))], [uphill], walk_pref=steep_walk)
    assert result.assessment.status is Status.YELLOW
    assert result.assessment.reasons == [ReasonCode.TOO_STEEP]
    # 避けなければ緑（歩く時間は 450 秒延びる）
    ok = assess([bus_trip(at(8))], [uphill])
    assert ok.assessment.status is Status.GREEN
    assert ok.return_trip is not None
    assert ok.return_trip.extra_walk_seconds == 450
    assert ok.return_trip.steep_sections[0].grade_percent == 15.0


def test_return_with_too_long_walk() -> None:
    long_walk = bus_trip(at(11), walk_after=1500)
    a = assess([bus_trip(at(8))], [long_walk]).assessment
    assert (a.status, a.reasons) == (Status.YELLOW, [ReasonCode.TOO_FAR_WALK])


def test_closed_day_is_not_available() -> None:
    weekdays_only = place(windows="mon-fri 09:00-17:00")
    a = assess([bus_trip(at(8, day=SUNDAY))], [], day=SUNDAY, place_=weekdays_only).assessment
    assert not a.available
    assert a.reasons == [ReasonCode.PLACE_CLOSED]


def test_walk_only_can_leave_at_any_time() -> None:
    result = assess([walk_trip(at(6), 500)], [walk_trip(at(6), 500)])
    a = result.assessment
    assert a.status is Status.GREEN
    assert result.outbound is not None and result.return_trip is not None
    assert result.outbound.end_time == at(9)  # 開く時刻に着く
    assert result.return_trip.start_time == at(10)  # 用事の後すぐ帰る


def test_walk_only_does_not_leave_before_the_day_starts() -> None:
    early = place(windows="daily 06:00-17:00")
    result = assess([walk_trip(at(5), 1000)], [walk_trip(at(5), 1000)], place_=early)
    assert result.outbound is not None
    assert result.outbound.start_time == at(6)
    assert result.assessment.errand_start == at(6) + timedelta(seconds=1000)


def test_missed_connection_counts_as_no_trip() -> None:
    b1 = bus(at(8), at(8, 20), leg_id="b1")
    transfer = walk(at(8, 20), at(8, 22), 120, slope(120, 30), "w")
    b2 = bus(at(8, 24), at(8, 40), leg_id="b2")
    a = assess([itinerary(b1, transfer, b2)], [bus_trip(at(11))]).assessment
    assert (a.status, a.reasons) == (Status.YELLOW, [ReasonCode.NO_OUTBOUND_TRIP])


def test_unknown_fare_and_missing_elevation_are_reported() -> None:
    result = assess([bus_trip(at(8), fare=None)], [bus_trip(at(11))])
    assert result.fare_unknown
    assert result.missing_elevation
    assert result.outbound is not None and result.outbound.fare_yen == 0
    assert result.outbound.fare_unknown  # 0 円でも「運賃不明」と分かる
    assert result.return_trip is not None and not result.return_trip.fare_unknown
    flat_trip = bus_trip(at(8), profile_before=flat(100), profile_after=flat(50))
    clean = assess(
        [flat_trip], [bus_trip(at(11), profile_before=flat(100), profile_after=flat(50))]
    )
    assert not clean.fare_unknown and not clean.missing_elevation


def test_red_when_nothing_fits_the_window() -> None:
    a = assess([bus_trip(at(6))], [bus_trip(at(7))]).assessment
    assert a.status is Status.RED
    assert a.reasons == [ReasonCode.NO_OUTBOUND_TRIP, ReasonCode.NO_RETURN_TRIP]


def test_walking_there_is_timed_for_the_bus_back() -> None:
    """歩いて行くときは、帰りの便に合わせて家を出る（用事のあと、長く待たない）。"""
    day = assess([walk_trip(at(8), 500)], [bus_trip(at(15))])
    assert day.assessment.errand_start == at(14)
    assert day.assessment.errand_end == at(15)
    assert day.return_trip is not None and day.return_trip.wait_minutes == 2  # バス停での2分だけ


def test_busy_hours_are_avoided() -> None:
    def around(*busy: tuple[datetime, datetime]) -> DayOutcome | None:
        return assess_day_around(
            errand=ERRAND,
            place=PLACE,
            day=MONDAY,
            outbound=[bus_trip(at(9)), bus_trip(at(13))],
            returns=[bus_trip(at(11)), bus_trip(at(15))],
            walk=WALK,
            settings=S,
            tz=TZ,
            id_prefix="e1-p1-x",
            served_in_week=(True, True),
            busy=busy,
            ride=timedelta(minutes=10),
        )

    morning, afternoon = around(), around((at(8), at(12)))
    assert morning is not None and morning.outbound is not None
    assert afternoon is not None and afternoon.outbound is not None
    assert morning.outbound.start_time < at(12) <= afternoon.outbound.start_time
    assert around((at(8), at(17))) is None  # 空いている時間が無い


def test_memo_keeps_only_the_current_way_of_walking() -> None:
    # 歩き方ごとに全部持つと、街なかでは1回の計算で数百MBになる
    memo, trips = Memo(), [bus_trip(at(9))]
    first = memo.make_options(trips, "e1", WalkPreference(max_meters=500), settings())
    assert memo.make_options(trips, "e1", WalkPreference(max_meters=500), settings()) is first
    for meters in (800, 1000, 1500):
        memo.make_options(trips, "e1", WalkPreference(max_meters=meters), settings())
    assert len(memo.options) == 1
    again = memo.make_options(trips, "e1", WalkPreference(max_meters=500), settings())
    assert again == first


def test_walk_that_looks_like_the_limit_on_the_screen_is_fine() -> None:
    """画面は 10m 単位。300.7m は「300m」と出るので、上限 300m でも歩ける。"""

    def ok(meters: float) -> bool:
        trip = bus_trip(at(9), walk_before=meters - 100, walk_after=100)
        limit = WalkPreference(max_meters=300)
        return Memo().make_options([trip], "e1", limit, settings())[0].walk_ok

    assert ok(300) and ok(300.7) and ok(304.9)
    assert not ok(305) and not ok(310)
