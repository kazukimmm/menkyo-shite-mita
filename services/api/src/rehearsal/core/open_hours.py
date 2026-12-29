"""行ける時間帯の書き方（CSV の1マスに書く形）を読む（純粋な関数）。

書き方の例::

    mon-fri 08:30-12:00,14:00-17:30; sat 08:30-12:00
    daily 09:00-21:00
    mon,wed,fri 09:00-12:00

- 「;」で区切って、曜日と時間帯を並べる。書いていない曜日は休み
- 曜日は mon tue wed thu fri sat sun、範囲は mon-fri、全部は daily
- 空欄・「不明」・unknown は「不明」（None）
"""

from __future__ import annotations

from rehearsal.domain.place import TimeWindow, Weekday

_ORDER: list[Weekday] = list(Weekday)
_UNKNOWN = {"", "不明", "unknown"}


def _parse_days(text: str) -> list[Weekday]:
    days: list[Weekday] = []
    for part in text.split(","):
        part = part.strip().lower()
        if part == "daily":
            days.extend(_ORDER)
        elif "-" in part:
            start, end = (Weekday(p) for p in part.split("-", 1))
            i, j = _ORDER.index(start), _ORDER.index(end)
            if i > j:
                raise ValueError(f"曜日の範囲が逆です：{part}")
            days.extend(_ORDER[i : j + 1])
        else:
            days.append(Weekday(part))
    return days


def _parse_windows(text: str) -> list[TimeWindow]:
    windows = []
    for part in text.split(","):
        start, end = part.strip().split("-")
        windows.append(TimeWindow(start=start, end=end))
    return sorted(windows, key=lambda w: w.start_minutes)


def parse_open_windows(text: str | None) -> dict[Weekday, list[TimeWindow]] | None:
    """書き方を読んで、曜日ごとの時間帯にする。読めないときは ValueError。"""
    if text is None or text.strip().lower() in _UNKNOWN:
        return None
    result: dict[Weekday, list[TimeWindow]] = {}
    for segment in text.split(";"):
        segment = segment.strip()
        if not segment:
            continue
        try:
            days_text, windows_text = segment.split(maxsplit=1)
            days, windows = _parse_days(days_text), _parse_windows(windows_text)
        except ValueError as e:
            raise ValueError(f"時間帯の書き方が読めません：「{segment}」（{e}）") from e
        for day in days:
            merged = result.get(day, []) + windows
            result[day] = sorted(merged, key=lambda w: w.start_minutes)
    return {day: result[day] for day in _ORDER if day in result}


def format_open_windows(windows: dict[Weekday, list[TimeWindow]] | None) -> str:
    """parse_open_windows の逆（曜日ごとに1つずつ書く）。"""
    if windows is None:
        return "不明"
    return "; ".join(
        f"{day.value} " + ",".join(f"{w.start}-{w.end}" for w in windows[day])
        for day in _ORDER
        if day in windows
    )
