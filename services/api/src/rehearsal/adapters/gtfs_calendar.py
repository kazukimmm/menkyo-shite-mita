"""GTFS の運行日（calendar.txt と calendar_dates.txt）を読む。

架空の地域は data/fixtures/gtfs（展開したもの）、本物の地域は pipeline の validate-gtfs が
「使う」とした zip（clean/gtfs/<フィードの id>.zip）を読む。
無ければ None（基準週は祝日だけを避けて選ぶ）。
"""

from __future__ import annotations

import csv
import io
import threading
import zipfile
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date, datetime

from rehearsal.adapters.common import FIXTURES_DIR
from rehearsal.core.base_week import merge_calendars
from rehearsal.data_files import CLEAN_GTFS, FEED_STATUS_KEY, read_feed_status, region_key
from rehearsal.domain import BBox, RegionConfig
from rehearsal.domain.dataset import FeedState, FeedStatus
from rehearsal.domain.rehearsal import ServiceCalendar, ServicePeriod
from rehearsal.ports import Storage

CALENDAR = "calendar.txt"
CALENDAR_DATES = "calendar_dates.txt"
FEED_INFO = "feed_info.txt"
STOPS = "stops.txt"
STOP_TIMES = "stop_times.txt"
# pickup_type / drop_off_type：乗れない・降りられない
NOT_AVAILABLE = "1"
DAY_COLUMNS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
ADDED, REMOVED = "1", "2"


@dataclass(frozen=True)
class FeedFiles:
    """時刻表1つぶんの、使う表の中身（無い表は入れない）。"""

    name: str
    texts: dict[str, str]


def load_feeds(
    storage: Storage,
    region: RegionConfig,
    wanted: Collection[str] = (CALENDAR, CALENDAR_DATES, FEED_INFO),
) -> list[FeedFiles]:
    feeds = []
    if region.is_sample:
        folder = f"{FIXTURES_DIR}/gtfs"
        texts = {
            name: storage.read_bytes(f"{folder}/{name}").decode("utf-8-sig")
            for name in wanted
            if storage.exists(f"{folder}/{name}")
        }
        return [FeedFiles(folder, texts)]
    for feed in region.gtfs_feeds:
        key = region_key(region.id, f"{CLEAN_GTFS}/{feed.id}.zip")
        if not storage.exists(key):
            continue
        with zipfile.ZipFile(io.BytesIO(storage.read_bytes(key))) as z:
            names = set(z.namelist())
            texts = {n: z.read(n).decode("utf-8-sig") for n in wanted if n in names}
        feeds.append(FeedFiles(feed.id, texts))
    return feeds


def _date(text: str) -> date:
    return datetime.strptime(text.strip(), "%Y%m%d").date()


def _rows(text: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))


def parse_service_calendar(
    calendar_txt: str | None, calendar_dates_txt: str | None
) -> ServiceCalendar:
    """時刻表1つぶんの運行日。便の番号（service_id）は時刻表の中でだけ通じるので、1つずつ読む。"""
    periods = []
    known: set[str] = set()
    for row in _rows(calendar_txt or ""):
        known.add(row["service_id"].strip())
        weekdays = frozenset(i for i, c in enumerate(DAY_COLUMNS) if row[c].strip() == "1")
        periods.append(
            ServicePeriod(
                start=_date(row["start_date"]), end=_date(row["end_date"]), weekdays=weekdays
            )
        )
    # calendar.txt にある便の追加・運休は日ごとに、無い便（日付だけで書かれた便）は便ごとにまとめる
    added: set[date] = set()
    removed: set[date] = set()
    by_service: dict[str, set[date]] = {}
    for row in _rows(calendar_dates_txt or ""):
        day = _date(row["date"])
        service = row["service_id"].strip()
        is_added = row["exception_type"].strip() == ADDED
        if service in known:
            (added if is_added else removed).add(day)
        elif is_added:
            by_service.setdefault(service, set()).add(day)
    return ServiceCalendar(
        periods=periods,
        added=frozenset(added),
        removed=frozenset(removed),
        date_services=tuple(frozenset(by_service[s]) for s in sorted(by_service)),
    )


def _feed_calendars(storage: Storage, region: RegionConfig) -> dict[str, ServiceCalendar]:
    return {
        feed.name: parse_service_calendar(feed.texts.get(CALENDAR), feed.texts.get(CALENDAR_DATES))
        for feed in load_feeds(storage, region)
        if CALENDAR in feed.texts or CALENDAR_DATES in feed.texts
    }


def load_service_calendar(storage: Storage, region: RegionConfig) -> ServiceCalendar | None:
    return merge_calendars(_feed_calendars(storage, region).values())


@dataclass(frozen=True)
class RideStop:
    """便が停まる1か所。"""

    lat: float
    lon: float
    can_board: bool
    can_alight: bool


RidePattern = tuple[RideStop, ...]


def parse_ride_patterns(stops_txt: str, stop_times_txt: str) -> frozenset[RidePattern]:
    """停まり方の型（停まる所の並びと、乗れる・降りられるか）。同じ型の便は1つにまとめる。"""
    places = {
        r["stop_id"]: (float(r["stop_lat"]), float(r["stop_lon"]))
        for r in _rows(stops_txt)
        if r.get("stop_lat") and r.get("stop_lon")
    }
    trips: dict[str, list[tuple[int, RideStop]]] = {}
    for r in _rows(stop_times_txt):
        if r["stop_id"] not in places:
            continue
        lat, lon = places[r["stop_id"]]
        stop = RideStop(
            lat=lat,
            lon=lon,
            can_board=(r.get("pickup_type") or "").strip() != NOT_AVAILABLE,
            can_alight=(r.get("drop_off_type") or "").strip() != NOT_AVAILABLE,
        )
        trips.setdefault(r["trip_id"], []).append((int(r["stop_sequence"]), stop))
    return frozenset(
        tuple(stop for _, stop in sorted(items, key=lambda x: x[0])) for items in trips.values()
    )


def usable_inside(patterns: Collection[RidePattern], box: BBox) -> bool:
    """box の中だけで乗って降りられる便があるか。"""
    for pattern in patterns:
        inside = [s for s in pattern if box.contains(s.lat, s.lon)]
        boarded = False
        for stop in inside:
            if boarded and stop.can_alight:
                return True
            boarded = boarded or stop.can_board
    return False


class NearbyCalendars:
    """自宅と行き先の近くで使える時刻表だけの運行日を作る。

    遠くの町の曜日別のバスのせいで、どの曜日も「別の時刻表の日」と扱われるのを防ぐ。
    停留所の読み取りは重いので、最初に使うときに1回だけ行う。
    """

    def __init__(self, storage: Storage, region: RegionConfig) -> None:
        self._storage = storage
        self._region = region
        self._patterns: dict[str, frozenset[RidePattern]] | None = None
        self._lock = threading.Lock()

    def _load(self) -> dict[str, frozenset[RidePattern]]:
        with self._lock:
            if self._patterns is None:
                self._patterns = {
                    f.name: parse_ride_patterns(f.texts[STOPS], f.texts[STOP_TIMES])
                    for f in load_feeds(self._storage, self._region, (STOPS, STOP_TIMES))
                    if STOPS in f.texts and STOP_TIMES in f.texts
                }
            return self._patterns

    def near(self, points: Collection[tuple[float, float]], margin_km: float) -> ServiceCalendar:
        """points（緯度・経度）をすべて囲む四角と余白の中で使える時刻表の運行日。"""
        lats, lons = [p[0] for p in points], [p[1] for p in points]
        tiny = 1e-6  # 1点だけでも四角になるように
        box = BBox(
            west=min(lons) - tiny, south=min(lats) - tiny,
            east=max(lons) + tiny, north=max(lats) + tiny,
        ).expand_km(margin_km)  # fmt: skip
        patterns = self._load()
        used = [
            calendar
            for name, calendar in _feed_calendars(self._storage, self._region).items()
            # 停留所を読めない時刻表は、念のため使うとみなす
            if name not in patterns or usable_inside(patterns[name], box)
        ]
        return merge_calendars(used) or ServiceCalendar(periods=[])


@dataclass(frozen=True)
class FeedInfo:
    """時刻表（GTFS）の版と有効な期間（feed_info.txt）。"""

    folder: str
    publisher: str | None
    version: str | None
    start: date | None
    end: date | None


def _optional_date(text: str | None) -> date | None:
    if not text or not text.strip():
        return None
    try:
        return _date(text)
    except ValueError:
        return None


def parse_feed_info(folder: str, text: str) -> FeedInfo | None:
    rows = _rows(text)
    if not rows:
        return None
    row = rows[0]
    return FeedInfo(
        folder=folder,
        publisher=(row.get("feed_publisher_name") or "").strip() or None,
        version=(row.get("feed_version") or "").strip() or None,
        start=_optional_date(row.get("feed_start_date")),
        end=_optional_date(row.get("feed_end_date")),
    )


def load_feed_infos(storage: Storage, region: RegionConfig) -> list[FeedInfo]:
    """地域の時刻表ごとの feed_info.txt。無いものは飛ばす。"""
    infos = []
    for feed in load_feeds(storage, region):
        if FEED_INFO not in feed.texts:
            continue
        info = parse_feed_info(feed.name, feed.texts[FEED_INFO])
        if info is not None:
            infos.append(info)
    return infos


def load_feed_states(storage: Storage, region: RegionConfig) -> list[FeedState]:
    """時刻表の一覧（使っているものと、期限切れで対象外のもの）。

    pipeline が書いた一覧（FEED_STATUS_KEY）を読む。無ければ、置いてある時刻表をすべて使用中とする。
    """
    key = region_key(region.id, FEED_STATUS_KEY)
    if not region.is_sample and storage.exists(key):
        return read_feed_status(storage.read_bytes(key)).feeds
    names = {f.id: f.name for f in region.gtfs_feeds}
    return [
        FeedState(
            id=info.folder.rsplit("/", 1)[-1],
            name=names.get(info.folder) or info.publisher or info.folder,
            status=FeedStatus.USED,
            valid_from=info.start,
            valid_to=info.end,
        )
        for info in load_feed_infos(storage, region)
    ]
