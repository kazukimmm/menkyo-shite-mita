"""API を起動する前に、経路エンジンが使えるようになるまで待つ（compose.prod.yml が使う）。

API は、起動時に OTP に繋がらないと偽物の経路計算で動き続ける（手元で落とさないため）。
本番でサーバーごと再起動すると、OTP がグラフを読む前に API が立ち上がり、偽物のまま公開してしまう。
そこで本番では、ここで待ってから API を起動する。時間内に繋がらなければ失敗で終わり、
コンテナの自動再起動でもう一度待つ。

    python -m rehearsal.wait_for_routing && exec uvicorn …
"""

from __future__ import annotations

import sys
import time
from collections.abc import Callable

import httpx

from rehearsal.adapters.routing.otp import OtpRoutingEngine
from rehearsal.ports import RoutingUnavailableError
from rehearsal.settings import Settings, get_settings

TIMEOUT_S = 300.0
INTERVAL_S = 1.0


def wait_for_routing(
    check: Callable[[], None],
    *,
    timeout_s: float = TIMEOUT_S,
    interval_s: float = INTERVAL_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    deadline = clock() + timeout_s
    while True:
        try:
            check()
        except RoutingUnavailableError:
            if clock() >= deadline:
                return False
            sleep(interval_s)
        else:
            return True


def main(settings: Settings | None = None) -> int:
    settings = settings or get_settings()
    if settings.routing_engine != "otp":
        return 0
    if not settings.otp_url:
        print("ROUTING_ENGINE=otp ですが OTP_URL が空です", file=sys.stderr)
        return 1
    with httpx.Client() as client:
        engine = OtpRoutingEngine(settings.otp_url, client=client)
        if wait_for_routing(engine.check):
            return 0
    print(f"OpenTripPlanner が {TIMEOUT_S:g} 秒待っても使えません", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
