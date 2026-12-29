from __future__ import annotations

from datetime import date, timedelta

import pytest

from rehearsal.core.base_week import (
    MSG_NO_CALENDAR,
    BaseWeekError,
    FeedPeriod,
    expired_feeds,
    is_special_day,
    monday_of,
    normally_served,
    select_base_week,
    served,
    timetable_key,
    week_problem,
)
from rehearsal.domain.rehearsal import ServiceCalendar, ServicePeriod

START = date(2026, 4, 1)
END = date(2027, 3, 31)
WEEKDAYS = frozenset(range(5))
WEEKEND = frozenset({5, 6})
MONDAY = date(2027, 1, 11)


def calendar(**kw: frozenset[date]) -> ServiceCalendar:
    return ServiceCalendar(
        periods=[
            ServicePeriod(start=START, end=END, weekdays=WEEKDAYS),
            ServicePeriod(start=START, end=END, weekdays=WEEKEND),
        ],
        **kw,
    )


def week_of(monday: date) -> list[date]:
    return [monday + timedelta(days=i) for i in range(7)]


def test_monday_of() -> None:
    assert monday_of(date(2027, 1, 17)) == MONDAY  # 日曜日 → その週の月曜日
    assert monday_of(MONDAY) == MONDAY


def test_uses_the_preferred_week_when_nothing_is_special() -> None:
    result = select_base_week(calendar(), set(), MONDAY + timedelta(days=2), 4)
    assert result.dates == week_of(MONDAY)
    assert result.skipped_weeks == []
    assert result.assumptions == []


def test_skips_a_week_with_a_holiday() -> None:
    result = select_base_week(calendar(), {MONDAY}, MONDAY, 4)
    assert result.dates[0] == MONDAY + timedelta(weeks=1)
    assert result.skipped_weeks == [MONDAY]
    assert "1 週を飛ばし" in result.assumptions[0]


def test_week_made_only_of_holidays_is_skipped() -> None:
    """祝日だけの週（7日とも祝日）も飛ばす。"""
    holidays = set(week_of(MONDAY))
    result = select_base_week(calendar(), holidays, MONDAY, 4)
    assert result.dates == week_of(MONDAY + timedelta(weeks=1))


def test_raises_when_every_week_has_a_holiday() -> None:
    holidays = {MONDAY + timedelta(weeks=k) for k in range(3)}
    with pytest.raises(BaseWeekError):
        select_base_week(calendar(), holidays, MONDAY, 3)


def test_skips_a_week_with_special_service() -> None:
    removed = MONDAY + timedelta(days=3)
    result = select_base_week(calendar(removed=frozenset({removed})), set(), MONDAY, 4)
    assert result.dates[0] == MONDAY + timedelta(weeks=1)
    added = MONDAY + timedelta(days=5)
    result = select_base_week(calendar(added=frozenset({added})), set(), MONDAY, 4)
    assert result.dates[0] == MONDAY + timedelta(weeks=1)


def test_week_outside_the_feed_is_not_used() -> None:
    last_monday = monday_of(END)
    problem = week_problem(week_of(last_monday), calendar(), set())
    assert problem == "時刻表の期間の外"
    with pytest.raises(BaseWeekError):
        select_base_week(calendar(), set(), last_monday, 1)


def test_week_without_any_service_is_not_used() -> None:
    empty = ServiceCalendar(periods=[ServicePeriod(start=START, end=END, weekdays=frozenset())])
    assert week_problem(week_of(MONDAY), empty, set()) == "運行が1日もない"
    assert week_problem(week_of(MONDAY), ServiceCalendar(periods=[]), set()) == "時刻表の期間の外"


def test_without_calendar_only_holidays_are_avoided() -> None:
    result = select_base_week(None, {MONDAY}, MONDAY, 4)
    assert result.dates[0] == MONDAY + timedelta(weeks=1)
    assert result.assumptions[0] == MSG_NO_CALENDAR


def test_served_and_special_days() -> None:
    sat = MONDAY + timedelta(days=5)
    weekday_only = ServiceCalendar(
        periods=[ServicePeriod(start=START, end=END, weekdays=WEEKDAYS)],
        added=frozenset({sat}),
        removed=frozenset({MONDAY}),
    )
    assert normally_served(weekday_only, MONDAY)
    assert not served(weekday_only, MONDAY)
    assert served(weekday_only, sat)
    assert not normally_served(weekday_only, sat)
    assert is_special_day(weekday_only, sat)
    assert not is_special_day(weekday_only, MONDAY + timedelta(days=1))


def test_timetable_key_groups_days_with_the_same_services() -> None:
    week = week_of(MONDAY)
    keys = [timetable_key(calendar(), d) for d in week]
    assert len(set(keys[:5])) == 1 and len(set(keys[5:])) == 1
    assert keys[0] != keys[5]
    # 臨時の運行・運休がある日と、運行日の情報が無い日は、その日だけ
    special = calendar(removed=frozenset({MONDAY + timedelta(days=2)}))
    assert timetable_key(special, MONDAY + timedelta(days=2)) not in {
        timetable_key(special, d) for d in week if d != MONDAY + timedelta(days=2)
    }
    assert timetable_key(None, MONDAY) != timetable_key(None, MONDAY + timedelta(days=1))


def test_date_only_services_that_repeat_weekly_are_normal() -> None:
    """calendar_dates.txt だけで書かれた毎週の便は「ふだんの運行」。1回だけの便は特別な日。"""
    base = ServiceCalendar(
        periods=[ServicePeriod(start=START, end=END, weekdays=frozenset(range(7)))]
    )
    fridays = frozenset(MONDAY + timedelta(days=4, weeks=k) for k in range(3))
    weekly = base.model_copy(update={"date_services": (fridays,)})
    assert week_problem(week_of(MONDAY), weekly, set()) is None
    # 便が走る日と走らない日は、別の時刻表として問い合わせる
    assert timetable_key(weekly, MONDAY) != timetable_key(weekly, MONDAY + timedelta(days=4))
    assert timetable_key(weekly, MONDAY) == timetable_key(weekly, MONDAY + timedelta(days=1))

    once = base.model_copy(update={"date_services": (frozenset({MONDAY}),)})
    assert week_problem(week_of(MONDAY), once, set()) == "ふだんと違う運行の日を含む"

    only_dates = ServiceCalendar(periods=[], date_services=(fridays,))
    assert served(only_dates, MONDAY + timedelta(days=4))
    assert not served(only_dates, MONDAY)


def _feed(end: date, info_end: date | None = None) -> FeedPeriod:
    every_day = frozenset(range(7))
    period = ServicePeriod(start=START, end=end, weekdays=every_day)
    return FeedPeriod(calendar=ServiceCalendar(periods=[period]), end=info_end)


def test_feeds_that_end_before_the_calculated_week_are_expired() -> None:
    sunday = MONDAY + timedelta(days=6)
    feeds = {
        "long": _feed(END),
        "last-day": _feed(sunday),  # 計算する週の最後の日まで使える
        "short": _feed(sunday - timedelta(days=1)),
        "info-only": _feed(END, info_end=MONDAY),  # 便はあっても、書かれた有効期限が短い
    }
    expired, base = expired_feeds(feeds, set(), MONDAY, 4)
    assert expired == ["info-only", "short"]
    assert base.dates == week_of(MONDAY)


def test_expired_feed_is_judged_with_the_week_that_is_really_used() -> None:
    """祝日で週がずれたら、ずれた後の週で期限を見る。"""
    feeds = {"long": _feed(END), "short": _feed(MONDAY + timedelta(days=8))}
    expired, base = expired_feeds(feeds, {MONDAY}, MONDAY, 4)
    assert base.dates[0] == MONDAY + timedelta(days=7)
    assert expired == ["short"]
