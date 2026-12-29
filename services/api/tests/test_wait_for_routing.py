"""本番の起動：OTP が使えるまで待つ（偽物のまま公開しない）。/health の degraded も確かめる。"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

import httpx
from fastapi.testclient import TestClient

from rehearsal.adapters.factory import build_adapters
from rehearsal.adapters.routing.otp import OtpRoutingEngine
from rehearsal.main import create_app
from rehearsal.ports import RoutingUnavailableError
from rehearsal.settings import Settings
from rehearsal.wait_for_routing import main, wait_for_routing

MakeSettings = Callable[..., Settings]


def _wait(failures: int, timeout_s: float) -> tuple[bool, int]:
    now = [0.0]
    calls = [0]

    def check() -> None:
        calls[0] += 1
        if calls[0] <= failures:
            raise RoutingUnavailableError("まだ")

    def sleep(seconds: float) -> None:
        now[0] += seconds

    ok = wait_for_routing(
        check, timeout_s=timeout_s, interval_s=1, clock=lambda: now[0], sleep=sleep
    )
    return ok, calls[0]


def test_waits_until_the_engine_answers_or_gives_up() -> None:
    assert _wait(3, 10) == (True, 4)
    assert _wait(99, 5) == (False, 6)


def test_fake_engine_does_not_wait_and_missing_url_fails(make_settings: MakeSettings) -> None:
    assert main(make_settings()) == 0
    assert main(make_settings(routing_engine="otp")) == 1


def test_health_is_degraded_while_otp_is_down(make_settings: MakeSettings) -> None:
    settings = make_settings(routing_engine="otp", otp_url="http://otp.invalid:8080")
    mode: list[Any] = ["up"]

    def handler(request: httpx.Request) -> httpx.Response:
        if mode[0] == "down":
            raise httpx.ConnectError("down", request=request)
        if mode[0] == "slow":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"data": {"feeds": [{"feedId": "1"}]}})

    adapters = build_adapters(
        settings, http_client=httpx.Client(transport=httpx.MockTransport(handler))
    )
    with TestClient(create_app(settings, adapters)) as client:
        seen = []
        for m in ("up", "slow", "down", "up"):
            mode[0] = m
            seen.append(client.get("/health").json()["status"])
    assert seen == ["ok", "ok", "degraded", "ok"]


def test_health_is_degraded_when_it_fell_back_to_the_fake(make_settings: MakeSettings) -> None:
    settings = make_settings(routing_engine="otp")
    with TestClient(create_app(settings)) as client:
        res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "degraded"


def test_health_check_does_not_wait_for_running_calculations() -> None:
    """計算の問い合わせで列が埋まっていても、状態の確認はすぐ返る（見張り役の誤解を防ぐ）。"""
    busy, release = threading.Event(), threading.Event()

    def handler(request: httpx.Request) -> httpx.Response:
        if b"feedId" in request.content:
            return httpx.Response(200, json={"data": {"feeds": []}})
        busy.set()
        release.wait(10)
        return httpx.Response(200, json={"data": {}})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    engine = OtpRoutingEngine("http://otp.invalid:8080", client=client, max_concurrent=1)
    checked = threading.Event()
    calculation = threading.Thread(target=lambda: engine._post("{ plan }"))

    def run_check() -> None:
        engine.check()
        checked.set()

    check = threading.Thread(target=run_check)
    calculation.start()
    try:
        assert busy.wait(5)
        check.start()
        assert checked.wait(5)
    finally:
        release.set()
        calculation.join(5)
        check.join(5)
