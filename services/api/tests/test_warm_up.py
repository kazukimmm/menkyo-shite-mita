"""起動時に OTP を温めるところ。"""

from __future__ import annotations

from collections.abc import Callable

import pytest

from rehearsal.adapters.factory import build_adapters
from rehearsal.settings import Settings
from rehearsal.warm_up import QUERIES_PER_ROUND, main, warm_up, warm_up_queries

MakeSettings = Callable[..., Settings]


def rounds(times: list[float], max_seconds: float = 90) -> list[float]:
    now = [0.0]
    left = iter(times)

    def run() -> None:
        now[0] += next(left)

    return warm_up(run, max_seconds=max_seconds, clock=lambda: now[0])


def test_stops_when_it_no_longer_gets_faster() -> None:
    # 1 回の足踏みでは止めない
    assert rounds([16, 8, 8, 4, 4, 4, 1]) == [16, 8, 8, 4, 4, 4]


def test_already_warm_ends_after_three_rounds_and_time_is_limited() -> None:
    assert rounds([3, 3, 3, 3]) == [3, 3, 3]
    assert rounds([50, 40, 30, 20], max_seconds=80) == [50, 40]


def test_queries_come_from_the_first_public_place(make_settings: MakeSettings) -> None:
    settings = make_settings()
    adapters = build_adapters(settings)
    region = adapters.region
    queries = warm_up_queries(adapters, settings)
    assert 0 < len(queries) <= QUERIES_PER_ROUND
    points = [(h.lat, h.lon) for h in region.demo_homes]
    points += [(p.lat, p.lon) for p in region.sanity_points]
    for q in queries:
        assert points[0] in {
            (q.origin.lat, q.origin.lon),
            (q.destination.lat, q.destination.lon),
        }


def test_never_stops_the_start(
    make_settings: MakeSettings,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def broken(*_: object, **__: object) -> None:
        raise ValueError("lat=12.345678")

    assert main(make_settings()) == 0  # 偽物なら何もしない
    monkeypatch.setattr("rehearsal.warm_up.build_adapters", broken)
    assert main(make_settings(routing_engine="otp", otp_url="http://otp.test")) == 0
    out = capsys.readouterr()
    assert "ValueError" in out.err
    assert "12.345678" not in out.out + out.err
