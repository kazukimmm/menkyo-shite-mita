"""本物の経路エンジン（OTP）：応答の変換と、通信エラー・タイムアウトの扱い。

応答の見本は data/fixtures/otp_responses/
（make routing-scenarios が、動いている OTP から保存したもの）。
ネットワークには出ない（httpx.MockTransport）。
"""

from __future__ import annotations

import csv
import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
import pytest

from rehearsal.adapters.common import FIXTURES_DIR
from rehearsal.adapters.routing import OtpRoutingEngine
from rehearsal.adapters.routing.otp import (
    DEFAULT_TIMEOUT_S,
    DEPARTURES_QUERY,
    GRAPHQL_PATH,
    TRANSIT_QUERY,
    TRANSIT_WALK_RELUCTANCE,
    car_route_from_response,
    easy_walk_reluctance,
    iso_duration,
    itineraries_from_response,
    leg_from_otp,
    routing_error_codes,
    slope_seconds_in_otp,
    strip_feed_id,
    transit_and_walk_from_response,
)
from rehearsal.core.polyline import decode_polyline
from rehearsal.core.routing import join_step_profiles
from rehearsal.core.slope import find_steep_sections
from rehearsal.domain import LegMode, Location, TimeMode, WalkOptions
from rehearsal.ports import RoutingResponseError, RoutingTimeoutError, RoutingUnavailableError
from rehearsal.settings import find_repo_root

ROOT = find_repo_root()
RESPONSES = ROOT / FIXTURES_DIR / "otp_responses"
GTFS = ROOT / FIXTURES_DIR / "gtfs"
BASE = "http://otp.test:8080"
A = Location(lat=10.0, lon=20.0, label="家")
B = Location(lat=10.001, lon=20.001, label="病院")


def _response(prefix: str) -> dict[str, Any]:
    [path] = sorted(RESPONSES.glob(f"{prefix}*_SAMPLE.json"))
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _gtfs_fares() -> dict[str, int]:
    """GTFS の route_id → 運賃（円）。fare_attributes と fare_rules から。"""
    with (GTFS / "fare_attributes.txt").open(encoding="utf-8") as f:
        prices = {r["fare_id"]: round(float(r["price"])) for r in csv.DictReader(f)}
    with (GTFS / "fare_rules.txt").open(encoding="utf-8") as f:
        return {r["route_id"]: prices[r["fare_id"]] for r in csv.DictReader(f)}


def _engine(handler: Callable[[httpx.Request], httpx.Response]) -> OtpRoutingEngine:
    return OtpRoutingEngine(BASE, client=httpx.Client(transport=httpx.MockTransport(handler)))


def test_transit_response_becomes_itineraries() -> None:
    body = _response("transit_home-hill")
    itineraries = transit_and_walk_from_response(body, origin_name="家", destination_name="病院")
    assert len(itineraries) >= 2
    assert [it.start_time for it in itineraries] == sorted(it.start_time for it in itineraries)

    walk_only = [it for it in itineraries if not it.has_transit]
    transit = [it for it in itineraries if it.has_transit]
    assert walk_only and transit

    fares = _gtfs_fares()
    for it in transit:
        for leg in it.legs:
            assert leg.start_time.tzinfo is not None
            assert decode_polyline(leg.geometry), "線の形が空"
            if leg.mode is LegMode.BUS:
                assert leg.route_id in fares and ":" not in leg.route_id
                assert leg.fare_yen == fares[leg.route_id], "GTFS の運賃と違う"
                assert leg.agency_id and leg.trip_id and leg.from_stop_id and leg.to_stop_id
                assert leg.route_name and leg.elevation_profile is None
    # 徒歩区間には標高（距離が増えていく並び）が入る
    profiles = [
        leg.elevation_profile for it in itineraries for leg in it.legs if leg.mode is LegMode.WALK
    ]
    long_walk = max((p for p in profiles if p), key=len)
    distances = [d for d, _ in long_walk]
    assert distances == sorted(distances) and len(set(distances)) == len(distances)
    assert max(e for _, e in long_walk) > min(e for _, e in long_walk), "坂なのに標高が平ら"


def test_walking_better_than_transit_keeps_only_walk() -> None:
    body = _response("transit_home-hamlet")
    assert "WALKING_BETTER_THAN_TRANSIT" in routing_error_codes(body, "transit")
    assert itineraries_from_response(body, "transit") == []
    itineraries = transit_and_walk_from_response(body)
    assert len(itineraries) == 1 and not itineraries[0].has_transit


def test_car_response_becomes_car_route() -> None:
    route = car_route_from_response(_response("car_home-hill"))
    assert route is not None
    assert route.distance_m > 0 and route.duration_s and route.duration_s > 0
    assert len(decode_polyline(route.geometry)) >= 2


def _no_car(*codes: str) -> dict[str, Any]:
    errors = [{"code": c, "description": ""} for c in codes]
    return {"data": {"car": {"edges": [], "routingErrors": errors}}}


@pytest.mark.parametrize("codes", [(), ("NO_DIRECT_MODE_CONNECTION",), ("LOCATION_NOT_FOUND",)])
def test_no_car_road_is_none_not_an_error(codes: tuple[str, ...]) -> None:
    assert car_route_from_response(_no_car(*codes)) is None


def test_other_car_errors_are_still_errors() -> None:
    with pytest.raises(RoutingResponseError, match="OUTSIDE_BOUNDS"):
        car_route_from_response(_no_car("NO_DIRECT_MODE_CONNECTION", "OUTSIDE_BOUNDS"))


def test_strip_feed_id() -> None:
    assert strip_feed_id("1:R1") == "R1"
    assert strip_feed_id("feed:a:b") == "a:b"
    assert strip_feed_id("R1") == "R1"
    assert strip_feed_id(None) is None


def test_unknown_mode_is_a_response_error() -> None:
    body = _response("transit_home-hill")
    body["data"]["transit"]["edges"][0]["node"]["legs"][0]["mode"] = "AIRPLANE"
    with pytest.raises(RoutingResponseError):
        itineraries_from_response(body, "transit")


def test_plan_transit_sends_variables_and_filters_walk_distance() -> None:
    seen: list[dict[str, Any]] = []
    body = _response("transit_home-hill")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == GRAPHQL_PATH
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=body)

    engine = _engine(handler)
    when = datetime(2027, 1, 13, 8, 0, tzinfo=ZoneInfo("UTC"))
    everything = engine.plan_transit(A, B, TimeMode.DEPART, when, WalkOptions(max_distance_m=1e5))
    variables = seen[0]["variables"]
    assert variables["dateTime"] == {"earliestDeparture": when.isoformat()}
    assert variables["walkSpeed"] == WalkOptions().speed_mps
    assert variables["origin"]["location"]["coordinate"] == {"latitude": A.lat, "longitude": A.lon}

    engine.plan_transit(A, B, TimeMode.ARRIVE, when, WalkOptions())
    assert seen[1]["variables"]["dateTime"] == {"latestArrival": when.isoformat()}

    shortest_walk = min(it.walk_distance_m for it in everything)
    limited = engine.plan_transit(
        A, B, TimeMode.DEPART, when, WalkOptions(max_distance_m=shortest_walk)
    )
    assert limited and all(it.walk_distance_m <= shortest_walk for it in limited)


def test_search_departures_sends_window_and_tells_when_no_transit() -> None:
    seen: list[dict[str, Any]] = []
    body = _response("transit_home-hill")
    no_transit = json.loads(json.dumps(body))
    no_transit["data"]["transit"]["edges"] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        seen.append(sent)
        return httpx.Response(200, json=no_transit if len(seen) == 3 else body)

    engine = _engine(handler)
    when = datetime(2027, 1, 13, 8, 0, tzinfo=ZoneInfo("UTC"))
    found = engine.search_departures(
        A, B, when, timedelta(hours=3), WalkOptions(max_distance_m=1e5)
    )
    assert "searchWindow: $searchWindow" in seen[0]["query"]
    assert seen[0]["variables"]["searchWindow"] == "PT10800S"
    assert seen[0]["variables"]["dateTime"] == {"earliestDeparture": when.isoformat()}
    assert any(it.has_transit for it in found.itineraries) and not found.none_in_window
    # 上限まで詰まっていなければ「全部返った」、上限いっぱいなら「続きがあるかもしれない」
    assert found.complete
    n = sum(it.has_transit for it in found.itineraries)
    assert seen[0]["variables"]["first"] > n
    full = OtpRoutingEngine(
        "http://otp",
        client=httpx.Client(
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=body))
        ),
        departures_per_search=n,
    ).search_departures(A, B, when, timedelta(hours=3), WalkOptions(max_distance_m=1e5))
    assert not full.complete

    # 歩く距離で全部外れても、便はあるので none_in_window は False
    hidden = engine.search_departures(A, B, when, timedelta(hours=1), WalkOptions(max_distance_m=1))
    assert not any(it.has_transit for it in hidden.itineraries)
    assert not hidden.none_in_window

    empty = engine.search_departures(A, B, when, timedelta(minutes=30), WalkOptions())
    assert empty.none_in_window


@pytest.mark.parametrize(
    ("percent", "factor"),
    # OTP の ToblersHikingFunction.java にある表（35% は上限の 3 倍）
    [(0, 1.0), (5, 1.19), (10, 1.42), (20, 2.02), (35, 3.0), (-5, 0.84), (-10, 1.0), (-20, 1.42)],
)
def test_slope_seconds_follow_the_table_in_otp(percent: float, factor: float) -> None:
    # 表は小数2けた、答えは1秒単位なので、1km の坂で比べる
    profile = [(0.0, 50.0), (1000.0, 50.0 + percent * 10)]
    assert slope_seconds_in_otp(profile, 1.0) == pytest.approx((factor - 1) * 1000, abs=7)
    assert slope_seconds_in_otp(profile, 2.0) == pytest.approx((factor - 1) * 500, abs=4)


def test_no_elevation_or_broken_elevation_has_no_slope_seconds() -> None:
    assert slope_seconds_in_otp(None, 1.0) == 0
    # 100% を超える坂は、OTP がデータの間違いとみて平らにする
    assert slope_seconds_in_otp([(0.0, 0.0), (10.0, 25.0)], 1.0) == 0


def test_iso_duration() -> None:
    assert iso_duration(timedelta(hours=3, minutes=1)) == "PT10860S"
    assert iso_duration(timedelta(seconds=0.2)) == "PT1S"
    assert iso_duration(timedelta(0)) == "PT1S"


def test_transit_query_has_no_window() -> None:
    assert "searchWindow" not in TRANSIT_QUERY
    assert "searchWindow" in DEPARTURES_QUERY


def test_timeout_is_five_seconds_and_raises_clear_error() -> None:
    timeouts: list[Any] = []

    def handler(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions.get("timeout"))
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(RoutingTimeoutError, match="5 秒以内に応答しませんでした"):
        _engine(handler).plan_car(A, B)
    assert DEFAULT_TIMEOUT_S == 5
    assert timeouts[0]["read"] == 5


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: (_ for _ in ()).throw(httpx.ConnectError("refused", request=r)),
        lambda r: httpx.Response(503, text="down"),
    ],
    ids=["connect-error", "http-503"],
)
def test_connection_problems_raise_unavailable(
    handler: Callable[[httpx.Request], httpx.Response],
) -> None:
    engine = _engine(handler)
    with pytest.raises(RoutingUnavailableError, match="OpenTripPlanner"):
        engine.check()


def test_graphql_errors_do_not_leak_coordinates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        error = {
            "message": f"bad value {A.lat}",
            "extensions": {"classification": "ValidationError"},
        }
        return httpx.Response(200, json={"errors": [error]})

    with pytest.raises(RoutingResponseError) as info:
        _engine(handler).plan_transit(
            A, B, TimeMode.DEPART, datetime(2027, 1, 13, 8, tzinfo=ZoneInfo("UTC")), WalkOptions()
        )
    assert str(A.lat) not in str(info.value)
    assert "ValidationError" in str(info.value)


def test_check_passes_when_feeds_answer() -> None:
    engine = _engine(lambda r: httpx.Response(200, json={"data": {"feeds": [{"feedId": "1"}]}}))
    engine.check()
    assert engine.name == "otp"


def test_response_samples_are_marked_sample() -> None:
    files = sorted(RESPONSES.glob("*.json"))
    assert files and all("SAMPLE" in p.name for p in files)


def test_otp_version_matches_docker_compose() -> None:
    from rehearsal.adapters.routing import OTP_VERSION

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert f"opentripplanner/opentripplanner:{OTP_VERSION}" in compose


def test_requests_to_otp_are_limited_across_threads() -> None:
    lock = threading.Lock()
    active = most = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal active, most
        with lock:
            active += 1
            most = max(most, active)
        time.sleep(0.01)
        with lock:
            active -= 1
        return httpx.Response(200, json={"data": {"feeds": []}})

    engine = OtpRoutingEngine(
        BASE, client=httpx.Client(transport=httpx.MockTransport(handler)), max_concurrent=2
    )
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda _i: engine._post("{ plan }"), range(16)))
    assert most == 2


def test_less_walking_uses_another_way_to_search() -> None:
    """あまり歩かず急な坂も避ける探し方では、歩く重みと坂を避ける設定を送る。"""
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent = json.loads(request.content)
        seen.append(sent)
        body = _response("transit_home-hill")
        # OTP と同じく、聞いた項目だけを返す
        body["data"] = {
            k: v for k, v in body["data"].items() if f"{k}: planConnection" in sent["query"]
        }
        if "BICYCLE" in sent["query"]:
            transit = body["data"]["transit"]
            bicycle = json.loads(json.dumps(transit["edges"][0]))
            bicycle["node"]["legs"] = [{**bicycle["node"]["legs"][0], "mode": "BICYCLE"}]
            transit["edges"] = [bicycle, *transit["edges"]]
        return httpx.Response(200, json=body)

    when = datetime(2027, 1, 13, 8, 0, tzinfo=ZoneInfo("UTC"))
    for less_walking in (False, True):
        walk = WalkOptions(max_distance_m=1e5, less_walking=less_walking)
        found = _engine(handler).search_departures(A, B, when, timedelta(hours=3), walk)
        assert any(it.has_transit for it in found.itineraries)
    usual, easy = seen
    assert "wheelchair: { enabled: true }" not in usual["query"]
    assert usual["variables"]["transitWalkReluctance"] == TRANSIT_WALK_RELUCTANCE
    assert "wheelchair: { enabled: true }" in easy["query"]
    assert easy["variables"]["transitWalkReluctance"] > TRANSIT_WALK_RELUCTANCE


def test_shorter_walkers_avoid_walking_more() -> None:
    """歩ける距離が短い人ほど歩く重みを上げる。上げすぎると OTP が経路を返さない。"""
    weights = [
        easy_walk_reluctance(WalkOptions(speed_mps=1.0, walkable_m=m))
        for m in (100, 500, 800, 1500, 5000)
    ]
    assert weights == [60.0, 32.0, 20.0, 10.7, 8.0]


def test_same_walk_is_kept_once_in_memory() -> None:
    """同じ歩きの線と標高は、経路ごとに持たない（1週間分で 1GB を超えたことがある）。"""
    edge = _response("transit_home-hill")["data"]["transit"]["edges"][0]
    body = {"data": {"transit": {"edges": [edge, json.loads(json.dumps(edge))]}}}
    first, second = itineraries_from_response(body, "transit")
    assert first == second
    walks = [(a, b) for a, b in zip(first.legs, second.legs, strict=True) if a.elevation_profile]
    assert walks
    for a, b in walks:
        assert a.elevation_profile is b.elevation_profile
        assert a.geometry is b.geometry


def test_walk_is_never_faster_than_its_distance() -> None:
    """坂の分を引いた残りが、道の長さを歩く時間より短くならない。"""

    def leg(minutes: int, seconds: int) -> Any:
        end = f"2027-01-18T09:{minutes:02d}:{seconds:02d}+09:00"
        steps = [
            {
                "distance": 400.0,
                "elevationProfile": [
                    {"distance": 0.0, "elevation": 0.0},
                    {"distance": 400.0, "elevation": 20.0},
                ],
            }
        ]
        raw = {
            "mode": "WALK",
            "distance": 400.0,
            "start": {"scheduledTime": "2027-01-18T09:00:00+09:00"},
            "end": {"scheduledTime": end},
            "steps": steps,
        }
        return leg_from_otp(raw, 0, "自宅", "店", 1.0)

    # 5% の上りは 77 秒増える計算。OTP の時間がそれより短くても、400m = 400秒 は割らない
    assert leg(9, 0).engine_slope_seconds == pytest.approx(77, abs=2)
    assert leg(6, 50).engine_slope_seconds == 10
    assert leg(6, 30).engine_slope_seconds == -10


def test_a_slope_just_below_the_limit_stays_below_it() -> None:
    """10m おきの標高を 10cm に丸めると、9.7% の坂が 10% になってしまう。"""
    steps = [(30.0, [(0.0, 256.61), (10.0, 257.58), (20.0, 258.60), (30.0, 258.98)])]
    profile = join_step_profiles(steps)
    assert profile is not None
    assert (
        find_steep_sections(
            "l", profile, threshold_percent=10, min_length_m=20, counts_downhill=False
        )
        == []
    )


def test_one_failed_question_is_asked_again() -> None:
    """何百回のうち1回の失敗で、計算全体をやめない。2度続けば失敗にする。"""
    plan: dict[str, Any] = {"edges": [], "routingErrors": []}
    good = {"data": {"transit": plan, "walk": plan}}
    bad = {"errors": [{"message": "x", "extensions": {"classification": "DataFetchingException"}}]}

    def ask(*replies: dict[str, Any]) -> int:
        left = list(replies)
        client = httpx.Client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, json=left.pop(0)))
        )
        engine = OtpRoutingEngine("http://otp", client=client)
        here = Location(lat=33.0, lon=133.0)
        when = datetime(2027, 1, 18, 9, tzinfo=ZoneInfo("UTC"))
        engine.search_departures(here, here, when, timedelta(hours=1), WalkOptions())
        return len(left)

    assert ask(bad, good) == 0
    assert ask(good, bad) == 1  # うまくいけば聞き直さない
    with pytest.raises(RoutingResponseError):
        ask(bad, bad)
