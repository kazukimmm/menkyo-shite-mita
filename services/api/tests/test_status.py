from __future__ import annotations

import logging
from collections.abc import Callable

import pytest

from rehearsal.settings import Settings
from rehearsal.status import log_startup_status, resolve_components, startup_messages

MakeSettings = Callable[..., Settings]


def test_empty_strings_count_as_unset(make_settings: MakeSettings) -> None:
    settings = make_settings(routing_engine="", otp_url="", data_mode="")
    assert settings.routing_engine == "fake"
    assert settings.otp_url is None
    assert settings.data_mode == "fixture"


def test_startup_messages_list_unset_items(make_settings: MakeSettings) -> None:
    messages = startup_messages(make_settings())
    assert "未設定：OTP_URL（偽物で動作中）" in messages
    assert "未設定：ROUTING_ENGINE（偽物で動作中）" in messages


def test_otp_without_url_falls_back_to_fake(make_settings: MakeSettings) -> None:
    routing = resolve_components(make_settings(routing_engine="otp"))["routing"]
    assert routing.selected == "otp"
    assert routing.active == "fake"
    assert routing.is_fake
    assert routing.warning is not None


def test_local_storage_and_csv_are_real_in_real_mode(make_settings: MakeSettings) -> None:
    """公開先は1台のサーバー。本番も local と csv を使うので、偽物とは数えない。"""
    real = resolve_components(make_settings(data_mode="real"))
    assert not real["storage"].is_fake and not real["support_rules"].is_fake
    fixture = resolve_components(make_settings(data_mode="fixture"))
    assert fixture["storage"].is_fake and fixture["support_rules"].is_fake


def test_startup_log_does_not_leak_secrets(
    make_settings: MakeSettings, caplog: pytest.LogCaptureFixture
) -> None:
    settings = make_settings(odpt_api_key="very-secret-value")
    with caplog.at_level(logging.INFO):
        log_startup_status(settings, logging.getLogger("test"))
    assert "未設定：REINFOLIB_API_KEY（偽物で動作中）" in caplog.text
    assert "very-secret-value" not in caplog.text


def test_unreachable_otp_warning_is_logged_at_startup(make_settings: MakeSettings) -> None:
    import httpx

    from rehearsal.adapters.factory import build_adapters

    settings = make_settings(routing_engine="otp", otp_url="http://otp.test:8080")
    refuse = httpx.MockTransport(lambda r: httpx.Response(502))
    adapters = build_adapters(settings, http_client=httpx.Client(transport=refuse))
    messages = startup_messages(settings, adapters.components(settings))
    assert any("OpenTripPlanner に繋がらない" in m for m in messages)
