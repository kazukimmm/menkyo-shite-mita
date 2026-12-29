"""回数制限：数えるのはつないできた相手の IP。偽の X-Forwarded-For ではすり抜けられない（#41）。"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from hypothesis import given
from hypothesis import strategies as st

from rehearsal.api.rate_limit import (
    UNKNOWN_CLIENT,
    RateLimiter,
    client_ip,
    client_key,
    parse_networks,
)
from rehearsal.main import create_app
from rehearsal.settings import Settings

MakeSettings = Callable[..., Settings]
PROXY = "10.0.0.2"
CDN = "198.51.100.0/24"
LIMIT = 3
PATH = "/support?municipality_code=00000"


def _statuses(settings: Settings, peer: str, headers: list[dict[str, str]]) -> list[int]:
    with TestClient(create_app(settings), client=(peer, 50000)) as client:
        return [client.get(PATH, headers=h).status_code for h in headers]


def _fakes(n: int) -> list[dict[str, str]]:
    return [{"X-Forwarded-For": f"203.0.113.{i}"} for i in range(1, n + 1)]


def test_fake_forwarded_for_does_not_bypass_the_limit(make_settings: MakeSettings) -> None:
    settings = make_settings(rate_limit_per_5_minutes=LIMIT)
    assert _statuses(settings, "192.0.2.9", _fakes(5)) == [200, 200, 200, 429, 429]


def test_fake_forwarded_for_through_a_trusted_proxy_does_not_bypass(
    make_settings: MakeSettings,
) -> None:
    """中継を信じる設定でも、利用者が左に足した値では数えない（中継が足した右端で数える）。"""
    settings = make_settings(rate_limit_per_5_minutes=LIMIT, trusted_proxies=PROXY)
    headers = [{"X-Forwarded-For": f"203.0.113.{i}, 192.0.2.9"} for i in range(1, 6)]
    assert _statuses(settings, PROXY, headers) == [200, 200, 200, 429, 429]


def test_users_behind_a_trusted_proxy_are_counted_separately(make_settings: MakeSettings) -> None:
    settings = make_settings(rate_limit_per_5_minutes=1, trusted_proxies=PROXY)
    headers = [{"X-Forwarded-For": ip} for ip in ("192.0.2.1", "192.0.2.2", "192.0.2.1")]
    assert _statuses(settings, PROXY, headers) == [200, 200, 429]


def test_health_is_not_counted_and_default_is_no_limit(make_settings: MakeSettings) -> None:
    with TestClient(create_app(make_settings(rate_limit_per_5_minutes=1))) as client:
        assert [client.get("/health").status_code for _ in range(4)] == [200] * 4
        assert client.get(PATH).status_code == 200
        blocked = client.get(PATH)
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["Retry-After"]) <= 300
    assert set(blocked.json()) == {"detail"}
    assert _statuses(make_settings(rate_limit_per_5_minutes=0), "192.0.2.9", _fakes(5)) == [200] * 5


@pytest.mark.parametrize(
    ("peer", "forwarded", "trusted", "expected"),
    [
        ("192.0.2.9", ["203.0.113.1"], "", "192.0.2.9"),  # 既定は信じない
        ("192.0.2.9", ["203.0.113.1"], PROXY, "192.0.2.9"),  # 信頼する中継ではない相手
        (PROXY, ["203.0.113.1, 192.0.2.9"], PROXY, "192.0.2.9"),
        (PROXY, ["203.0.113.1", "192.0.2.9"], PROXY, "192.0.2.9"),  # ヘッダーが2行に分かれても
        (PROXY, ["203.0.113.1, 192.0.2.9, 198.51.100.7"], f"{PROXY} {CDN}", "192.0.2.9"),
        (PROXY, ["192.0.2.9, でたらめ"], PROXY, PROXY),  # 読めない値の左は信じない
        (PROXY, [], PROXY, PROXY),
        ("::ffff:192.0.2.9", [], "", "192.0.2.9"),
    ],
)
def test_client_ip(peer: str, forwarded: list[str], trusted: str, expected: str) -> None:
    assert str(client_ip(peer, forwarded, parse_networks(trusted))) == expected


@given(st.lists(st.text(max_size=30), max_size=5))
def test_any_forged_header_never_changes_an_untrusted_client(forged: list[str]) -> None:
    assert str(client_ip("192.0.2.9", forged, parse_networks(PROXY))) == "192.0.2.9"


@given(st.lists(st.text(max_size=30), max_size=5))
def test_any_forged_prefix_never_changes_the_client_a_proxy_saw(forged: list[str]) -> None:
    lines = [*forged, "192.0.2.9"]
    assert str(client_ip(PROXY, lines, parse_networks(PROXY))) == "192.0.2.9"


def test_client_key_groups_ipv6_by_line() -> None:
    a, b, other = (client_ip(ip, [], ()) for ip in ("2001:db8::1", "2001:db8::ffff", "2001:db9::1"))
    assert client_key(a) == client_key(b) != client_key(other)
    assert client_key(client_ip("testclient", [], ())) == UNKNOWN_CLIENT


def test_window_slides_and_memory_is_bounded() -> None:
    now = [0.0]
    limiter = RateLimiter(2, 10, clock=lambda: now[0], max_clients=3)
    assert [limiter.retry_after("a") for _ in range(3)] == [None, None, 10]
    now[0] = 9.5
    assert limiter.retry_after("a") == 1
    now[0] = 10.0
    assert limiter.retry_after("a") is None
    for i in range(10):
        limiter.retry_after(f"c{i}")
    assert len(limiter._hits) == 3


def test_bad_trusted_proxies_stop_startup(make_settings: MakeSettings) -> None:
    settings: Any = make_settings(rate_limit_per_5_minutes=1, trusted_proxies="どこでも")
    with pytest.raises(ValueError):
        create_app(settings)
