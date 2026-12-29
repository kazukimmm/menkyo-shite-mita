"""統合テスト：架空町のグラフで動いている OTP に問い合わせる（pytest のマーク integration）。

    make otp-build-sample && make otp-up && make test-integration

OTP の場所は OTP_URL（空なら http://localhost:8080）。普段の make test では動かさない。
住所・行き先・日付はサンプルデータ（data/fixtures）と GTFS から読み、コードに書かない。
"""

from __future__ import annotations

import csv
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from rehearsal.adapters.common import FIXTURES_DIR
from rehearsal.adapters.factory import build_adapters
from rehearsal.adapters.routing import OtpRoutingEngine
from rehearsal.domain import Itinerary, LegMode, Location, PlaceCategory, TimeMode, WalkOptions
from rehearsal.ports import RoutingUnavailableError
from rehearsal.settings import Settings

pytestmark = pytest.mark.integration

DEFAULT_OTP_URL = "http://localhost:8080"
# 架空町の中なら、どの家からも病院が見つかる半径
RADIUS_M = 5000
# 歩く距離で経路を落とさない（ここでは経路が出るかを確かめる）
NO_LIMIT = WalkOptions(max_distance_m=100_000)


@pytest.fixture(scope="module")
def settings() -> Settings:
    # .env は読むが、DATA_MODE は架空町（fixture）に固定する
    return Settings(data_mode="fixture", region=None)


@pytest.fixture(scope="module")
def engine(settings: Settings) -> Iterator[OtpRoutingEngine]:
    with httpx.Client() as client:
        otp = OtpRoutingEngine(settings.otp_url or DEFAULT_OTP_URL, client=client)
        try:
            otp.check()
        except RoutingUnavailableError as e:
            pytest.fail(f"OTP が動いていません（make otp-build-sample && make otp-up）：{e}")
        yield otp


def _first_weekday_in_feed(settings: Settings) -> date:
    """架空町の GTFS の期間の、最初の水曜日（平日ダイヤの日）。"""
    path = settings.repo_root / FIXTURES_DIR / "gtfs" / "feed_info.txt"
    with path.open(encoding="utf-8") as f:
        start = datetime.strptime(next(csv.DictReader(f))["feed_start_date"], "%Y%m%d").date()
    return start + timedelta(days=(2 - start.weekday()) % 7)


def _homes_and_hospitals(settings: Settings) -> list[tuple[str, Location, Location]]:
    adapters = build_adapters(settings)
    assert adapters.region.is_sample
    cases = []
    for _, home, row in adapters.geocoder.entries:  # type: ignore[attr-defined]
        nearby = adapters.places.find_nearby(
            home.lat, home.lon, radius_m=RADIUS_M, categories=[PlaceCategory.HOSPITAL]
        )
        hospital = nearby[PlaceCategory.HOSPITAL][0].place
        cases.append(
            (
                row["id"],
                Location(lat=home.lat, lon=home.lon, label=row["label"]),
                Location(lat=hospital.lat, lon=hospital.lon, label=hospital.name),
            )
        )
    assert len(cases) == 3
    return cases


def _plan_day(
    engine: OtpRoutingEngine, settings: Settings, origin: Location, destination: Location
) -> list[Itinerary]:
    tz = ZoneInfo(settings.load_region().timezone)
    day = _first_weekday_in_feed(settings)
    found: list[Itinerary] = []
    for clock in (time(6, 0), time(8, 0), time(10, 0), time(14, 0)):
        when = datetime.combine(day, clock, tzinfo=tz)
        found += engine.plan_transit(origin, destination, TimeMode.DEPART, when, NO_LIMIT)
    return found


def test_every_sample_home_reaches_a_hospital(engine: OtpRoutingEngine, settings: Settings) -> None:
    for home_id, home, hospital in _homes_and_hospitals(settings):
        itineraries = _plan_day(engine, settings, home, hospital)
        assert itineraries, f"{home_id} から病院への経路が出ない"
        assert any(it.has_transit for it in itineraries), f"{home_id} からバスの経路が出ない"
        car = engine.plan_car(home, hospital)
        assert car is not None
        assert car.distance_m > 0


def test_walk_legs_have_elevation(engine: OtpRoutingEngine, settings: Settings) -> None:
    """結果は docs/open-questions.md の「OTP の徒歩区間の標高」に書く。"""
    walk_legs = [
        leg
        for _, home, hospital in _homes_and_hospitals(settings)
        for it in _plan_day(engine, settings, home, hospital)
        for leg in it.legs
        if leg.mode is LegMode.WALK and leg.distance_m > 50
    ]
    assert walk_legs
    with_profile = [leg for leg in walk_legs if leg.elevation_profile]
    assert len(with_profile) == len(walk_legs), "標高の入らない徒歩区間がある"
    rises = [
        max(e for _, e in leg.elevation_profile) - min(e for _, e in leg.elevation_profile)
        for leg in with_profile
        if leg.elevation_profile
    ]
    assert max(rises) > 10, "坂のある徒歩区間でも標高差が出ない"


def test_bus_legs_have_gtfs_fares(engine: OtpRoutingEngine, settings: Settings) -> None:
    """結果は docs/open-questions.md の「OTP の運賃」に書く。"""
    gtfs = settings.repo_root / FIXTURES_DIR / "gtfs"
    with (gtfs / "fare_attributes.txt").open(encoding="utf-8") as f:
        prices = {r["fare_id"]: round(float(r["price"])) for r in csv.DictReader(f)}
    with (gtfs / "fare_rules.txt").open(encoding="utf-8") as f:
        fares = {r["route_id"]: prices[r["fare_id"]] for r in csv.DictReader(f)}

    bus_legs = [
        leg
        for _, home, hospital in _homes_and_hospitals(settings)
        for it in _plan_day(engine, settings, home, hospital)
        for leg in it.legs
        if leg.is_transit
    ]
    assert bus_legs
    for leg in bus_legs:
        assert leg.fare_yen == fares[str(leg.route_id)], f"{leg.route_id} の運賃が GTFS と違う"
    assert len({leg.route_id for leg in bus_legs}) >= 2, "2路線とも通る経路がない"
