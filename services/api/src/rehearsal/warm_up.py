"""API を起動する前に、OTP（Java）を温める（compose.prod.yml が使う）。

OTP は起動した直後だけ遅い（同じ計算で約 2 倍。docs/perf.md）。はじめの利用者を待たせないよう、
見本の住所（公共の場所）の計算の一部を何度か流し、速くならなくなったら終える。
すでに温まっていれば（API だけが再起動したとき）、数秒で終わる。
温められなくても公開はできるので、失敗しても止めない。

    python -m rehearsal.warm_up
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import suppress

import httpx

from rehearsal.adapters.factory import Adapters, build_adapters
from rehearsal.core.rehearsal import Planners, run_rehearsal
from rehearsal.domain import Itinerary
from rehearsal.domain.rehearsal import RehearsalRequest, TripQuery
from rehearsal.planning import EnginePlanners
from rehearsal.rehearsal_config import load_rehearsal_settings
from rehearsal.service import build_context
from rehearsal.settings import Settings, get_settings

# 仮: 1 周で流す問い合わせ（行き先・向き・日の組）の数
QUERIES_PER_ROUND = 8
# 1 周の時間が、それまでの最短からこの割合より縮まなければ「速くならなかった」とみなす
IMPROVED = 0.9
# 続けてこの回数速くならなければ、温まったとみなす
STEADY_ROUNDS = 2
MAX_SECONDS = 90.0


class _CapturedError(Exception):
    pass


def warm_up_queries(adapters: Adapters, settings: Settings) -> list[TripQuery]:
    """はじめの見本の住所で実際に出る問い合わせから、まんべんなく選ぶ。見本が無ければ空。"""
    region = adapters.region
    points = [(h.lat, h.lon) for h in region.demo_homes]
    points += [(p.lat, p.lon) for p in region.sanity_points]
    if not points:
        return []
    lat, lon = points[0]
    request = RehearsalRequest.model_validate(
        {
            "home": {"lat": lat, "lon": lon},
            "errands": [
                {"category": "hospital"},
                {"category": "supermarket"},
            ],
            "walk": {"max_meters": 800},
            "age_group": "75_84",
        }
    )
    rehearsal_settings = load_rehearsal_settings(settings.config_dir)
    captured: list[TripQuery] = []

    def capture(queries: Sequence[TripQuery]) -> Mapping[str, Sequence[Itinerary]]:
        captured.extend(queries)
        raise _CapturedError

    context = build_context(request, adapters, settings, rehearsal_settings)
    with suppress(_CapturedError):
        run_rehearsal(request, rehearsal_settings, context, Planners(capture, lambda _: {}))
    step = max(1, len(captured) // QUERIES_PER_ROUND)
    return captured[::step][:QUERIES_PER_ROUND]


def warm_up(
    run_round: Callable[[], object],
    *,
    max_seconds: float = MAX_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> list[float]:
    """速くならなくなるか、時間の上限まで流す。1 周ごとの秒数を返す。"""
    start = clock()
    times: list[float] = []
    steady = 0
    while steady < STEADY_ROUNDS and clock() - start < max_seconds:
        begun = clock()
        run_round()
        took = clock() - begun
        steady = steady + 1 if times and took > min(times) * IMPROVED else 0
        times.append(took)
    return times


def main(settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    if settings.routing_engine != "otp" or not settings.otp_url:
        return 0
    try:
        with httpx.Client() as client:
            adapters = build_adapters(settings, http_client=client)
            queries = warm_up_queries(adapters, settings)
            if not queries:
                print("見本の住所が無いため、OTP を温めずに始めます")
                return 0
            planners = EnginePlanners(adapters.routing, max_workers=settings.otp_parallel)
            transit = planners.planners().transit
            times = warm_up(lambda: transit(queries))
    except Exception as e:
        # 例外の文には緯度経度が混じりうるので、種類だけを出す
        print(
            f"OTP を温められませんでした（{type(e).__name__}）。そのまま始めます", file=sys.stderr
        )
        return 0
    rounds = " → ".join(f"{t:.1f}" for t in times)
    print(f"OTP を温めました（{sum(times):.0f} 秒。1 周の秒数 {rounds}）", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
