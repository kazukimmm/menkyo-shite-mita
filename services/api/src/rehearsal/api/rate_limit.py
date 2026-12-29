"""接続元の IP ごとの回数制限（docs/open-questions.md #41）。

数えるのは、つないできた相手の IP。X-Forwarded-For は利用者が好きに書けるので、
設定（TRUSTED_PROXIES）で信頼すると決めた中継から来たときだけ使い、右（近い側）から読む。
既定は「どこも信じない」。IP はログに出さない。
"""

from __future__ import annotations

import math
import time
from collections import OrderedDict, deque
from collections.abc import Awaitable, Callable, Sequence
from ipaddress import (
    IPv4Address,
    IPv4Network,
    IPv6Address,
    IPv6Network,
    ip_address,
    ip_network,
)

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from rehearsal.api.schemas import ErrorResponse

IpNetwork = IPv4Network | IPv6Network
IpAddress = IPv4Address | IPv6Address

WINDOW_SECONDS = 300.0
MSG_TOO_MANY = "短い時間に何度も計算しています。数分待ってから、もう一度試してください"
# 外からの死活監視・コンテナのヘルスチェックは数えない
EXEMPT_PATHS = frozenset({"/health"})
# 受け付けた計算の様子を見る呼び出しも数えない（計算は増えない。1件で何十回も呼ぶ）
EXEMPT_GET_PREFIX = "/rehearsal/jobs/"
UNKNOWN_CLIENT = "unknown"
# 覚えておく接続元の数の上限（IP を変えながら呼ばれても、メモリを使い切らない）
MAX_CLIENTS = 20_000
# IPv6 は1つの回線に /64 がまるごと割り当てられるので、その単位で数える
IPV6_PREFIX = 64


def parse_networks(text: str | None) -> tuple[IpNetwork, ...]:
    """「10.0.0.1, 172.16.0.0/12」のような並び（カンマか空白区切り）を読む。空なら空。"""
    return tuple(ip_network(p, strict=False) for p in (text or "").replace(",", " ").split())


def _parse_ip(text: str) -> IpAddress | None:
    try:
        ip = ip_address(text.strip())
    except ValueError:
        return None
    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    return ip


def _trusted(ip: IpAddress, trusted: Sequence[IpNetwork]) -> bool:
    return any(ip.version == net.version and ip in net for net in trusted)


def client_ip(
    peer: str | None, forwarded_for: Sequence[str], trusted: Sequence[IpNetwork]
) -> IpAddress | None:
    """数える相手の IP。

    つないできた相手（peer）が信頼する中継でなければ、X-Forwarded-For は見ずに peer を返す。
    信頼する中継なら、X-Forwarded-For を右から見て、最初の「信頼する中継でない IP」を返す。
    それより左は利用者が書けるので使わない。読めない値に当たったら、そこで止める。
    """
    current = _parse_ip(peer or "")
    if current is None or not _trusted(current, trusted):
        return current
    hops = [h for line in forwarded_for for h in line.split(",")]
    for hop in reversed(hops):
        ip = _parse_ip(hop)
        if ip is None:
            break
        current = ip
        if not _trusted(ip, trusted):
            break
    return current


def client_key(ip: IpAddress | None) -> str:
    if ip is None:
        return UNKNOWN_CLIENT
    if isinstance(ip, IPv6Address):
        return str(ip_network((ip, IPV6_PREFIX), strict=False))
    return str(ip)


class RateLimiter:
    """直近 window_s 秒に limit 回まで（すべり窓）。プロセスのメモリに置く（API は1プロセス）。"""

    def __init__(
        self,
        limit: int,
        window_s: float = WINDOW_SECONDS,
        *,
        clock: Callable[[], float] = time.monotonic,
        max_clients: int = MAX_CLIENTS,
    ) -> None:
        self.limit = limit
        self._window_s = window_s
        self._clock = clock
        self._max_clients = max_clients
        self._hits: OrderedDict[str, deque[float]] = OrderedDict()

    def retry_after(self, key: str) -> int | None:
        """1回数える。よければ None、多すぎれば次に呼べるまでの秒数。"""
        now = self._clock()
        hits = self._hits.setdefault(key, deque())
        self._hits.move_to_end(key)
        while hits and hits[0] <= now - self._window_s:
            hits.popleft()
        if len(hits) >= self.limit:
            # 足す順番に注意：hits[0] + 300 を先に足すと、端数で 301 秒になることがある
            return max(1, math.ceil(self._window_s - (now - hits[0])))
        hits.append(now)
        while len(self._hits) > self._max_clients:
            self._hits.popitem(last=False)
        return None


def rate_limit_middleware(
    limiter: RateLimiter, trusted: Sequence[IpNetwork]
) -> Callable[[Request, Callable[[Request], Awaitable[Response]]], Awaitable[Response]]:
    async def limit(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        polling = request.method == "GET" and request.url.path.startswith(EXEMPT_GET_PREFIX)
        if polling or request.url.path in EXEMPT_PATHS:
            return await call_next(request)
        peer = request.client.host if request.client else None
        ip = client_ip(peer, request.headers.getlist("x-forwarded-for"), trusted)
        wait = limiter.retry_after(client_key(ip))
        if wait is None:
            return await call_next(request)
        return JSONResponse(
            status_code=429,
            content=ErrorResponse(detail=MSG_TOO_MANY).model_dump(mode="json"),
            headers={"Retry-After": str(wait)},
        )

    return limit
