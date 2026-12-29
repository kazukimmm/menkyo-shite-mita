from __future__ import annotations

from collections.abc import Callable

import httpx
from fastapi.testclient import TestClient

from rehearsal.adapters.factory import build_adapters
from rehearsal.main import create_app
from rehearsal.settings import TRACKED_ENV_NAMES, Settings

MakeSettings = Callable[..., Settings]


def test_health_with_empty_env_is_ok_and_all_fake(make_settings: MakeSettings) -> None:
    settings = make_settings()
    with TestClient(create_app(settings)) as client:
        res = client.get("/health")

    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["region"]["id"] == settings.load_region().id
    assert {d["name"] for d in body["datasets"]} >= {"行き先", "返納支援ルール", "行政区域"}
    assert all(d["is_sample"] and d["count"] for d in body["datasets"])
    assert all(c["is_fake"] for c in body["components"].values())
    assert body["api_keys"] == {"ODPT_API_KEY": False, "REINFOLIB_API_KEY": False}
    assert body["unset"] == list(TRACKED_ENV_NAMES)


def test_health_reports_real_components(make_settings: MakeSettings) -> None:
    settings = make_settings(
        data_mode="real",
        routing_engine="otp",
        otp_url="http://otp.invalid:8080",
        geocoder="gsi",
        odpt_api_key="dummy",
    )
    # OTP は動いているふり（feeds に答える）
    otp = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"data": {"feeds": [{"feedId": "1"}]}})
        )
    )
    adapters = build_adapters(settings, http_client=otp)
    with TestClient(create_app(settings, adapters)) as client:
        body = client.get("/health").json()

    assert body["components"]["routing"]["active"] == "otp"
    assert not any(c["is_fake"] for c in body["components"].values())
    assert body["api_keys"]["ODPT_API_KEY"] is True
    assert "OTP_URL" not in body["unset"]
    assert body["unimplemented"] == []
    assert all(p["implemented"] for p in body["real_parts"])


def test_health_lists_real_parts_even_in_fixture_mode(make_settings: MakeSettings) -> None:
    with TestClient(create_app(make_settings())) as client:
        body = client.get("/health").json()
    parts = {p["name"]: p for p in body["real_parts"]}
    assert set(parts) >= {"行政区域", "行き先", "返納支援ルール", "250m メッシュ", "データ置き場"}
    # サンプルではなく、本物に切り替えたときの部品を出す
    assert parts["250m メッシュ"]["adapter"] == "RealMeshRepository"
    assert parts["返納支援ルール"]["has_data"] is True


def test_health_never_returns_key_values(make_settings: MakeSettings) -> None:
    settings = make_settings(odpt_api_key="very-secret-value")
    with TestClient(create_app(settings)) as client:
        text = client.get("/health").text
    assert "very-secret-value" not in text


def test_health_shows_fake_when_otp_is_unreachable(make_settings: MakeSettings) -> None:
    settings = make_settings(routing_engine="otp", otp_url="http://otp.test:8080")

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    adapters = build_adapters(
        settings, http_client=httpx.Client(transport=httpx.MockTransport(refuse))
    )
    assert adapters.routing.name == "fake"
    with TestClient(create_app(settings, adapters)) as client:
        res = client.get("/health")

    assert res.status_code == 200
    routing = res.json()["components"]["routing"]
    assert routing["selected"] == "otp"
    assert routing["active"] == "fake"
    assert routing["is_fake"] is True
    assert "OpenTripPlanner に繋がらない" in routing["warning"]
