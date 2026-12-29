from __future__ import annotations

from datetime import date, timedelta

from rehearsal.core.weekly import ErrandDays, assign_week
from rehearsal.domain.rehearsal import Status
from rehearsal_testkit import MONDAY

WEEK = [MONDAY + timedelta(days=i) for i in range(7)]
G, Y, R, F = Status.GREEN, Status.YELLOW, Status.RED, Status.FAMILY


def days(*statuses: Status | None) -> dict[date, Status]:
    return {d: s for d, s in zip(WEEK, statuses, strict=False) if s is not None}


def test_green_days_come_first() -> None:
    errand = ErrandDays("e1", 2, days(R, Y, G, R, G, None, None))
    result = assign_week([errand], WEEK, max_per_day=2)
    assert result.days["e1"] == [WEEK[2], WEEK[4]]
    assert result.unassigned["e1"] == 0


def test_yellow_before_red_and_same_day_only_once() -> None:
    errand = ErrandDays("e1", 3, days(R, Y, R, None, None, None, None))
    result = assign_week([errand], WEEK, max_per_day=5)
    assert result.days["e1"] == [WEEK[0], WEEK[1], WEEK[2]]
    errand = ErrandDays("e1", 4, days(G, G, None, None, None, None, None))
    result = assign_week([errand], WEEK, max_per_day=5)
    assert result.days["e1"] == [WEEK[0], WEEK[1]]
    assert result.unassigned["e1"] == 2


def test_daily_limit_is_respected() -> None:
    all_green = days(G, G, None, None, None, None, None)
    errands = [ErrandDays(f"e{i}", 2, all_green) for i in range(3)]
    result = assign_week(errands, WEEK, max_per_day=2)
    per_day = [sum(d in v for v in result.days.values()) for d in WEEK]
    assert max(per_day) <= 2
    assert sum(result.unassigned.values()) == 2


def test_family_days_are_used_first() -> None:
    """家族が送れる日（F）は、バスで行ける日（G）より先に使う。上限を超える分は次の日へ。"""
    e1 = ErrandDays("e1", 1, days(G, G, G, G, G, F, G))
    e2 = ErrandDays("e2", 2, days(Y, G, None, None, None, F, None))
    result = assign_week([e1, e2], WEEK, max_per_day=2)
    assert result.days["e1"] == [WEEK[5]]
    assert result.days["e2"] == [WEEK[1], WEEK[5]]


def test_visits_of_one_errand_are_spread_out() -> None:
    errand = ErrandDays("e1", 2, days(G, G, G, G, G, None, None))
    result = assign_week([errand], WEEK, max_per_day=2)
    assert result.days["e1"] == [WEEK[0], WEEK[4]]


def test_scarce_errands_choose_first() -> None:
    # e2 は水曜しか緑が無い。e1 が先に水曜を埋めても、e2 が入れるようにする
    e1 = ErrandDays("e1", 1, days(G, G, G, G, G, None, None))
    e2 = ErrandDays("e2", 1, days(None, None, G, None, None, None, None))
    result = assign_week([e1, e2], WEEK, max_per_day=1)
    assert result.days["e2"] == [WEEK[2]]
    assert result.days["e1"] != [WEEK[2]]


def test_fixed_days_are_all_used_whatever_the_status() -> None:
    """曜日を決めた用事は、赤の日でも、1日の上限を超えても、その曜日すべてに入れる。"""
    fixed = ErrandDays("e1", 2, days(R, G, G, Y, G, None, None), frozenset({WEEK[0], WEEK[3]}))
    other = ErrandDays("e2", 1, days(G, R, None, None, None, None, None))
    result = assign_week([other, fixed], WEEK, max_per_day=1)
    assert result.days["e1"] == [WEEK[0], WEEK[3]]
    assert result.unassigned["e1"] == 0
    # 決めた用事が先。月曜は上限なので、もう1つは赤の火曜へ
    assert result.days["e2"] == [WEEK[1]]


def test_fixed_day_that_is_closed_is_left_out_and_counted() -> None:
    errand = ErrandDays("e1", 2, days(G, G, G, None, None, None, None), frozenset(WEEK[2:4]))
    result = assign_week([errand], WEEK, max_per_day=2)
    assert result.days["e1"] == [WEEK[2]]
    assert result.unassigned["e1"] == 1


def test_an_errand_that_can_move_makes_room_for_one_that_cannot() -> None:
    """バスが週2日だけのとき：別の日でもよい用事は、その日しか行けない用事に日をゆずる。"""
    tue, sun = WEEK[1], WEEK[6]
    both = days(R, G, R, R, R, R, G)
    hospital = ErrandDays("e1", 1, days(R, G, R, R, R, R, R))
    shopping = ErrandDays("e2", 2, both)
    pharmacy = ErrandDays("e3", 1, both)
    result = assign_week([hospital, shopping, pharmacy], WEEK, max_per_day=2)
    assert result.days == {"e1": [tue], "e2": [tue, sun], "e3": [sun]}


def test_making_room_never_moves_a_fixed_day_or_breaks_the_limit() -> None:
    fixed = ErrandDays("e1", 1, days(G, G, None, None, None, None, None), frozenset({WEEK[0]}))
    other = ErrandDays("e2", 1, days(G, None, None, None, None, None, None))
    result = assign_week([fixed, other], WEEK, max_per_day=1)
    assert result.days == {"e1": [WEEK[0]], "e2": []}
    assert result.unassigned["e2"] == 1
