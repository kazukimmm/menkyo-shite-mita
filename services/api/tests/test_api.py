"""API のふるまい。

入力の上限・置き場（キャッシュ）・CORS・依存性注入・ログ・前提（assumptions）。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rehearsal.api.cache import (
    MemoryResultCache,
    NoResultCache,
    build_result_cache,
    cache_key,
)
from rehearsal.api.convert import SAMPLE_NOTICE
from rehearsal.api.deps import get_routing_engine
from rehearsal.api.logs import QUIET_LOGGERS, RedactQueryFilter, strip_query
from rehearsal.api.schemas import RehearsalResponse
from rehearsal.domain.rehearsal import MAX_ERRANDS, MAX_TIMES_PER_WEEK, MAX_WALK_METERS
from rehearsal.main import create_app
from rehearsal.ports import RoutingUnavailableError
from rehearsal.settings import Settings, find_repo_root
from rehearsal_pipeline.demo import DEMO_DIR, demo_file_name
from rehearsal_pipeline.expected import sample_request
from rehearsal_pipeline.fixtures.spec import SAMPLE_REQUESTS

MakeSettings = Callable[..., Settings]

SAMPLE = SAMPLE_REQUESTS[0]


def _body(sample: Any = SAMPLE) -> dict[str, Any]:
    body: dict[str, Any] = sample_request(sample).model_dump(mode="json")
    return body


@pytest.fixture
def app(make_settings: MakeSettings) -> FastAPI:
    return create_app(make_settings())


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c


# --- 結果の中身 ---


@pytest.mark.parametrize("sample", SAMPLE_REQUESTS, ids=lambda s: s.home_id)
def test_rehearsal_returns_legs_with_geometry_and_elevation(
    client: TestClient, sample: Any
) -> None:
    response = client.post("/rehearsal", json=_body(sample))
    assert response.status_code == 200
    body = RehearsalResponse.model_validate(response.json())
    assert body.legs
    assert all(leg.geometry for leg in body.legs)
    walks = [leg for leg in body.legs if leg.mode.value == "WALK"]
    assert any(leg.elevation for leg in walks)
    assert all(leg.elevation is None for leg in body.legs if leg.mode.value != "WALK")
    for leg in walks:
        if leg.elevation:
            assert leg.elevation[0][0] == 0
            assert all(len(point) == 2 for point in leg.elevation)

    leg_ids = {leg.id for leg in body.legs}
    referenced = {
        i for e in body.errands for d in e.days for i in (*d.outbound_leg_ids, *d.return_leg_ids)
    }
    referenced |= {
        i
        for day in body.week
        for v in day.visits
        for i in (*v.outbound.leg_ids, *v.return_trip.leg_ids)
    }
    referenced |= {i for line in body.week_cost.items for i in line.leg_ids}
    assert referenced <= leg_ids

    cost = body.week_cost
    assert sum(line.yen for line in cost.items) == cost.with_support
    assert sum(line.yen for line in cost.items if line.kind == "fare") == cost.without_support
    assert all(line.yen < 0 for line in cost.items if line.kind == "support")
    assert len(body.week) == 7


def test_steep_sections_are_attached_to_legs(client: TestClient) -> None:
    steep_found = False
    for sample in SAMPLE_REQUESTS:
        body = RehearsalResponse.model_validate(
            client.post("/rehearsal", json=_body(sample)).json()
        )
        for leg in body.legs:
            for s in leg.steep_sections:
                steep_found = True
                assert leg.mode.value == "WALK"
                assert 0 <= s.start_m < s.end_m <= leg.distance_m + 1
    assert steep_found


def test_waits_are_the_gaps_between_legs(client: TestClient) -> None:
    """待ち時間は、前の区間の到着（帰りの最初は用事の終わり）から、その区間の出発まで。"""
    request = _body(SAMPLE_REQUESTS[-1])
    request["walk"]["max_meters"] = 800  # バスを待つ用事が出る条件
    body = RehearsalResponse.model_validate(client.post("/rehearsal", json=request).json())
    legs = {leg.id: leg for leg in body.legs}
    waits = []
    for visit in (v for d in body.week for v in d.visits):
        for trip, before in ((visit.outbound, None), (visit.return_trip, visit.errand_end)):
            for leg in (legs[i] for i in trip.leg_ids):
                gap = (leg.start_time - before).total_seconds() / 60 if before else 0.0
                assert leg.wait_minutes == pytest.approx(max(0.0, gap), abs=0.06)
                waits.append(leg.wait_minutes)
                before = leg.end_time
    assert max(waits) > 0


def test_assumptions_say_sample_and_fake_parts(client: TestClient) -> None:
    body = client.post("/rehearsal", json=_body()).json()
    a = body["assumptions"]
    assert a["uses_sample_data"] is True
    assert a["notice"] == SAMPLE_NOTICE
    assert "routing=fake" in a["fake_components"]
    assert a["region"]["id"]
    assert a["base_week"]["start"] <= a["base_week"]["end"]
    assert a["settings"]["walk_speed_mps"] > 0
    names = [d["name"] for d in a["data_as_of"]]
    assert any(n.startswith("時刻表（GTFS）") for n in names)
    gtfs = next(d for d in a["data_as_of"] if d["name"].startswith("時刻表（GTFS）"))
    assert gtfs["version"] and gtfs["valid_from"] and gtfs["valid_to"]
    assert a["notes"]


def test_family_burden_and_todo(client: TestClient) -> None:
    hamlet = SAMPLE_REQUESTS[-1]
    body = client.post("/rehearsal", json=_body(hamlet)).json()
    burden = body["family_burden"]
    assert burden["pickups"] + burden["taxi_trips"] == pytest.approx(burden["one_ways"], abs=0.11)
    # 行けない用事がある家なので、予約の乗り物の案内が先頭。次が返納の証明書
    assert any(v["status"] != "GREEN" for d in body["week"] for v in d["visits"])
    assert [t["kind"] for t in body["todo"][:2]] == ["check_on_demand", "get_certificate"]
    assert any(t["support_id"] for t in body["todo"])


# --- 入力の検証 ---


@pytest.mark.parametrize(
    "change",
    [
        lambda b: b.update(errands=b["errands"] * (MAX_ERRANDS + 1)),
        lambda b: b["errands"][0].update(times_per_week=MAX_TIMES_PER_WEEK + 1),
        lambda b: b["errands"][0].update(times_per_week=0),
        lambda b: b["walk"].update(max_meters=MAX_WALK_METERS + 1),
        lambda b: b.update(errands=[]),
        lambda b: b.update(unknown=1),
        lambda b: b["errands"][0].update(window={"start": "25:00", "end": "26:00"}),
        lambda b: b.update(family_pickup_days=["mon"] * 8),
        lambda b: b["errands"][0].update(weekdays=[]),
        lambda b: b["errands"][0].update(weekdays=["someday"]),
    ],
    ids=[
        "too_many_errands",
        "too_frequent",
        "zero_frequency",
        "too_far_walk",
        "no_errands",
        "unknown_field",
        "bad_time",
        "too_many_days",
        "no_weekdays",
        "bad_weekday",
    ],
)
def test_limits_are_rejected_with_422(client: TestClient, change: Any) -> None:
    body = _body()
    change(body)
    response = client.post("/rehearsal", json=body)
    assert response.status_code == 422
    for item in response.json()["detail"]:
        assert set(item) == {"loc", "msg", "type"}  # 入力の値（input）を返さない


def test_home_outside_the_region_is_422(client: TestClient) -> None:
    body = _body()
    body["home"] = {"lat": 0.0, "lon": 0.0}
    response = client.post("/rehearsal", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] == "outside_region"


# --- 置き場（キャッシュ） ---


def _saved_response() -> RehearsalResponse:
    path = find_repo_root() / DEMO_DIR / demo_file_name(SAMPLE.home_id)
    return RehearsalResponse.model_validate(
        json.loads(path.read_text(encoding="utf-8"))["response"]
    )


class CountingCache:
    name = "counting"

    def __init__(self) -> None:
        self.inner = MemoryResultCache(ttl_seconds=60)
        self.hits = 0
        self.puts = 0

    def get(self, key: str) -> RehearsalResponse | None:
        value = self.inner.get(key)
        self.hits += value is not None
        return value

    def put(self, key: str, value: RehearsalResponse) -> None:
        self.puts += 1
        self.inner.put(key, value)


def test_same_input_is_served_from_the_cache(make_settings: MakeSettings) -> None:
    cache = CountingCache()
    with TestClient(create_app(make_settings(), result_cache=cache)) as client:
        first = client.post("/rehearsal", json=_body()).json()
        second = client.post("/rehearsal", json=_body()).json()
        other = _body()
        other["walk"]["max_meters"] = 400
        client.post("/rehearsal", json=other)
    assert first == second
    assert (cache.hits, cache.puts) == (1, 2)


def test_memory_cache_expires_and_keeps_a_limit() -> None:
    now = [0.0]
    cache = MemoryResultCache(ttl_seconds=10, max_entries=2, clock=lambda: now[0])
    value = _saved_response()
    cache.put("a", value)
    assert cache.get("a") is value
    now[0] = 10.0
    assert cache.get("a") is None
    for key in ("b", "c", "d"):
        cache.put(key, value)
    assert len(cache) == 2
    assert cache.get("b") is None
    assert cache.get("d") is value


def test_cache_key_depends_on_input_and_scope() -> None:
    a = sample_request(SAMPLE_REQUESTS[0])
    b = sample_request(SAMPLE_REQUESTS[1])
    assert cache_key(a) == cache_key(sample_request(SAMPLE_REQUESTS[0]))
    assert cache_key(a) != cache_key(b)
    assert cache_key(a, scope="x") != cache_key(a, scope="y")
    assert str(a.home.lat) not in cache_key(a)


def test_cache_is_chosen_by_settings(make_settings: MakeSettings) -> None:
    assert isinstance(build_result_cache(make_settings()), MemoryResultCache)
    assert isinstance(build_result_cache(make_settings(result_cache="none")), NoResultCache)
    assert isinstance(build_result_cache(make_settings(result_cache_ttl_seconds=0)), NoResultCache)
    none = NoResultCache()
    none.put("k", _saved_response())
    assert none.get("k") is None


# --- 依存性注入 ---


class DownEngine:
    name = "down"

    def __getattr__(self, _: str) -> Any:
        raise RoutingUnavailableError("down")


def test_routing_engine_can_be_replaced_and_503_when_down(app: FastAPI, client: TestClient) -> None:
    app.dependency_overrides[get_routing_engine] = DownEngine
    response = client.post("/rehearsal", json=_body())
    assert response.status_code == 503
    assert response.json() == {"detail": "経路計算エンジンが使えません"}


# --- CORS ---


def test_cors_allows_only_local_web_when_unset(client: TestClient) -> None:
    ok = client.options(
        "/geocode",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    ng = client.options(
        "/geocode",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"},
    )
    assert "access-control-allow-origin" not in ng.headers


def test_cors_uses_configured_domains(make_settings: MakeSettings) -> None:
    settings = make_settings(cors_allow_origins="https://a.example/, https://b.example")
    assert settings.cors_origins == ["https://a.example", "https://b.example"]
    with TestClient(create_app(settings)) as client:
        ok = client.get("/health", headers={"Origin": "https://b.example"})
        local = client.get("/health", headers={"Origin": "http://localhost:5173"})
    assert ok.headers.get("access-control-allow-origin") == "https://b.example"
    assert "access-control-allow-origin" not in local.headers


# --- ログに住所・緯度経度を出さない ---


def test_logs_have_time_and_counts_but_no_address_or_coordinates(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    body = _body(SAMPLE_REQUESTS[1])
    lat, lon = body["home"]["lat"], body["home"]["lon"]
    address = "架空町坂上3-5"
    caplog.set_level(logging.DEBUG)
    caplog.clear()
    client.get("/geocode", params={"q": address})
    client.get("/places", params={"lat": lat, "lon": lon})
    client.post("/rehearsal", json=body)
    client.post("/rehearsal", json={**body, "home": {"lat": 0.5, "lon": 0.25}})
    client.get("/places", params={"lat": 123.456, "lon": 0})

    api_lines = [r.getMessage() for r in caplog.records if r.name.startswith("rehearsal")]
    assert any("rehearsal errands=3" in line and "ms" in line for line in api_lines)
    assert any("geocode candidates=" in line for line in api_lines)
    secrets = [address, "坂上", str(lat), str(lon), f"{lat:.4f}", f"{lon:.4f}", "123.456", "0.25"]
    for record in caplog.records:
        if record.name.startswith("httpx"):
            continue  # テスト用の HTTP クライアント（API の外）のログ
        line = record.getMessage()
        for secret in secrets:
            assert secret not in line, (record.name, line)


def test_access_log_filter_drops_query_and_client() -> None:
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        __file__,
        1,
        '%s - "%s %s HTTP/%s" %d',
        ("127.0.0.1:5000", "GET", "/places?lat=33.7&lon=133.2", "1.1", 200),
        None,
    )
    assert RedactQueryFilter().filter(record)
    message = record.getMessage()
    assert "33.7" not in message
    assert "127.0.0.1" not in message
    assert "/places" in message
    assert strip_query("/geocode?q=x") == "/geocode"


def test_outgoing_request_loggers_are_quiet(app: FastAPI) -> None:
    for name in QUIET_LOGGERS:
        assert logging.getLogger(name).getEffectiveLevel() >= logging.WARNING
