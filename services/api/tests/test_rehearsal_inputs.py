"""計算の中心に渡す値の読み込み：設定（config/rehearsal.yaml）・祝日・GTFS の運行日。"""

from __future__ import annotations

import io
import zipfile
from datetime import date
from pathlib import Path

import pytest

from rehearsal.adapters.gtfs_calendar import (
    NearbyCalendars,
    load_service_calendar,
    parse_ride_patterns,
    parse_service_calendar,
    usable_inside,
)
from rehearsal.adapters.storage import LocalStorage
from rehearsal.data_files import CLEAN_GTFS, region_key
from rehearsal.domain import BBox
from rehearsal.regions import list_region_ids, load_region
from rehearsal.rehearsal_config import load_holidays, load_rehearsal_settings
from rehearsal.settings import find_repo_root

ROOT = find_repo_root()
CONFIG = ROOT / "config"


def test_rehearsal_settings_load_and_override() -> None:
    settings = load_rehearsal_settings(CONFIG)
    assert settings.max_errands_per_day >= 1
    changed = load_rehearsal_settings(CONFIG, max_errands_per_day=5)
    assert changed.max_errands_per_day == 5


def test_rehearsal_settings_reject_unknown_keys(tmp_path: Path) -> None:
    path = tmp_path
    (path / "rehearsal.yaml").write_text(
        (CONFIG / "rehearsal.yaml").read_text(encoding="utf-8") + "\nunknown_key: 1\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_rehearsal_settings(path)
    (path / "rehearsal.yaml").write_text("- a\n", encoding="utf-8")
    with pytest.raises(ValueError, match="読めません"):
        load_rehearsal_settings(path)


def test_holidays_load() -> None:
    holidays = load_holidays(CONFIG)
    assert holidays
    assert all(isinstance(d, date) for d in holidays)
    # 基準週の探し始めの日（設定）から探せる範囲に、祝日の一覧がある
    start = load_rehearsal_settings(CONFIG).base_week_start
    assert any(d.year == start.year for d in holidays)


CALENDAR = (
    "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
)
CALENDAR += """W,1,1,1,1,1,0,0,20260401,20270331
E,0,0,0,0,0,1,1,20260401,20270331
"""
DATES = """﻿service_id,date,exception_type
W,20270111,2
E,20270111,1
"""


def test_parse_service_calendar() -> None:
    cal = parse_service_calendar(CALENDAR, DATES)
    assert [sorted(p.weekdays) for p in cal.periods] == [[0, 1, 2, 3, 4], [5, 6]]
    assert cal.periods[0].start == date(2026, 4, 1)
    # 平日ダイヤを止めて土日ダイヤを走らせる日は、追加と運休の両方に入る
    assert cal.added == cal.removed == frozenset({date(2027, 1, 11)})
    assert parse_service_calendar(None, None).periods == []


def test_load_sample_calendar_and_real_feed_zip(tmp_path: Path) -> None:
    samples = [load_region(CONFIG / "regions", r) for r in list_region_ids(CONFIG / "regions")]
    sample = next(r for r in samples if r.is_sample)
    cal = load_service_calendar(LocalStorage(ROOT), sample)
    assert cal is not None and cal.periods

    # 本物の地域は、pipeline が検証した zip（clean/gtfs/<id>.zip）から読む
    real = next(r for r in samples if not r.is_sample and r.gtfs_feeds)
    storage = LocalStorage(tmp_path)
    assert load_service_calendar(storage, real) is None  # まだ取り込んでいない
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("calendar.txt", CALENDAR)
        z.writestr("calendar_dates.txt", DATES)
    key = region_key(real.id, f"{CLEAN_GTFS}/{real.gtfs_feeds[0].id}.zip")
    storage.write_bytes(key, buf.getvalue())
    loaded = load_service_calendar(storage, real)
    assert loaded == parse_service_calendar(CALENDAR, DATES)


def test_parse_service_calendar_separates_date_only_services() -> None:
    dates = DATES.rstrip("\n") + "\nschool_run,20270115,1\nschool_run,20270122,1\n"
    cal = parse_service_calendar(CALENDAR, dates)
    assert cal.added == parse_service_calendar(CALENDAR, DATES).added
    assert cal.date_services == (frozenset({date(2027, 1, 15), date(2027, 1, 22)}),)


STOPS = "stop_id,stop_lat,stop_lon\nA,33.50,133.50\nB,33.51,133.51\nFAR,34.50,135.50\n"


def _times(*rows: str) -> str:
    return "trip_id,stop_id,stop_sequence,pickup_type,drop_off_type\n" + "\n".join(rows) + "\n"


def test_usable_inside_needs_boarding_and_alighting_in_the_area() -> None:
    box = BBox(west=133.4, south=33.4, east=133.6, north=33.6)
    local = parse_ride_patterns(STOPS, _times("t1,A,1,,", "t1,B,2,,", "t2,A,1,0,0", "t2,B,2,0,0"))
    assert len(local) == 1  # 同じ停まり方は1つにまとまる
    assert usable_inside(local, box)
    # 遠くへ行くだけの高速バス：近くでは乗るだけで、降りられない
    express = parse_ride_patterns(STOPS, _times("t,A,1,0,1", "t,B,2,0,1", "t,FAR,3,1,0"))
    assert not usable_inside(express, box)
    assert usable_inside(express, BBox(west=133, south=33, east=136, north=35))


def test_nearby_calendars_ignore_timetables_of_far_towns() -> None:
    regions = CONFIG / "regions"
    sample = next(
        r for r in (load_region(regions, i) for i in list_region_ids(regions)) if r.is_sample
    )
    calendars = NearbyCalendars(LocalStorage(ROOT), sample)
    inside = (sample.bbox.south + 0.004, sample.bbox.west + 0.004)
    whole = load_service_calendar(LocalStorage(ROOT), sample)
    assert calendars.near([inside], 5) == whole
    assert calendars.near([(inside[0] + 1.0, inside[1] + 1.0)], 5).periods == []
