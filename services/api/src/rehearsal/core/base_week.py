"""基準の1週間（月〜日）を選ぶ。

GTFS の運行日（calendar / calendar_dates）と祝日の一覧から、
「祝日も、ふだんと違う運行（臨時運休・臨時運行）の日も含まない週」を選ぶ。
"""

from __future__ import annotations

from collections.abc import Collection, Hashable, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta

from rehearsal.domain.rehearsal import ServiceCalendar

DAYS_IN_WEEK = 7
MSG_NO_CALENDAR = "運行日の情報なし（祝日だけを避けて基準週を選んだ）"


@dataclass(frozen=True)
class FeedPeriod:
    """時刻表1つぶんの運行日と、有効期限（分からなければ None）。"""

    calendar: ServiceCalendar
    end: date | None


class BaseWeekError(ValueError):
    """条件に合う週が見つからない。"""


@dataclass(frozen=True)
class BaseWeek:
    dates: list[date]
    skipped_weeks: list[date]  # 飛ばした週の月曜日
    skip_reasons: list[str]  # skipped_weeks と同じ順の、飛ばした理由
    assumptions: list[str]


def monday_of(day: date) -> date:
    return day - timedelta(days=day.weekday())


def normally_served(calendar: ServiceCalendar, day: date) -> bool:
    """calendar.txt だけで見た、その日にふだん運行があるか。"""
    return any(p.start <= day <= p.end and day.weekday() in p.weekdays for p in calendar.periods)


def served(calendar: ServiceCalendar, day: date) -> bool:
    """calendar_dates.txt の追加・運休も入れた、その日に運行があるか。"""
    if day in calendar.added or any(day in s for s in calendar.date_services):
        return True
    return normally_served(calendar, day) and day not in calendar.removed


def timetable_key(calendar: ServiceCalendar | None, day: date) -> Hashable:
    """その日の時刻表を表す値。値が同じ日は「日付だけが違う同じ時刻表」とみなす。

    calendar.txt の行と、日付だけで書かれた便のうち、その日に走るものの組。運行日の情報が無い日と、
    calendar_dates.txt に臨時の運行・運休がある日は、その日だけの値（ほかの日と同じにしない）。
    仮: 前の日の便（24時を過ぎる時刻の便）は、次の日の問い合わせの範囲（day_start 以降）まで
    走らないとみなし、前の日の時刻表は見ない（docs/open-questions.md #48）。
    """
    if calendar is None or is_special_day(calendar, day):
        return day
    return (
        frozenset(
            i
            for i, p in enumerate(calendar.periods)
            if p.start <= day <= p.end and day.weekday() in p.weekdays
        ),
        frozenset(i for i, s in enumerate(calendar.date_services) if day in s),
    )


def in_feed_period(calendar: ServiceCalendar, day: date) -> bool:
    dates = [s for s in calendar.date_services if s]
    if not calendar.periods and not dates:
        return False
    starts = [p.start for p in calendar.periods] + [min(s) for s in dates]
    ends = [p.end for p in calendar.periods] + [max(s) for s in dates]
    return min(starts) <= day <= max(ends)


def is_special_day(calendar: ServiceCalendar, day: date) -> bool:
    """ふだんと違う運行の日（calendar_dates.txt に臨時運休・臨時運行がある日）。

    calendar_dates.txt だけで書かれた便は、前か後の週の同じ曜日にも走るなら「ふだんの運行」とみなす
    （平日の追加便や、週に2日のスクール便をこう書く時刻表がある）。
    仮: docs/open-questions.md #62
    """
    week = timedelta(days=DAYS_IN_WEEK)
    return (
        day in calendar.added
        or day in calendar.removed
        or any(
            day in s and day - week not in s and day + week not in s for s in calendar.date_services
        )
    )


def week_problem(
    week: list[date], calendar: ServiceCalendar | None, holidays: Collection[date]
) -> str | None:
    """その週を基準週にできない理由。使えるなら None。"""
    if any(d in holidays for d in week):
        return "祝日を含む"
    if calendar is None:
        return None
    if not all(in_feed_period(calendar, d) for d in week):
        return "時刻表の期間の外"
    if any(is_special_day(calendar, d) for d in week):
        return "ふだんと違う運行の日を含む"
    if not any(served(calendar, d) for d in week):
        return "運行が1日もない"
    return None


def select_base_week(
    calendar: ServiceCalendar | None,
    holidays: Collection[date],
    preferred_start: date,
    search_weeks: int,
) -> BaseWeek:
    """preferred_start を含む週から順に search_weeks 週を見て、最初に使える週を返す。"""
    start = monday_of(preferred_start)
    skipped: list[date] = []
    reasons: list[str] = []
    for k in range(search_weeks):
        monday = start + timedelta(weeks=k)
        week = [monday + timedelta(days=i) for i in range(DAYS_IN_WEEK)]
        problem = week_problem(week, calendar, holidays)
        if problem is None:
            assumptions = [] if calendar is not None else [MSG_NO_CALENDAR]
            if skipped:
                assumptions.append(
                    f"基準週：{skipped[0].isoformat()} の週から {len(skipped)} 週を飛ばし、"
                    f"{monday.isoformat()} の週を使った（祝日・特別な運行の日を避けた）"
                )
            return BaseWeek(
                dates=week, skipped_weeks=skipped, skip_reasons=reasons, assumptions=assumptions
            )
        skipped.append(monday)
        reasons.append(problem)
    raise BaseWeekError(
        f"{start.isoformat()} から {search_weeks} 週の中に、祝日などを含まない週がありません"
    )


def last_day(feed: FeedPeriod) -> date | None:
    """時刻表が使える最後の日。書かれた有効期限と、便の最後の日の早い方。"""
    c = feed.calendar
    runs = [p.end for p in c.periods] + [max(s) for s in c.date_services if s] + list(c.added)
    ends = [d for d in (feed.end, max(runs) if runs else None) if d is not None]
    return min(ends) if ends else None


def merge_calendars(calendars: Iterable[ServiceCalendar]) -> ServiceCalendar | None:
    items = list(calendars)
    if not items:
        return None
    return ServiceCalendar(
        periods=[p for c in items for p in c.periods],
        added=frozenset().union(*(c.added for c in items)),
        removed=frozenset().union(*(c.removed for c in items)),
        date_services=tuple(s for c in items for s in c.date_services),
    )


def expired_feeds(
    feeds: Mapping[str, FeedPeriod],
    holidays: Collection[date],
    preferred_start: date,
    search_weeks: int,
) -> tuple[list[str], BaseWeek]:
    """計算に使う週（基準週）の終わりより前に期限が切れる時刻表と、その基準週。

    基準週は残った時刻表から選ぶので、外すものが無くなるまで繰り返す。
    """
    left = dict(feeds)
    expired: list[str] = []
    while True:
        base = select_base_week(
            merge_calendars(f.calendar for f in left.values()),
            holidays,
            preferred_start,
            search_weeks,
        )
        now = [k for k, f in left.items() if (end := last_day(f)) and end < base.dates[-1]]
        if not now:
            return sorted(expired), base
        expired += now
        left = {k: f for k, f in left.items() if k not in now}
